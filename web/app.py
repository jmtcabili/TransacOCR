"""Flask application serving the TransacOCR Transaction Editor API and UI."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, Response, g, jsonify, render_template, request, send_file

from web.db import (
    ConflictError,
    NotFoundError,
    ValidationError,
    get_transaction,
    list_transactions,
    open_db,
    parse_sort_spec,
    update_transaction,
)
from web.reporting import build_daily_report, render_report_csv, serialize_report


def create_app(db_path: str | None = None, tz_name: str | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )

    resolved_db = db_path or str(
        Path(os.environ.get("DB_PATH", "./transacocr.db")).expanduser().resolve()
    )
    resolved_tz = tz_name or os.environ.get("TZ_NAME", "Asia/Manila")

    app.config["DB_PATH"] = resolved_db
    app.config["TZ_NAME"] = resolved_tz

    def get_conn():
        if "db_conn" not in g:
            g.db_conn = open_db(app.config["DB_PATH"])
        return g.db_conn

    @app.teardown_appcontext
    def close_conn(_exc=None):
        conn = g.pop("db_conn", None)
        if conn is not None:
            conn.close()

    @app.get("/")
    def index():
        tz = ZoneInfo(app.config["TZ_NAME"])
        today = datetime.now(tz).date().isoformat()
        return render_template("index.html", today=today, tz_name=app.config["TZ_NAME"])

    @app.get("/api/transactions")
    def api_list_transactions():
        try:
            sorts = parse_sort_spec(request.args.get("sort"))
            page = int(request.args.get("page", "1"))
            page_size = int(request.args.get("page_size", "25"))
            chat_id_raw = request.args.get("chat_id")
            chat_id = int(chat_id_raw) if chat_id_raw else None
            data = list_transactions(
                get_conn(),
                date=request.args.get("date") or None,
                provider=request.args.get("provider") or None,
                review=request.args.get("review") or None,
                search=request.args.get("search") or None,
                sort=sorts,
                chat_id=chat_id,
                page=page,
                page_size=page_size,
            )
            return jsonify(data)
        except (ValidationError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/transactions/<int:receipt_id>")
    def api_get_transaction(receipt_id: int):
        try:
            return jsonify(get_transaction(get_conn(), receipt_id))
        except NotFoundError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.route("/api/transactions/<int:receipt_id>", methods=["PUT", "PATCH"])
    def api_update_transaction(receipt_id: int):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSON object body is required."}), 400
        try:
            updated = update_transaction(get_conn(), receipt_id, payload)
            return jsonify(updated)
        except NotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValidationError as exc:
            return jsonify({"error": str(exc)}), 400
        except ConflictError as exc:
            return jsonify({"error": str(exc)}), 409

    @app.get("/api/transactions/<int:receipt_id>/image")
    def api_transaction_image(receipt_id: int):
        try:
            row = get_transaction(get_conn(), receipt_id)
        except NotFoundError as exc:
            return jsonify({"error": str(exc)}), 404
        stored = row.get("stored_path")
        if not stored:
            return jsonify({"error": "No image stored for this receipt."}), 404
        path = Path(stored)
        if not path.is_file():
            return jsonify({"error": "Image file not found on disk."}), 404
        return send_file(path, mimetype=row.get("mime_type") or None)

    @app.get("/api/report")
    def api_get_report():
        tz = ZoneInfo(app.config["TZ_NAME"])
        today = datetime.now(tz).date().isoformat()
        day = (request.args.get("date") or today).strip()
        chat_id_raw = request.args.get("chat_id")
        try:
            chat_id = int(chat_id_raw) if chat_id_raw else None
            rep = build_daily_report(get_conn(), day, tz, chat_id=chat_id)
        except ValueError:
            return jsonify({"error": f"Invalid date: {day!r}. Expected YYYY-MM-DD."}), 400
        return jsonify(serialize_report(rep, is_today=(day == today)))

    @app.get("/api/report/csv")
    def api_get_report_csv():
        tz = ZoneInfo(app.config["TZ_NAME"])
        today = datetime.now(tz).date().isoformat()
        day = (request.args.get("date") or today).strip()
        chat_id_raw = request.args.get("chat_id")
        try:
            chat_id = int(chat_id_raw) if chat_id_raw else None
            rep = build_daily_report(get_conn(), day, tz, chat_id=chat_id)
        except ValueError:
            return jsonify({"error": f"Invalid date: {day!r}. Expected YYYY-MM-DD."}), 400
        csv_bytes = render_report_csv(rep)
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="transactions-{day}.csv"',
            },
        )

    return app


def main() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    app = create_app()
    host = os.environ.get("WEB_HOST", "127.0.0.1")
    port = int(os.environ.get("WEB_PORT", "5000"))
    if os.environ.get("FLASK_DEBUG") == "1":
        app.run(host=host, port=port, debug=True)
    else:
        from waitress import serve
        print(f"Serving TransacOCR on http://{host}:{port}")
        serve(app, host=host, port=port)


if __name__ == "__main__":
    main()
