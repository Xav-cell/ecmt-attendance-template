import csv
import io
import math
import re
from datetime import date, datetime, timedelta
from fractions import Fraction

DAYS_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def parse_timetable_csv(raw_csv: str) -> dict:
    rows = list(csv.reader(io.StringIO(raw_csv)))
    header = rows[0][0].strip() if rows and rows[0] else ""
    start_date = end_date = None
    m = re.search(r"(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})", header)
    if m:
        start_date = datetime.strptime(m.group(1), "%d/%m/%Y").date().isoformat()
        end_date = datetime.strptime(m.group(2), "%d/%m/%Y").date().isoformat()

    schedule = {d: [] for d in DAYS_ORDER}
    current_periods = []
    current_times = []

    for row in rows:
        if not row:
            continue
        first = row[0].strip()
        if len(row) > 1 and row[1].strip().startswith("PERIOD"):
            current_periods = [c.strip() for c in row[1:]]
        elif len(row) > 1 and re.search(r"\d{2}:\d{2}\s*(AM|PM)", row[1].strip()):
            current_times = [c.strip() for c in row[1:]]
        elif first in schedule:
            day_slots = []
            for idx, subj in enumerate(row[1:]):
                subj = subj.strip()
                if subj:
                    day_slots.append({
                        "period": current_periods[idx] if idx < len(current_periods) else f"PERIOD {idx+1}",
                        "time": current_times[idx] if idx < len(current_times) else "",
                        "subject": subj,
                    })
            schedule[first] = day_slots

    return {"header": header, "start_date": start_date, "end_date": end_date, "days": schedule}


def periods_needed_for_target(present: int, total: int, target_pct: float = 75.0) -> int:
    if total == 0:
        return 0
    r = Fraction(str(target_pct)) / 100
    if Fraction(present, total) >= r:
        return 0
    return max(0, math.ceil((r * total - present) / (1 - r)))


def skippable_periods(present: int, total: int, target_pct: float = 75.0) -> int:
    if total == 0:
        return 0
    r = Fraction(str(target_pct)) / 100
    if Fraction(present, total) < r:
        return 0
    return max(0, math.floor((present - r * total) / r))


def risk_status(pct: float | None, target_pct: float, low_margin_pct: float) -> str:
    if pct is None:
        return "inactive"
    if pct < target_pct:
        return "below_target"
    if pct < low_margin_pct:
        return "low_margin"
    return "safe"


def build_cancelled_dates(calendar_events: list[dict], overrides: dict) -> dict[str, dict]:
    cancelled = {}
    for ev in calendar_events:
        if ev.get("category") in ("holiday", "exam"):
            cancelled[ev["date"]] = {"category": ev["category"], "title": ev.get("title", ""), "source": "portal"}
    for ov in overrides.get("cancel_classes", []):
        if ov.get("date"):
            cancelled[ov["date"]] = {
                "category": ov.get("category", "holiday"),
                "title": ov.get("title", "Manual override"),
                "source": "override",
            }
    for dt in overrides.get("force_working", []):
        cancelled.pop(dt, None)
    return cancelled


def project_recovery_date(
    subject_name: str,
    needed: int,
    timetable: dict,
    cancelled_dates: dict[str, dict],
    start_from: date,
    max_days: int = 45,
) -> dict:
    if needed <= 0:
        return {"date": None, "status": "already_at_target", "periods_available": 0}

    tt_end = date.fromisoformat(timetable["end_date"]) if timetable.get("end_date") else None
    acc = 0
    for offset in range(0, max_days):
        d = start_from + timedelta(days=offset)
        if tt_end and d > tt_end:
            return {"date": None, "status": "beyond_timetable_end", "periods_available": acc}
        day_name = d.strftime("%A")
        if day_name == "Sunday" or d.isoformat() in cancelled_dates:
            continue
        slots = timetable["days"].get(day_name, [])
        count = sum(1 for s in slots if s["subject"].upper() == subject_name.upper())
        acc += count
        if acc >= needed:
            return {"date": d.isoformat(), "status": "projected", "periods_available": acc}
    return {"date": None, "status": "beyond_horizon", "periods_available": acc}


