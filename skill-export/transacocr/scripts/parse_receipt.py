#!/usr/bin/env python3
"""Optional local/offline batch OCR parser for the TransacOCR skill.

Runs RapidOCR first (fast, CPU-only) and optionally falls back to glm-ocr via
Ollama (--glm-fallback) only when needs_review() flags missing/invalid fields.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

# Allow importing sibling store.py when invoked from any working directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
import store  # noqa: E402

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
GLM_MODEL = "glm-ocr:q8_0"
MAX_SIDE = 1600

# ---- Provider & field regexes (standalone copy of TransacOCR parser) ----
PROVIDER_RX = {
    name: re.compile(pat, re.I)
    for name, pat in {
        "GCash": r"g[\s-]?cash",
        "Maya": r"\bmaya\b|paymaya",
        "BDO": r"\bbdo\b|banco de oro",
        "BPI": r"\bbpi\b|bank of the philippine islands",
        "MariBank": r"mari[\s-]?bank",
        "GoTyme": r"go[\s-]?tyme",
        "Wise": r"\bwise\b",
    }.items()
}
SENDER_ANCHOR = re.compile(r"^\s*(sent\s*(money\s*)?via|from)\b", re.I)
SIGNATURES = [
    ("MariBank", re.compile(r"transfer result|transfer method|realtime", re.I)),
    ("BDO", re.compile(r"invoice no|created on", re.I)),
    ("Maya", re.compile(r"reference id|sent money via|bank transfer to|source my wallet|\bgateway\b", re.I)),
    ("GCash", re.compile(r"express send|\bref no\b|transfer from [\d*]+ to", re.I)),
]

MONEY = re.compile(r"(?<![\d.,])-?\s*(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})(?!\d)")
CURRENCY_MARK = re.compile(r"₱|PHP|(?<![A-Za-z])P(?=\s?\d)", re.I)
CURRENCY_CODE = re.compile(r"\b(USD|EUR|GBP|SGD|AUD|JPY|HKD|CAD)\b")
STOP_LABEL = re.compile(r"^\s*(amount|total|fee|transfer|service|reference|ref|date|from|to|sent|status|time)\b", re.I)
AMOUNT_LABELS = [
    re.compile(p, re.I)
    for p in (
        r"(?<!total )(?<!total\s\s)\b(?:transfer\s+)?amount\b(?!\s+sent)",
        r"(?<!total )\bamount\s+sent\b",
        r"\btotal\s+amount(?:\s+sent)?\b",
    )
]
FEE_LABEL = re.compile(r"\b(?:transfer\s+|service\s+)?(?:fee|charge)s?\b", re.I)
TOTAL_LABEL = re.compile(r"\btotal(?:\s+amount)?(?:\s+sent)?\b", re.I)

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE_RX = [
    re.compile(rf"{_MON}\s+(\d{{1,2}}),?\s*(\d{{4}})", re.I),
    re.compile(rf"(\d{{1,2}})\s+{_MON},?\s+(\d{{4}})", re.I),
]
NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)")
TIME_RX = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?::\d{2})?\s*([apf]\.?m\.?)?", re.I)

REF_LABEL = re.compile(r"\bref(?:erence)?\.?\s*(?:no\.?|number|id)(?![a-z])", re.I)
OTHER_REF_LABEL = re.compile(r"^\s*(date|amount|fee|total|from|to|sent|transfer|trace|status|time)\b", re.I)
DATE_START = re.compile(rf"\b{_MON}\s+\d{{1,2}}\b|\b\d{{1,2}}\s+{_MON}\s+\d{{4}}", re.I)
BN_REF = re.compile(r"\bBN\s*-?\s*(\d{8})\s*-?\s*(\d{8})\b", re.I)

MASKED_NAME = re.compile(r"\b[A-Za-z]{2}[*•…·.]{2,}[A-Za-z]\.?(?:\s?[A-Za-z][.*]*)?")
FROM_NAME = re.compile(r"^\s*from\s+([A-Za-z][A-Za-z.'\- ]{2,}?)\s*$", re.I)


def check_environment() -> dict[str, Any]:
    mods = {m: importlib.util.find_spec(m) is not None for m in ("rapidocr", "cv2", "PIL", "numpy", "ollama")}
    return {
        "offline_rapid_ready": all(mods[m] for m in ("rapidocr", "cv2", "PIL", "numpy")),
        "glm_fallback_ready": all(mods.values()),
        "packages": mods,
    }


def _cut_at_date(text: str) -> str:
    m = DATE_START.search(text)
    return text[: m.start()] if m else text


def _money_in(text: str) -> Decimal | None:
    m = MONEY.search(text)
    return Decimal(m.group(1).replace(",", "") + "." + m.group(2)) if m else None


def _money_after(items: list[dict], label: re.Pattern, window: int = 2, allow_free: bool = False) -> Decimal | None:
    for idx, it in enumerate(items):
        m = label.search(it["text"])
        if not m:
            continue
        rest = it["text"][m.end() :]
        if allow_free and re.search(r"\bfree\b", rest, re.I):
            return Decimal("0.00")
        if (v := _money_in(rest)) is not None:
            return v
        for nxt in items[idx + 1 : idx + 1 + window]:
            if allow_free and re.fullmatch(r"\s*free\s*", nxt["text"], re.I):
                return Decimal("0.00")
            if (v := _money_in(nxt["text"])) is not None:
                return v
            if STOP_LABEL.search(nxt["text"]):
                break
    return None


def _detect_provider(items: list[dict], window: int = 4) -> str:
    texts = [i["text"] for i in items]
    for idx, t in enumerate(texts):
        if SENDER_ANCHOR.search(t):
            via = bool(re.search(r"\bsent\s*via\b", t, re.I))
            for k, u in enumerate(texts[idx : idx + 1 + window]):
                found = [n for n, rx in PROVIDER_RX.items() if rx.search(u) and (n != "GCash" or (via and k <= 1))]
                if found:
                    return found[0]
    mentioned = {n for t in texts for n, rx in PROVIDER_RX.items() if rx.search(t)} - {"GCash"}
    if len(mentioned) == 1:
        return mentioned.pop()
    if not mentioned:
        whole = "\n".join(texts)
        for name, rx in SIGNATURES:
            if rx.search(whole):
                return name
    return store.OTHER


def _parse_datetime(items: list[dict]) -> tuple[str | None, str | None]:
    def iso(y: int, mo: int, d: int) -> str | None:
        return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 and 2000 <= y <= 2100 else None

    def find_date(text: str):
        best = None
        for k, rx in enumerate(DATE_RX):
            m = rx.search(text)
            if not m:
                continue
            mon, day, year = (m.group(1), m.group(2), m.group(3)) if k == 0 else (m.group(2), m.group(1), m.group(3))
            d_iso = iso(int(year), MONTHS[mon.lower()[:3]], int(day))
            if d_iso and (best is None or m.start() < best[2]):
                best = (d_iso, m.end(), m.start())
        m = NUMERIC_DATE.search(text)
        if m and (d_iso := iso(int(m.group(3)), int(m.group(2)), int(m.group(1)))) and (best is None or m.start() < best[2]):
            best = (d_iso, m.end(), m.start())
        return (best[0], best[1]) if best else None

    def to_24h(h: int, mi: int, ap: str | None) -> str | None:
        if ap:
            pm = ap.lower()[0] in "pf"
            if not 1 <= h <= 12:
                return None
            h = h % 12 + (12 if pm else 0)
        return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None

    for idx, it in enumerate(items):
        found = find_date(it["text"])
        if not found:
            continue
        d_iso, end = found
        nxt = items[idx + 1]["text"] if idx + 1 < len(items) else ""
        for same_row, text in ((True, it["text"][end:]), (False, nxt)):
            if (m := TIME_RX.search(text)):
                ap = m.group(3)
                if not ap and same_row:
                    if (a := re.match(r"\s*(?:[\d\s-]*\s)?([apf]\.?m\.?)\b", nxt, re.I)):
                        ap = a.group(1)
                return d_iso, to_24h(int(m.group(1)), int(m.group(2)), ap)
        return d_iso, None
    return None, None


def _detect_reference(items: list[dict], provider: str) -> str | None:
    if provider == "BDO":
        for it in items:
            if (m := BN_REF.search(it["text"])):
                return f"BN{m.group(1)}{m.group(2)}"
    if provider == "GCash":
        for idx, it in enumerate(items):
            m = REF_LABEL.search(it["text"])
            if not m:
                continue
            digits = re.sub(r"\D", "", _cut_at_date(it["text"][m.end() :]))
            if len(digits) < 13 and idx + 1 < len(items):
                lead = re.match(r"\s*([\d\s]+)", items[idx + 1]["text"])
                if lead:
                    digits += re.sub(r"\D", "", lead.group(1))
            if len(digits) >= 13:
                return digits[:13]
    if provider in ("BPI", "MariBank"):
        for it in items:
            m = REF_LABEL.search(it["text"])
            if m and (d := re.search(r"(?<!\d)\d{6}(?!\d)", it["text"][m.end() :])):
                return d.group(0)

    for idx, it in enumerate(items):
        m = REF_LABEL.search(it["text"])
        if not m:
            continue
        rest = _cut_at_date(it["text"][m.end() :]).strip(" :#.-")
        if len(re.findall(r"\d", rest)) >= 4:
            val = rest
            if idx + 1 < len(items):
                nxt = items[idx + 1]
                if re.fullmatch(r"[\d\s-]{4,}", nxt["text"].strip()) and 0 <= nxt["box"][1] - it["box"][3] <= 25:
                    val += nxt["text"]
            ref = re.sub(r"[^A-Za-z0-9]", "", val).upper()
            if provider == "GoTyme" and (gm := re.fullmatch(r"IT[O0](\d{15})", ref)):
                return "ITO" + gm.group(1)
            return ref
        for nxt in items[idx + 1 : idx + 3]:
            t = nxt["text"].strip()
            if OTHER_REF_LABEL.search(t):
                break
            if len(re.findall(r"\d", t)) >= 4:
                ref = re.sub(r"[^A-Za-z0-9]", "", t).upper()
                if provider == "GoTyme" and (gm := re.fullmatch(r"IT[O0](\d{15})", ref)):
                    return "ITO" + gm.group(1)
                return ref
    return None


def parse_items(items: list[dict], source_file: str) -> dict[str, Any]:
    provider = _detect_provider(items)
    p_date, p_time = _parse_datetime(items)

    amount = None
    for lbl in AMOUNT_LABELS:
        if (v := _money_after(items, lbl)) is not None:
            amount = abs(v)
            break
    if amount is None:
        plain = [it for it in items if not FEE_LABEL.search(it["text"]) and not TOTAL_LABEL.search(it["text"])]
        for it in plain:
            if CURRENCY_MARK.search(it["text"]) and (v := _money_in(it["text"])) is not None:
                amount = abs(v)
                break
    if amount is None:
        for it in items:
            if (m := re.search(r"-\s*(\d{1,3}(?:,\d{3})*|\d+)\.(\d{2})(?!\d)", it["text"])):
                amount = Decimal(m.group(1).replace(",", "") + "." + m.group(2))
                break

    fee = _money_after(items, FEE_LABEL, allow_free=True)
    total = _money_after(items, TOTAL_LABEL)
    whole = " ".join(i["text"] for i in items)
    cm = CURRENCY_CODE.search(whole)
    currency = cm.group(1) if cm else "PHP"

    if re.search(r"\bpending\b|\bin progress\b", whole, re.I) or any(
        re.fullmatch(r"\s*processing\s*", i["text"], re.I) for i in items
    ):
        txn_status = "pending"
    elif re.search(r"\bfailed\b|\bunsuccessful\b|\bdeclined\b|\brejected\b", whole, re.I):
        txn_status = "failed"
    else:
        txn_status = "successful"

    sender = next(
        (m.group(1).strip() for it in items if (m := FROM_NAME.match(it["text"])) and not re.search(r"\d", m.group(1))),
        None,
    )
    recipient = next((m.group(0).strip() for it in items if (m := MASKED_NAME.search(it["text"]))), None)

    return {
        "provider": provider,
        "txn_status": txn_status,
        "amount": None if amount is None else f"{abs(amount):.2f}",
        "fee": None if fee is None else f"{abs(fee):.2f}",
        "total": None if total is None else f"{abs(total):.2f}",
        "currency": currency,
        "printed_date": p_date,
        "printed_time": p_time,
        "reference_number": _detect_reference(items, provider),
        "sender_name": sender,
        "recipient_name": recipient,
        "source_file": source_file,
    }


def _preprocess(path: Path):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = im.size
        longest = max(w, h)
        if longest > MAX_SIDE:
            scale = MAX_SIDE / longest
            im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        return np.asarray(im)[:, :, ::-1].copy()


def _merge_rows(dets: list[dict], tol: float = 0.5) -> list[dict]:
    import numpy as np

    rows = []
    for d in sorted(dets, key=lambda d: (d["box"][1] + d["box"][3]) / 2):
        yc = (d["box"][1] + d["box"][3]) / 2
        h = d["box"][3] - d["box"][1]
        for r in reversed(rows[-2:]):
            if abs(yc - r["yc0"]) <= tol * max(h, r["h0"]):
                r["members"].append(d)
                break
        else:
            rows.append({"yc0": yc, "h0": h, "members": [d]})

    regions = []
    for r in rows:
        ms = sorted(r["members"], key=lambda d: d["box"][0])
        boxes = np.array([m["box"] for m in ms])
        regions.append({
            "box": [float(boxes[:, 0].min()), float(boxes[:, 1].min()), float(boxes[:, 2].max()), float(boxes[:, 3].max())],
            "rapid": " ".join(m["rapid"] for m in ms),
        })
    return regions


def _normalize(regions: list[dict], shape, key: str) -> list[dict]:
    h, w = shape[:2]
    return [
        {
            "text": r[key],
            "box": [
                int(r["box"][0] / w * 1000),
                int(r["box"][1] / h * 1000),
                int(r["box"][2] / w * 1000),
                int(r["box"][3] / h * 1000),
            ],
        }
        for r in regions
    ]


def _glm_read_row(img, box, pad: int = 6, min_h: int = 64) -> str:
    import cv2
    from ollama import chat

    h, w = img.shape[:2]
    x1, y1, x2, y2 = box
    crop = img[max(int(y1) - pad, 0) : min(int(y2) + pad, h), max(int(x1) - pad, 0) : min(int(x2) + pad, w)]
    if crop.shape[0] < min_h:
        s = min_h / crop.shape[0]
        crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
    _, buf = cv2.imencode(".png", crop)
    resp = chat(
        model=GLM_MODEL,
        messages=[{"role": "user", "content": "Text Recognition:", "images": [buf.tobytes()]}],
        keep_alive="30m",
        options={"temperature": 0, "num_predict": 64},
    )
    return resp.message.content.strip()


def process_image(path: Path, engine, *, glm_fallback: bool = False) -> dict[str, Any]:
    img = _preprocess(path)
    result = engine(img)
    dets = []
    if result is not None and result.boxes is not None:
        for box, txt in zip(result.boxes, result.txts):
            x1, y1 = box.min(axis=0)
            x2, y2 = box.max(axis=0)
            dets.append({"box": [float(x1), float(y1), float(x2), float(y2)], "rapid": txt})

    regions = _merge_rows(dets)
    rapid_items = _normalize(regions, img.shape, "rapid")
    parsed = parse_items(rapid_items, str(path))
    rapid_reasons = store.needs_review(store.normalize_payload(parsed))

    if glm_fallback and rapid_reasons:
        for r in regions:
            try:
                r["glm"] = _glm_read_row(img, r["box"])
            except Exception:
                r["glm"] = r["rapid"]
        glm_items = _normalize(regions, img.shape, "glm")
        glm_parsed = parse_items(glm_items, str(path))
        glm_reasons = store.needs_review(store.normalize_payload(glm_parsed))
        if len(glm_reasons) <= len(rapid_reasons):
            parsed = glm_parsed
            parsed["_ocr_engine"] = "glm_fallback"
        else:
            parsed["_ocr_engine"] = "rapid"
    else:
        parsed["_ocr_engine"] = "rapid"

    return parsed


def collect_images(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found.extend(sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in IMAGE_EXTS))
        elif p.is_file():
            found.append(p)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline RapidOCR (+ optional GLM-OCR fallback) receipt parser.")
    ap.add_argument("paths", nargs="*", help="Receipt image file(s) or directory")
    ap.add_argument("--check", action="store_true", help="Check installed local OCR dependencies and exit")
    ap.add_argument("--glm-fallback", action="store_true", help="Fallback to Ollama glm-ocr:q8_0 on needs_review receipts")
    ap.add_argument("--db", help="If provided, also validate/dedupe/store parsed receipts into this SQLite DB")
    args = ap.parse_args()

    if args.check:
        print(json.dumps(check_environment(), indent=2))
        return 0

    if not args.paths:
        ap.error("Provide at least one image path or directory (or use --check).")

    env = check_environment()
    if not env["offline_rapid_ready"]:
        print(
            "Error: offline RapidOCR dependencies missing. Install with:\n"
            "  pip install rapidocr opencv-python-headless pillow",
            file=sys.stderr,
        )
        return 1

    from rapidocr import RapidOCR

    engine = RapidOCR()
    images = collect_images(args.paths)
    parsed_list = [process_image(img_path, engine, glm_fallback=args.glm_fallback) for img_path in images]

    if args.db:
        conn = store.connect(args.db)
        try:
            output = [store.log_transaction(conn, rec) for rec in parsed_list]
        finally:
            conn.close()
    else:
        output = parsed_list

    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
