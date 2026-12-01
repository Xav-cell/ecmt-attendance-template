import re
import subprocess
from pathlib import Path

WF = Path(__file__).resolve().parent.parent / ".github/workflows/daily_attendance.yml"


def parse_ist_time(raw: str) -> tuple[int, int]:
    s = raw.strip().upper()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})\s*(AM|PM)?", s)
    if not m:
        raise ValueError(f"Invalid time '{raw}'. Use formats like '5:17 AM', '6:30 PM', or '18:30'.")
    h, mn, ap = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (0 <= mn <= 59):
        raise ValueError(f"Invalid minutes in '{raw}'.")
    if ap:
        if not (1 <= h <= 12):
            raise ValueError(f"Invalid 12-hour value in '{raw}'.")
        if ap == "AM":
            h = 0 if h == 12 else h
        else:
            h = 12 if h == 12 else h + 12
    elif not (0 <= h <= 23):
        raise ValueError(f"Invalid 24-hour value in '{raw}'.")
    return h, mn


def ist_to_utc_cron(h: int, mn: int) -> tuple[str, int, int]:
    total = (h * 60 + mn - 330) % 1440
    uh, um = total // 60, total % 60
    return f"{um} {uh} * * *", uh, um


def fmt_ist(h: int, mn: int) -> str:
    ap = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{mn:02d} {ap} IST"


def main() -> None:
    print("=== Attendance Tracker Schedule Manager (IST) ===")
    print("Enter one or more IST times separated by commas.")
    print("Examples:  5:17 AM   |   6:17 PM   |   5:17 AM, 6:17 PM")
    raw = input("\nNew IST time(s): ").strip()
    if not raw:
        print("Cancelled.")
        return

    entries = []
    for part in raw.split(","):
        if not part.strip():
            continue
        h, mn = parse_ist_time(part)
        cron, uh, um = ist_to_utc_cron(h, mn)
        if um == 0:
            ans = input(
                f"Note: {fmt_ist(h, mn)} is {uh:02d}:00 UTC (busy GitHub minute). "
                f"Shift 13 min earlier to off-peak? [Y/n]: "
            ).strip().lower()
            if ans != "n":
                t2 = (h * 60 + mn - 13) % 1440
                h, mn = t2 // 60, t2 % 60
                cron, uh, um = ist_to_utc_cron(h, mn)
        entries.append((fmt_ist(h, mn), f"{uh:02d}:{um:02d} UTC", cron))

    if not entries:
        print("No valid times entered.")
        return

    print("\nNew schedule preview:")
    for ist_s, utc_s, cron in entries:
        print(f"  - {ist_s}  ({utc_s})  ->  cron: \"{cron}\"")

    confirm = input("\nSave and push this schedule to GitHub? [Y/n]: ").strip().lower()
    if confirm == "n":
        print("Cancelled.")
        return

    sched_lines = ["  schedule:"]
    for ist_s, utc_s, cron in entries:
        sched_lines.append(f"    # {utc_s} = {ist_s}")
        sched_lines.append(f'    - cron: "{cron}"')
    sched_block = "\n".join(sched_lines) + "\n"

    txt = WF.read_text(encoding="utf-8")
    new_txt, count = re.subn(
        r"  schedule:\n(?:    .*\n)+?(?=  workflow_dispatch:)",
        sched_block,
        txt,
        count=1,
    )
    if count != 1:
        raise SystemExit("Could not locate schedule block in daily_attendance.yml.")

    WF.write_text(new_txt, encoding="utf-8")
    subprocess.run(["git", "add", str(WF), "src/set_schedule.py"], check=True)
    subprocess.run(["git", "commit", "-m", "chore: update daily attendance schedule"], check=True)
    subprocess.run(["git", "push"], check=True)
    print("\nSchedule updated and pushed to GitHub!")


if __name__ == "__main__":
    main()