def analyze_attendance(
    overall_raw: dict,
    subjects_raw: list[dict],
    timetable: dict,
    calendar_events: list[dict],
    overrides: dict,
    settings: dict,
    today: date,
) -> dict:
    target = float(settings.get("target_percentage", 75.0))
    low_margin = float(settings.get("low_margin_percentage", 80.0))
    proj_days = int(settings.get("projection_days", 45))
    safe_lookahead = int(settings.get("safe_day_lookahead", 14))

    cancelled = build_cancelled_dates(calendar_events, overrides)

    ov_w = overall_raw.get("working_hours", 0)
    ov_p = overall_raw.get("present", 0)
    ov_pct = round((ov_p / ov_w) * 100, 2) if ov_w > 0 else None

    overall = {
        "working_hours": ov_w,
        "present": ov_p,
        "absent": max(0, ov_w - ov_p),
        "percentage": ov_pct,
        "status": risk_status(ov_pct, target, low_margin),
        "periods_needed": periods_needed_for_target(ov_p, ov_w, target),
        "skippable_periods": skippable_periods(ov_p, ov_w, target),
    }

    subjects = []
    subj_map = {}
    sum_w = sum_p = 0
    for s in subjects_raw:
        w = s.get("working_hours", 0)
        p = s.get("present", 0)
        sum_w += w
        sum_p += p
        pct = round((p / w) * 100, 2) if w > 0 else None
        needed = periods_needed_for_target(p, w, target)
        skip_ok = skippable_periods(p, w, target)
        rec = project_recovery_date(s["name"], needed, timetable, cancelled, today, proj_days) if needed > 0 else None
        entry = {
            "id": s["id"],
            "name": s["name"],
            "working_hours": w,
            "present": p,
            "absent": max(0, w - p),
            "percentage": pct,
            "status": risk_status(pct, target, low_margin),
            "periods_needed": needed,
            "skippable_periods": skip_ok,
            "recovery_projection": rec,
        }
        subjects.append(entry)
        subj_map[s["name"].upper()] = entry

    # Safe-day-to-skip simulation (assuming attendance up to each day is held at current baseline)
    tt_end = date.fromisoformat(timetable["end_date"]) if timetable.get("end_date") else None
    upcoming_days = []
    checked = 0
    for offset in range(0, 45):
        if checked >= safe_lookahead:
            break
        d = today + timedelta(days=offset)
        if tt_end and d > tt_end:
            break
        day_name = d.strftime("%A")
        if day_name == "Sunday":
            if offset == 0:
                upcoming_days.append({
                    "date": d.isoformat(),
                    "day": day_name,
                    "is_today": True,
                    "type": "sunday",
                    "title": "Sunday — No classes",
                    "safe_to_skip": None,
                    "periods": 0,
                })
            continue
        if d.isoformat() in cancelled:
            upcoming_days.append({
                "date": d.isoformat(),
                "day": day_name,
                "is_today": offset == 0,
                "type": cancelled[d.isoformat()]["category"],
                "title": cancelled[d.isoformat()]["title"],
                "safe_to_skip": None,
                "periods": 0,
            })
            continue
        slots = timetable["days"].get(day_name, [])
        if not slots:
            if offset == 0:
                upcoming_days.append({
                    "date": d.isoformat(),
                    "day": day_name,
                    "is_today": True,
                    "type": "no_classes",
                    "title": f"{day_name} — No scheduled classes",
                    "safe_to_skip": None,
                    "periods": 0,
                })
            continue
        checked += 1

        counts = {}
        for sl in slots:
            key = sl["subject"].upper()
            counts[key] = counts.get(key, 0) + 1

        day_periods = len(slots)
        proj_ov_pct = round((ov_p / (ov_w + day_periods)) * 100, 2) if (ov_w + day_periods) > 0 else 100.0
        blockers = []
        if proj_ov_pct < target:
            blockers.append(f"OVERALL ({proj_ov_pct}%)")

        for sname, cnt in counts.items():
            st = subj_map.get(sname)
            if not st:
                continue
            new_pct = round((st["present"] / (st["working_hours"] + cnt)) * 100, 2)
            if new_pct < target:
                blockers.append(f"{st['name']} ({new_pct}%, -{cnt}p)")

        upcoming_days.append({
            "date": d.isoformat(),
            "day": day_name,
            "is_today": offset == 0,
            "type": "class_day",
            "periods": day_periods,
            "safe_to_skip": len(blockers) == 0,
            "projected_overall_if_skipped": proj_ov_pct,
            "blockers": blockers,
        })

    return {
        "overall": overall,
        "sum_check": {
            "subjects_present": sum_p,
            "subjects_working": sum_w,
            "matches_overall": (sum_p == ov_p and sum_w == ov_w),
        },
        "subjects": subjects,
        "attention_required": [s for s in subjects if s["status"] == "below_target"],
        "low_margin": [s for s in subjects if s["status"] == "low_margin"],
        "today_verdict": next((d for d in upcoming_days if d.get("is_today")), None),
        "upcoming_days": upcoming_days,
        "safe_days": [d for d in upcoming_days if d.get("safe_to_skip") is True],
    }
