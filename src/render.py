def render_markdown(b: dict) -> str:
    """Render a MarketBrief dictionary as a Markdown report."""
    return "\n".join(
        ["# Talent Market Brief", "", b["summary"], "", "## Insights"]
        + [f"- {i['finding']} ({i['confidence']}, {i['postings']} postings)" for i in b["insights"]]
        + ["", "## Recommendations", f"- Title: {b['suggested_title']}",
           f"- Salary band: {b['salary_band']}", f"- Top skills: {', '.join(b['top_skills'])}",
           "", "## Hiring outlook", f"**{b['hiring_outlook']}**: {b['outlook_reason']}",
           "", "## Run notes"]
        + [f"- {n}" for n in b["run_notes"]]
    )

