from collections import Counter
from datetime import date, timedelta
from statistics import median, quantiles
from src.nodes import structured
from src.schemas import BatchSkills, Narrative, Insight, MarketBrief

ALIASES = {"postgres": "postgresql", "js": "javascript", "reactjs": "react",
           "react.js": "react", "nodejs": "node.js", "node": "node.js",
           "data analytics": "data analysis"}
CURRENCY = {"in": "INR", "us": "USD", "gb": "GBP"}

def analyse_batch(payload):
    text = "\n\n".join(f"{i}. {j['title']}: {j['description']}"
                       for i, j in enumerate(payload["batch"]))
    try:
        r = structured(BatchSkills).invoke(
            "For each numbered posting, list only the skills it actually mentions.\n" + text)
    except Exception:
        return {"batch_skills": [], "failed_batches": [len(payload["batch"])]}
    found = {}
    for item in r.jobs:
        if 0 <= item.number < len(payload["batch"]):
            found[item.number] = {ALIASES.get(s.lower().strip(), s.lower().strip())
                                  for s in item.skills}
    return {"batch_skills": [list(s) for s in found.values()]}

def confidence(n):
    return "High" if n >= 30 else "Medium" if n >= 10 else "Low"

def write_brief(state):
    jobs = state.get("relevant", [])
    n = len(jobs)
    cur = CURRENCY.get(state["country"], "local currency")
    search_text = "; ".join(
        f"{s.get('what', '')} in {s.get('where') or 'whole country'}"
        for s in state.get("searches", [])
    ) or "none"
    notes = [f"Questions: {state.get('questions') if state.get('answers') else 'none'}",
             f"Answers: {state.get('answers', 'none')}",
             f"Postings analysed: {n} of {len(state.get('jobs', []))} fetched",
             f"Searched: {search_text}",
             "Salaries are annual; predicted salaries are excluded",
             "Skills come from short Adzuna descriptions, so they are undercounted",
             "Up to 250 postings are fetched per search, so counts are a sample, not the whole market"]
    failed = sum(state.get("failed_batches", []))
    if failed:
        notes.append(f"Skill extraction failed for {failed} postings; skill counts are incomplete")
    notes += state.get("errors", [])
    if n < 30:
        notes.append("Too few postings even after retries; treat as directional")

    recent_from = str(date.today() - timedelta(days=30))
    recent = sum(j["created"][:10] >= recent_from for j in jobs)
    employers = Counter(j["company"] for j in jobs if j["company"]).most_common(5)
    skills = Counter(s for job in state.get("batch_skills", []) for s in job).most_common(10)

    pay = []
    for j in jobs:
        values = [v for v in (j["salary_min"], j["salary_max"]) if v]
        if values and not j["predicted"]:
            pay.append(sum(values) / len(values))
    if pay:
        mid = median(pay)
        pay = [p for p in pay if mid / 5 <= p <= mid * 5]   # drop odd units
    if len(pay) >= 5:
        q1, q2, q3 = quantiles(pay, n=4)
        band = f"{cur} {q1:,.0f} to {q3:,.0f} (median {q2:,.0f})"
    else:
        band = "Not enough disclosed salaries"

    insights = [
        Insight(finding=f"{n} relevant postings, {recent} from the last 30 days",
                confidence=confidence(n), postings=n),
        Insight(finding=f"Top employers: {', '.join(f'{e} ({c})' for e, c in employers) or 'none'}",
                confidence=confidence(n), postings=n),
        Insight(finding=f"Salary: {band}; {len(pay)} of {n} disclose usable pay",
                confidence=confidence(len(pay)), postings=len(pay)),
    ]
    insights += [Insight(finding=f"{s} appears in {c} of {n} postings",
                         confidence=confidence(c), postings=c) for s, c in skills[:5]]

    mode = state.get("work_mode", "").lower()
    if mode:
        words = ["on-site", "onsite", "work from office"] if mode == "on-site" else [mode]
        m = sum(any(w in (j["title"] + " " + j["description"]).lower() for w in words) for j in jobs)
        insights.append(Insight(finding=f"{m} of {n} postings mention {mode} work",
                                confidence=confidence(m) if m >= 0.2 * n else "Low", postings=m))
    for s in state.get("must_have", []):
        key = ALIASES.get(s.lower(), s.lower())
        c = sum(key in job for job in state.get("batch_skills", []))
        insights.append(Insight(finding=f"Requested skill {s} appears in {c} of {n} postings",
                                confidence=confidence(c), postings=c))
    wanted = state.get("currency", "").upper()
    if wanted and wanted != cur:
        notes.append(f"{wanted} was requested, but figures are in {cur}; no conversion is done")
    notes.append(f"Seniority: {state.get('seniority') or 'not given'}, "
                 f"work mode: {mode or 'not given'}")

    if state.get("attempts", 0) > 1 and state.get("locations"):
        city_aliases = {
            "mysuru": ("mysuru", "mysore"),
            "mysore": ("mysuru", "mysore"),
            "bengaluru": ("bengaluru", "bangalore"),
            "bangalore": ("bengaluru", "bangalore"),
        }
        locs = [loc.strip() for loc in state["locations"] if loc.strip()]
        terms = [t for loc in locs for t in city_aliases.get(loc.lower(), (loc.lower(),))]
        x = sum(any(t in j["location"].lower() for t in terms) for j in jobs)
        city_label = ", ".join(locs)
        insights.append(
            Insight(
                finding=f"{x} of {n} postings are in {city_label}; salary and skill figures cover the wider search",
                confidence=confidence(x),
                postings=x,
            )
        )

    if n:
        place = state["locations"]
        if state.get("attempts", 0) > 1:
            place = f"a widened search beyond {state['locations']} (not only those places)"
        try:
            story = structured(Narrative).invoke(
                "The reader is an employer hiring for this role. Judge the hiring outlook "
                "by how hard it will be to hire, not by opportunities for job seekers. "
                "There is no data on candidate supply, so make no claims about applicants. "
                f"Write a market summary (2-3 sentences) for {state['role']} in {place}."
                f" The requested seniority is {state.get('seniority') or 'not given'}; if given, include it in suggested_title. "
                "Use only these findings, invent no numbers:\n"
                + "\n".join(i.finding for i in insights))
        except Exception:
            story = Narrative(
                summary=f"{n} relevant postings found. The written summary is unavailable because of a model error.",
                suggested_title=state["role"],
                hiring_outlook="Competitive",
                outlook_reason="Not assessed, as the model was unavailable",
            )
            notes.append("Written summary unavailable because of a model error")
    else:
        story = Narrative(summary="No relevant postings were found.",
                          suggested_title=state["role"], hiring_outlook="Hard to fill",
                          outlook_reason="No evidence available; directional only")
    if state.get("attempts", 1) > 1:
        story.summary = ("The search was broadened because the original one "
                         "found too few postings. " + story.summary)
        notes.append("Broadened results may include other locations or related titles")
    if n < 30:
        story.outlook_reason += " (Directional only, based on few postings.)"
    if not state.get("role"):
        story.summary = "No job role was given, so no search was run."
    brief = MarketBrief(**story.model_dump(), insights=insights, salary_band=band,
                        top_skills=[s for s, _ in skills[:5]], run_notes=notes)
    return {"brief": brief.model_dump()}

