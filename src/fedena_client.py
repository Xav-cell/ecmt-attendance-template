import csv
import io
import re
from datetime import date
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://ecmt.fedena.com"


def decode_rjs_html(text: str) -> str:
    matches = re.findall(r'Element\.update\([^,]+,\s*"((?:\\.|[^"\\])*)"\)', text, re.S)
    if not matches:
        return text
    parts = []
    for m in matches:
        s = (
            m.replace('\\"', '"')
            .replace("\\/", "/")
            .replace("\\n", "\n")
            .replace("\\r", "\r")
            .replace("\\t", "\t")
            .replace("\\\\", "\\")
        )
        parts.append(s)
    return "\n".join(parts)


class FedenaClient:
    def __init__(self, username: str, password: str, timeout: int = 20):
        self.username = username
        self.password = password
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0"})
        self.student_id = None
        self.csrf_token = None

    def login(self) -> None:
        r1 = self.session.get(f"{BASE_URL}/", timeout=self.timeout)
        r1.raise_for_status()
        soup1 = BeautifulSoup(r1.text, "html.parser")
        tok = soup1.find("input", {"name": "authenticity_token"})
        if not tok or not tok.get("value"):
            raise RuntimeError("Could not find login authenticity_token.")
        self.csrf_token = tok["value"]

        r2 = self.session.post(
            f"{BASE_URL}/",
            data={
                "authenticity_token": self.csrf_token,
                "user[username]": self.username,
                "user[password]": self.password,
                "commit": "Login",
            },
            timeout=self.timeout,
            allow_redirects=True,
        )
        r2.raise_for_status()
        if BeautifulSoup(r2.text, "html.parser").find("form", {"id": "login_form"}):
            raise RuntimeError("Fedena login failed. Check username/password.")

        ql = self.session.get(f"{BASE_URL}/user/show_quick_links", timeout=self.timeout)
        ql.raise_for_status()
        m = re.search(r"/timetable/student_view/(\d+)", ql.text)
        if not m:
            raise RuntimeError("Could not discover student_id from quick links.")
        self.student_id = m.group(1)

    def get_attendance_form_meta(self) -> dict:
        url = f"{BASE_URL}/student_attendance/student/{self.student_id}"
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        tok_el = soup.find("input", {"name": "authenticity_token"})
        tok = tok_el["value"] if tok_el and tok_el.get("value") else self.csrf_token

        subjects = []
        sel = soup.find("select", {"name": "advance_search[subject_id]"})
        if sel:
            for opt in sel.find_all("option"):
                subjects.append({"id": opt.get("value", ""), "name": opt.get_text(strip=True)})

        mr = self.session.post(
            f"{BASE_URL}/student_attendance/month",
            data={"mode": "Monthly", "id": self.student_id, "authenticity_token": tok},
            timeout=self.timeout,
        )
        msoup = BeautifulSoup(decode_rjs_html(mr.text), "html.parser")
        month_selects = {}
        for s_el in msoup.find_all("select"):
            month_selects[s_el.get("name")] = [
                (o.get("value", ""), o.get_text(strip=True)) for o in s_el.find_all("option")
            ]

        return {"token": tok, "subjects": subjects, "month_selects": month_selects}

    def fetch_attendance_report(self, token: str, subject_id: str, mode: str = "Overall", extra: dict | None = None) -> dict:
        url = f"{BASE_URL}/student_attendance/student/{self.student_id}"
        payload = {
            "authenticity_token": token,
            "advance_search[subject_id]": subject_id,
            "advance_search[mode]": mode,
            "commit": "► OK",
        }
        if extra:
            payload.update(extra)
        r = self.session.post(url, data=payload, timeout=self.timeout)
        r.raise_for_status()
        html = decode_rjs_html(r.text)
        soup = BeautifulSoup(html, "html.parser")

        summary = {}
        for tr in soup.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) == 2:
                k = cells[0].lower()
                v = cells[1]
                if "total working hours" in k:
                    summary["working_hours"] = int(v) if v.isdigit() else 0
                elif "applicable days" in k:
                    summary["applicable_days"] = int(v) if v.isdigit() else 0
                elif "total present" in k:
                    summary["present"] = int(v) if v.isdigit() else 0
                elif "percentage" in k:
                    m = re.search(r"[\d.]+", v)
                    summary["percentage"] = float(m.group(0)) if m else 0.0

        no_reports = "no reports for the given period" in soup.get_text(" ", strip=True).lower()
        return {"summary": summary, "no_leave_reports": no_reports}

    def fetch_monthly_attendance(self, token: str, subjects: list[dict], month_val: str, year_val: str) -> dict:
        per_subject = []
        total_w = 0
        total_p = 0
        for s in subjects:
            if not s["id"]:
                continue
            rep = self.fetch_attendance_report(
                token,
                s["id"],
                mode="Monthly",
                extra={"advance_search[month]": month_val, "advance_search[year]": year_val},
            )
            sm = rep["summary"]
            w = sm.get("working_hours", 0)
            p = sm.get("present", 0)
            total_w += w
            total_p += p
            per_subject.append({
                "id": s["id"],
                "name": s["name"],
                "working_hours": w,
                "present": p,
                "absent": max(0, w - p),
                "percentage": round((p / w) * 100, 2) if w > 0 else None,
                "no_leave_reports": rep["no_leave_reports"],
            })
        return {
            "month": month_val,
            "year": year_val,
            "calculated_from_subjects": True,
            "total_working_hours": total_w,
            "total_present": total_p,
            "total_absent": max(0, total_w - total_p),
            "percentage": round((total_p / total_w) * 100, 2) if total_w > 0 else None,
            "subjects": per_subject,
        }

    def fetch_timetable_csv(self) -> dict:
        url = f"{BASE_URL}/timetable/student_view/{self.student_id}"
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        a = soup.find("a", href=re.compile(r"/csv_export/generate_csv"))
        if not a:
            raise RuntimeError("Could not find Timetable CSV link.")
        csv_url = urljoin(BASE_URL, a["href"])
        cr = self.session.get(csv_url, timeout=self.timeout)
        cr.raise_for_status()
        rows = list(csv.reader(io.StringIO(cr.text)))
        return {"header": rows[0][0] if rows and rows[0] else "", "line_count": len(rows), "raw_csv": cr.text}

    def fetch_calendar_month(self, year: int, month: int) -> list[dict]:
        cal_r = self.session.get(f"{BASE_URL}/calendar", timeout=self.timeout)
        cal_r.raise_for_status()
        today = date.today()
        html = cal_r.text
        if (year, month) != (today.year, today.month):
            m_tok = re.search(r"encodeURIComponent\('([^']+)'\)", cal_r.text)
            ctok = m_tok.group(1) if m_tok else self.csrf_token
            r2 = self.session.post(
                f"{BASE_URL}/calendar/new_calendar",
                data={
                    "new_month": str(month),
                    "passed_date": today.isoformat(),
                    "authenticity_token": ctok,
                },
                timeout=self.timeout,
            )
            r2.raise_for_status()
            html = decode_rjs_html(r2.text)

        prefix = f"{year:04d}-{month:02d}-"
        endpoints = sorted(set(re.findall(r"/calendar/show_([a-z_]+)_tooltip/(\d{4}-\d{2}-\d{2})", html)))
        events = []
        for kind, dt in endpoints:
            if not dt.startswith(prefix):
                continue
            tr = self.session.get(f"{BASE_URL}/calendar/show_{kind}_tooltip/{dt}", timeout=self.timeout)
            if tr.status_code == 200:
                tsoup = BeautifulSoup(decode_rjs_html(tr.text), "html.parser")
                lines = [ln.strip() for ln in tsoup.get_text("\n").splitlines() if ln.strip()]
                cat = "holiday" if "holiday" in kind else ("exam" if "exam" in kind else ("due" if "due" in kind else "event"))
                title = " - ".join(lines[1:]) if len(lines) > 1 else (lines[0] if lines else kind)
                events.append({"date": dt, "category": cat, "raw_kind": kind, "title": title, "details": lines})
        return events

    def fetch_news(self, limit: int = 10) -> list[dict]:
        r = self.session.get(f"{BASE_URL}/news", timeout=self.timeout)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        items = []
        for box in soup.find_all("div", class_="news_box")[:limit]:
            lines = [ln.strip() for ln in box.get_text("\n").splitlines() if ln.strip()]
            title = lines[0] if lines else ""
            date_str = next((ln for ln in reversed(lines) if re.search(r"\b20\d\d\b", ln)), "")
            summary = lines[1] if len(lines) > 2 else ""
            items.append({"title": title, "date": date_str, "summary": summary})
        return items
