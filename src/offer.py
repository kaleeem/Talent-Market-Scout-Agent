import re
from statistics import median, quantiles


def _parse_pay_midpoint(pay_text: str) -> float | None:
    if not pay_text or "predicted" in pay_text.lower():
        return None
    nums = [float(n.replace(",", "")) for n in re.findall(r"[\d,]+(?:\.\d+)?", pay_text)]
    if not nums:
        return None
    return sum(nums) / len(nums)


def evaluate_offer(offer: float, job_evidence: list[dict]) -> dict | None:
    """Compare an annual salary offer against disclosed, non-predicted job evidence."""
    items: list[tuple[float, dict]] = []
    for job in job_evidence:
        mid = _parse_pay_midpoint(job.get("pay", ""))
        if mid is not None:
            items.append((mid, job))

    if items:
        raw_med = median(p for p, _ in items)
        items = [(p, j) for p, j in items if raw_med / 5 <= p <= raw_med * 5]

    if len(items) < 5:
        return None

    prices = [p for p, _ in items]
    q1, med, q3 = quantiles(prices, n=4)
    below_pct = round(sum(1 for p in prices if p < offer) * 100 / len(prices), 1)
    diff_from_median = offer - med

    if offer < q1:
        position = "Below the middle 50% of advertised salaries."
    elif offer > q3:
        position = "Above the middle 50% of advertised salaries."
    else:
        position = "Within the middle 50% of advertised salaries."

    closest = [
        {
            "title": j.get("title", ""),
            "company": j.get("company", ""),
            "location": j.get("location", ""),
            "pay": j.get("pay", ""),
            "url": j.get("url", ""),
        }
        for _, j in sorted(items, key=lambda pair: abs(pair[0] - offer))[:5]
    ]

    return {
        "count": len(items),
        "below_pct": below_pct,
        "median": med,
        "diff_from_median": diff_from_median,
        "position": position,
        "closest": closest,
    }

