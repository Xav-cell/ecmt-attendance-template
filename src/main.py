import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.calculator import analyze_attendance, parse_timetable_csv
from src.build_dashboard import build_encrypted_dashboard_data
from src.fedena_client import FedenaClient
from src.telegram_bot import format_daily_report, format_failure_report, send_telegram_message

IST = timezone(timedelta(hours=5, minutes=30))


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def run(dry_run: bool = False) -> int:
    now_ist = datetime.now(IST)
    today = now_ist.date()
    ts_display = now_ist.strftime("%d/%m/%Y %I:%M %p IST")

    username = os.environ.get("FEDENA_USERNAME", "").strip()
    password = os.environ.get("FEDENA_PASSWORD", "").strip()
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if not username or not password:
        raise RuntimeError("Missing FEDENA_USERNAME or FEDENA_PASSWORD environment variables.")

    settings = load_json(ROOT / "config/settings.json", {"target_percentage": 75.0, "low_margin_percentage": 80.0})
    overrides = load_json(ROOT / "config/calendar_overrides.json", {"cancel_classes": [], "force_working": []})
    warnings = []

    client = FedenaClient(username, password)
    client.login()

    meta = client.get_attendance_form_meta()
    overall_raw = client.fetch_attendance_report(meta["token"], "", "Overall")["summary"]
    if not overall_raw:
        raise RuntimeError("Overall attendance report returned empty summary.")

    subjects_raw = []
    for s in meta["subjects"]:
        if not s["id"]:
            continue
        sm = client.fetch_attendance_report(meta["token"], s["id"], "Overall")["summary"]
        subjects_raw.append({"id": s["id"], "name": s["name"], **sm})

    # Monthly attendance for current month
    m_val = f"{today.month:02d}"
    monthly = client.fetch_monthly_attendance(meta["token"], subjects_raw, m_val, str(today.year))

    # Timetable (live CSV with fallback)
    fallback_csv = ROOT / "data/fallback_timetable.csv"
    try:
        tt_raw = client.fetch_timetable_csv()
        fallback_csv.write_text(tt_raw["raw_csv"], encoding="utf-8")
        timetable = parse_timetable_csv(tt_raw["raw_csv"])
        timetable["source"] = "portal_live"
    except Exception as exc:
        warnings.append(f"Used fallback timetable ({exc})")
        if not fallback_csv.exists():
            raise RuntimeError("Timetable extraction failed and no fallback CSV exists.")
        timetable = parse_timetable_csv(fallback_csv.read_text(encoding="utf-8"))
        timetable["source"] = "fallback_csv"

    # Calendar (current + next month)
    cal_events = []
    ny, nm = next_month(today.year, today.month)
    for y, m in [(today.year, today.month), (ny, nm)]:
        try:
            cal_events.extend(client.fetch_calendar_month(y, m))
        except Exception as exc:
            warnings.append(f"Calendar {y}-{m:02d} failed ({exc})")

    # News
    news = []
    try:
        news = client.fetch_news(limit=10)
    except Exception as exc:
        warnings.append(f"News fetch failed ({exc})")

    analysis = analyze_attendance(overall_raw, subjects_raw, timetable, cal_events, overrides, settings, today)
    upcoming_cal = sorted(
        [e for e in cal_events if e["date"] >= today.isoformat()],
        key=lambda x: x["date"],
    )

    payload = {
        "meta": {
            "date": today.isoformat(),
            "date_display": today.strftime("%d/%m/%Y"),
            "extracted_at_ist": ts_display,
            "extracted_at_iso": now_ist.isoformat(),
            "student_id": client.student_id,
            "target_percentage": settings.get("target_percentage", 75.0),
            "status": "partial" if warnings else "success",
            "warnings": warnings,
        },
        "analysis": analysis,
        "monthly": monthly,
        "timetable": timetable,
        "calendar_events": cal_events,
        "upcoming_calendar": upcoming_cal,
        "news": news,
    }

    save_json(ROOT / "data/latest.json", payload)

    # Append/update daily history snapshot
    history_path = ROOT / "data/history.json"
    history = load_json(history_path, [])
    snap = {
        "date": today.isoformat(),
        "overall_pct": analysis["overall"]["percentage"],
        "present": analysis["overall"]["present"],
        "working_hours": analysis["overall"]["working_hours"],
        "below_75_count": len(analysis["attention_required"]),
    }
    history = [h for h in history if h.get("date") != today.isoformat()]
    history.append(snap)
    history.sort(key=lambda x: x["date"])
    save_json(history_path, history[-180:])

    dash_pw = os.environ.get('DASHBOARD_PASSPHRASE', '').strip()
    if dash_pw:
        build_encrypted_dashboard_data(dash_pw)

    report_text = format_daily_report(payload)
    if dry_run:
        print(report_text)
    else:
        if not tg_token or not tg_chat:
            raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID.")
        send_telegram_message(tg_token, tg_chat, report_text)
        print("Telegram report sent successfully.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Print Telegram report instead of sending.")
    args = parser.parse_args()
    try:
        return run(dry_run=args.dry_run)
    except Exception as exc:
        ts = datetime.now(IST).strftime("%d/%m/%Y %I:%M %p IST")
        print(f"ERROR: {exc}", file=sys.stderr)
        if not args.dry_run:
            tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
            if tg_token and tg_chat:
                try:
                    send_telegram_message(tg_token, tg_chat, format_failure_report(str(exc), ts))
                except Exception:
                    pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
