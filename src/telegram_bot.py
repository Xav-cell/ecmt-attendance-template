import requests


def split_message(text: str, max_len: int = 3900) -> list[str]:
    if len(text) <= max_len:
        return [text]
    chunks, current = [], []
    length = 0
    for line in text.splitlines(keepends=True):
        if length + len(line) > max_len and current:
            chunks.append("".join(current).rstrip())
            current, length = [], 0
        current.append(line)
        length += len(line)
    if current:
        chunks.append("".join(current).rstrip())
    return chunks


def send_telegram_message(bot_token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    for chunk in split_message(text):
        r = requests.post(
            url,
            json={"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True},
            timeout=20,
        )
        r.raise_for_status()


def format_daily_report(payload: dict) -> str:
    meta = payload["meta"]
    an = payload["analysis"]
    ov = an["overall"]
    monthly = payload.get("monthly", {})

    tv = an.get("today_verdict")
    today_lines = []
    if tv:
        if tv["type"] == "class_day":
            if tv["safe_to_skip"]:
                today_lines.append(f"TODAY ({tv['day'][:3]}): SAFE TO SKIP ({tv['periods']}p | Overall after skip: {tv['projected_overall_if_skipped']}%)")
            else:
                blk = ", ".join(tv.get("blockers", [])[:3])
                today_lines.append(f"TODAY ({tv['day'][:3]}): GO TO COLLEGE ({tv['periods']}p)")
                today_lines.append(f"Skipping drops <75%: {blk}")
        else:
            today_lines.append(f"TODAY ({tv['day'][:3]}): {tv['type'].upper()} — {tv.get('title', 'No classes')}")

    lines = [
        "COLLEGE ATTENDANCE REPORT",
        f"Date: {meta['date_display']} ({meta['extracted_at_ist']})",
        "",
        *today_lines,
        *( [""] if today_lines else [] ),
        "OVERALL",
        f"Attendance: {ov['percentage']}% ({ov['present']}/{ov['working_hours']})",
        f"Status: {'Above 75%' if (ov['percentage'] or 0) >= meta['target_percentage'] else 'BELOW 75%'}",
    ]
    if ov["periods_needed"] > 0:
        lines.append(f"Needed for 75%: +{ov['periods_needed']} consecutive periods")
    else:
        lines.append(f"Overall buffer: {ov['skippable_periods']} periods")

    if monthly and monthly.get("total_working_hours", 0) > 0:
        lines.append(
            f"This Month ({monthly['month']}/{monthly['year']}, calc. from subjects): "
            f"{monthly['percentage']}% ({monthly['total_present']}/{monthly['total_working_hours']})"
        )

    lines.append("")
    lines.append("SUBJECT-WISE ATTENDANCE")
    for s in an["subjects"]:
        if s["working_hours"] == 0:
            continue
        tag = "[!]" if s["status"] == "below_target" else ("[~]" if s["status"] == "low_margin" else "[OK]")
        lines.append(f"{tag} {s['name']}: {s['percentage']}% ({s['present']}/{s['working_hours']})")

    lines.append("")
    lines.append("ATTENTION REQUIRED & RECOVERY PLAN")
    if an["attention_required"]:
        for s in an["attention_required"]:
            rec = s.get("recovery_projection") or {}
            if rec.get("status") == "projected":
                rec_txt = f"est. by {rec['date']}"
            elif rec.get("status") == "beyond_timetable_end":
                rec_txt = f"only {rec.get('periods_available', 0)}p left before timetable end"
            else:
                rec_txt = "beyond projection window"
            lines.append(f"- {s['name']}: need +{s['periods_needed']}p ({rec_txt})")
    else:
        lines.append("All active subjects are at or above 75%.")

    if an["low_margin"]:
        lm = ", ".join(f"{s['name']} ({s['percentage']}%)" for s in an["low_margin"])
        lines.append(f"Low margin (75-80%): {lm}")

    lines.append("")
    lines.append("UPCOMING CALENDAR")
    upcoming_cal = payload.get("upcoming_calendar", [])
    if upcoming_cal:
        for ev in upcoming_cal[:6]:
            lines.append(f"- {ev['date']} [{ev['category'].upper()}]: {ev['title']}")
    else:
        lines.append("No upcoming holidays/exams listed on portal.")

    lines.append("")
    lines.append("SAFE DAYS TO SKIP (Today + Next 14 class days)")
    safe_days = an.get("safe_days", [])
    if safe_days:
        for d in safe_days[:5]:
            lines.append(f"- {d['date']} ({d['day'][:3]}) | Overall after skip: {d['projected_overall_if_skipped']}%")
    else:
        lines.append("None right now (every upcoming day drops >=1 subject below 75%).")

    lines.append("")
    lines.append("DATA STATUS")
    status_line = f"Status: {meta['status'].upper()}"
    if not an["sum_check"]["matches_overall"]:
        status_line += " | Warning: subject sum != overall"
    lines.append(status_line)
    if meta.get("warnings"):
        for w in meta["warnings"]:
            lines.append(f"Warning: {w}")
    lines.append("Note: Projections assume current timetable and known holidays only.")

    return "\n".join(lines)


def format_failure_report(error_msg: str, timestamp_ist: str) -> str:
    return (
        "COLLEGE ATTENDANCE REPORT — EXTRACTION FAILED\n"
        f"Time: {timestamp_ist}\n"
        f"Error: {error_msg}\n"
        "No attendance numbers were updated. Check GitHub Actions logs."
    )
