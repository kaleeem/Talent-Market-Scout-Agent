import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from statistics import median, quantiles

from src.offer import _parse_pay_midpoint


def _approx_equal(a: float | None, b: float | None, tol: float = 1e-6) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(a - b) <= tol


def verify_brief(brief: dict) -> bool:
    jobs = brief.get("job_evidence", [])
    if not jobs and brief.get("relevant_count", 0) > 0:
        print("FAIL  job_evidence: missing analysed jobs list in brief JSON")
        return False

    n = len(jobs)
    employer_count = len({j.get("company", "") for j in jobs if j.get("company")})
    top_employers = [
        {"name": name, "count": count}
        for name, count in Counter(j.get("company", "") for j in jobs if j.get("company")).most_common(5)
    ]

    recent_from = str(date.today() - timedelta(days=30))
    recent_30d = sum((j.get("date") or "")[:10] >= recent_from for j in jobs)

    pay = []
    for j in jobs:
        mid = _parse_pay_midpoint(j.get("pay", ""))
        if mid is not None:
            pay.append(mid)
    if pay:
        raw_mid = median(pay)
        pay = [p for p in pay if raw_mid / 5 <= p <= raw_mid * 5]

    pay_count = len(pay)
    pay_pct = round(pay_count * 100 / n, 1) if n else 0.0

    s_min = s_q1 = s_med = s_q3 = s_max = None
    if pay_count >= 5:
        s_q1, s_med, s_q3 = quantiles(pay, n=4)
        s_min, s_max = min(pay), max(pay)

    brief_recent = None
    for item in brief.get("insights", []):
        m = re.search(r"(\d+) from the last 30 days", item.get("finding", ""))
        if m:
            brief_recent = int(m.group(1))
            break

    checks = [
        ("relevant_count", n == brief.get("relevant_count"), f"calc={n} brief={brief.get('relevant_count')}"),
        ("employer_count", employer_count == brief.get("employer_count"), f"calc={employer_count} brief={brief.get('employer_count')}"),
        ("pay_disclosed_pct", _approx_equal(pay_pct, brief.get("pay_disclosed_pct"), 0.1), f"calc={pay_pct} brief={brief.get('pay_disclosed_pct')}"),
        ("salary_min", _approx_equal(s_min, brief.get("salary_min")), f"calc={s_min} brief={brief.get('salary_min')}"),
        ("salary_q1", _approx_equal(s_q1, brief.get("salary_q1")), f"calc={s_q1} brief={brief.get('salary_q1')}"),
        ("salary_median", _approx_equal(s_med, brief.get("salary_median")), f"calc={s_med} brief={brief.get('salary_median')}"),
        ("salary_q3", _approx_equal(s_q3, brief.get("salary_q3")), f"calc={s_q3} brief={brief.get('salary_q3')}"),
        ("salary_max", _approx_equal(s_max, brief.get("salary_max")), f"calc={s_max} brief={brief.get('salary_max')}"),
        ("top_employers", top_employers == brief.get("top_employers"), f"calc={top_employers} brief={brief.get('top_employers')}"),
        ("last_30_days", brief_recent is None or recent_30d == brief_recent, f"calc={recent_30d} brief={brief_recent}"),
    ]

    all_ok = True
    for name, ok, detail in checks:
        status = "PASS" if ok else "FAIL"
        print(f"{status:4s}  {name}: {detail}")
        if not ok:
            all_ok = False

    if jobs and all("skills" in j for j in jobs):
        skill_counts = Counter(s for j in jobs for s in j.get("skills", [])).most_common(8)
        calc_skills = [{"name": s, "count": c, "pct": round(c * 100 / n, 1) if n else 0.0} for s, c in skill_counts]
        skills_ok = calc_skills == brief.get("top_skills_data")
        print(f"{'PASS' if skills_ok else 'FAIL':4s}  top_skills_data: calc={calc_skills} brief={brief.get('top_skills_data')}")
        if not skills_ok:
            all_ok = False
    else:
        print("INFO  skills: cannot be verified (per-job skills are not saved in brief JSON)")

    allowed_nums = {
        float(n),
        float(brief.get("fetched_count", 0)),
        float(employer_count),
        float(recent_30d),
        float(pay_count),
        float(pay_pct),
        30.0,  # from "last 30 days"
    }
    for val in (s_min, s_q1, s_med, s_q3, s_max):
        if val is not None:
            allowed_nums.add(round(float(val), 0))
            allowed_nums.add(float(val))
    for emp in top_employers:
        allowed_nums.add(float(emp["count"]))
    for sk in brief.get("top_skills_data", []):
        allowed_nums.add(float(sk.get("count", 0)))
        allowed_nums.add(float(sk.get("pct", 0)))

    summary = brief.get("summary", "")
    summary_nums = [float(x.replace(",", "")) for x in re.findall(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b", summary)]
    unmatched = [
        num for num in summary_nums
        if not any(abs(num - allowed) <= 0.5 for allowed in allowed_nums)
    ]
    if unmatched:
        print(f"FAIL  summary_numbers: unverified numbers in summary: {unmatched}")
        all_ok = False
    else:
        print("PASS  summary_numbers: all numbers in summary match calculated figures")

    return all_ok


def main():
    if len(sys.argv) != 2:
        print("Usage: python verify.py <path/to/brief.json>")
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as f:
        brief = json.load(f)
    ok = verify_brief(brief)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

