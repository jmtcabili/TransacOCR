---
name: transacocr
description: >-
  Extract, validate, deduplicate, log, and report Philippine e-wallet and bank
  transfer receipts (GCash, Maya, BDO, BPI, MariBank, GoTyme, Wise) into SQLite
  with daily CSV reports. Supports zero-install vision mode and optional local
  RapidOCR / GLM-OCR batch processing.
---

# TransacOCR — Philippine Receipt Extraction & Daily Reporting

Use this skill whenever the user wants to read e-wallet or bank transfer receipt
screenshots, log them to a SQLite ledger with deduplication and review flags, or
generate an End-of-day (EOD) summary and CSV report.

## Modes

Choose the mode that fits the user's task:

1. **Quick Mode (default — zero installs, stdlib only)**
   - Use for single receipts or small batches when you can view the image directly.
   - Read the receipt image yourself using the provider rules in
     [references/providers.md](references/providers.md).
   - Pipe the extracted JSON into `scripts/store.py` for deterministic validation,
     deduplication, `needs_review` classification, and SQLite persistence.

2. **Batch / Offline Mode (optional — requires `rapidocr`, optional `ollama`)**
   - Use for large folders of screenshots or when the user wants 100% offline/local OCR.
   - Check available local OCR engines first:
     ```bash
     python3 scripts/parse_receipt.py --check
     ```
   - If `rapidocr` is not installed and the user wants offline batch mode, ask
     before installing: `pip install rapidocr opencv-python-headless pillow`.
   - For the best offline accuracy (99.4% provider / 98.1% amount / 95.3% reference),
     run RapidOCR first with `--glm-fallback` (requires `ollama` with `glm-ocr:q8_0`;
     only invoked on receipts that fail validation, ~14% of images).

## Workflow

### Step 1: Extract Transaction Fields

In **Quick Mode**, inspect the receipt image and construct a JSON object with these
fields (use `null` when unreadable — never guess a reference number or amount):

```json
{
  "provider": "GCash",
  "txn_status": "successful",
  "transaction_type": "Express Send",
  "amount": "300.00",
  "fee": "0.00",
  "total": "300.00",
  "currency": "PHP",
  "printed_date": "2026-12-07",
  "printed_time": "14:30",
  "reference_number": "0040346171731",
  "sender_name": "Juan Dela Cruz",
  "recipient_name": "JO.....A C.",
  "recipient_account": null,
  "source_file": "receipt_01.jpg"
}
```

Key normalization rules (see [references/providers.md](references/providers.md) for
provider-specific details):
- `provider`: One of `GCash`, `Maya`, `BDO`, `BPI`, `MariBank`, `GoTyme`, `Wise`, or `other`.
  Always identify the **issuing (sender's) app/bank**, not the recipient's wallet.
- `printed_date`: ISO `YYYY-MM-DD` (Philippine numeric dates `dd/mm/yyyy` must be converted).
- `printed_time`: 24-hour `HH:MM`.
- `reference_number`: Uppercase alphanumeric only (strip spaces, hyphens, `#`).
- `amount` / `fee` / `total`: Positive decimal string with 2 decimal places (`"1250.00"`).
- `currency`: 3-letter ISO code, default `"PHP"`.
- `txn_status`: `"successful"`, `"pending"`, `"failed"`, or `"unknown"`.

In **Batch / Offline Mode**, run:
```bash
# Parse a single image or a folder of images to JSON
python3 scripts/parse_receipt.py path/to/receipts/

# Or parse and log directly into SQLite (with optional GLM-OCR fallback)
python3 scripts/parse_receipt.py path/to/receipts/ --db ./transacocr.db --glm-fallback
```

### Step 2: Validate, Deduplicate & Store in SQLite

Pipe one JSON object (or a JSON array of objects) into `scripts/store.py`:

```bash
echo '<json>' | python3 scripts/store.py --db ./transacocr.db
```

`store.py` deterministically applies all domain rules:
- **Needs review**: Flags `missing_amount`, `missing_date`, `missing_reference`,
  `not_successful` (`txn_status != "successful"`), or `non_php` (`currency != "PHP"`).
  An unrecognised `provider` (`other`) alone does **not** trigger `needs_review`.
- **Deduplication**: Checks `(provider, reference_number, printed_date)` against
  existing `clean` / `needs_review` rows. Duplicates are recorded with
  `outcome = "duplicate"` and excluded from daily totals.
- Prints a JSON summary of every stored row (`id`, `outcome`, `review_reasons`, `duplicate_of`).

### Step 3: Generate End-of-Day Report & CSV

```bash
# Print text summary for a specific date (defaults to today in Asia/Manila)
python3 scripts/report.py --db ./transacocr.db --date 2026-12-07

# Also export UTF-8-BOM CSV (Excel-safe)
python3 scripts/report.py --db ./transacocr.db --date 2026-12-07 --csv transactions-2026-12-07.csv
```

Report rules:
- **Totals & per-provider counts** include only `outcome = 'clean'` rows whose
  `printed_date` matches the target day.
- **Needs-review items** are listed separately (and included in the CSV) but **never
  counted in totals**. Undated `needs_review` items appear on the day they were logged.
- **Duplicates** are excluded from both totals and review lists.

## Guardrails

- Never invent or extrapolate missing digits in a reference number or amount;
  set them to `null` so `store.py` flags the receipt as `needs_review`.
- Always confirm with the user before installing Python packages (`rapidocr`, etc.)
  or pulling Ollama models.
