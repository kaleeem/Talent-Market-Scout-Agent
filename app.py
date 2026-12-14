import csv
import io
import json
import os
import re
import traceback
import uuid

import altair as alt
from dotenv import load_dotenv
import pandas as pd
import streamlit as st

from src.offer import _parse_pay_midpoint, evaluate_offer
from src.render import render_markdown

load_dotenv()

st.set_page_config(page_title="Talent Market Scout", layout="wide")

REQUIRED_KEYS = ["ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GOOGLE_API_KEY"]
EXAMPLES = [
    "Data Analyst, Bangalore",
    "Engineer, Texas",
    "Senior Full Stack Developer, London, hybrid, Python",
]
STEP_LABELS = {
    "intake": "Reading your request",
    "ask_user": "Preparing clarifying questions",
    "fetch": "Searching jobs",
    "filter_jobs": "Filtering titles",
    "analyse_batch": "Analysing skills",
    "write_brief": "Writing the brief",
}
SKILL_DISPLAY = {
    "sql": "SQL",
    "ai": "AI",
    "ml": "ML",
    "aws": "AWS",
    "gcp": "GCP",
    "api": "API",
    "apis": "APIs",
    "ci/cd": "CI/CD",
    "c++": "C++",
    "c#": "C#",
    "c/c++": "C/C++",
    "power bi": "Power BI",
    "node.js": "Node.js",
    "postgresql": "PostgreSQL",
    "typescript": "TypeScript",
    "javascript": "JavaScript",
    "github actions": "GitHub Actions",
}


def format_skill(skill: str) -> str:
    key = skill.strip().lower()
    if key in SKILL_DISPLAY:
        return SKILL_DISPLAY[key]
    return " ".join(w.capitalize() for w in skill.strip().split())


def missing_env_keys() -> list[str]:
    return [k for k in REQUIRED_KEYS if not os.getenv(k)]


@st.cache_resource
def get_graph():
    from src.graph import graph

    return graph


def classify_error(exc: Exception) -> tuple[str, bool]:
    """Return (user_message, can_retry) without exposing tracebacks or keys."""
    msg = str(exc)
    lower = msg.lower()
    if "429" in msg or "resource_exhausted" in lower or "rate" in lower:
        if "perday" in lower or "requestsperday" in lower or "daily" in lower:
            return (
                "The daily Gemini usage limit has been reached, so retrying today will not help. Please try again tomorrow.",
                False,
            )
        return (
            "The model rate limit was reached. Wait about a minute, then select Try again.",
            True,
        )
    if "503" in msg or "unavailable" in lower or "overloaded" in lower:
        return (
            "The model is currently busy. Wait a few seconds, then select Try again.",
            True,
        )
    if "timeout" in lower or "timed out" in lower or "connection" in lower:
        return (
            "A network timeout occurred while contacting the service. Select Try again to continue.",
            True,
        )
    return (
        "Something went wrong while building the brief. Check the terminal for details, or select Try again.",
        True,
    )


def init_state():
    defaults = {
        "search_id": uuid.uuid4().hex,
        "request_input": "",
        "searched": "",
        "questions": [],
        "brief": None,
        "run_meta": {},
        "error_message": "",
        "can_retry": False,
        "running": False,
        "pending_action": None,
        "submitted_offer": None,
        "current_step": "Ready",
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def reset_search():
    st.session_state["search_id"] = uuid.uuid4().hex
    st.session_state["questions"] = []
    st.session_state["brief"] = None
    st.session_state["run_meta"] = {}
    st.session_state["error_message"] = ""
    st.session_state["can_retry"] = False
    st.session_state["running"] = False
    st.session_state["pending_action"] = None
    st.session_state["submitted_offer"] = None
    st.session_state["offer_amount"] = None
    st.session_state["current_step"] = "Ready"


def set_example(text: str):
    st.session_state["request_input"] = text


def clear_for_new_search():
    reset_search()
    st.session_state["request_input"] = ""
    st.session_state["searched"] = ""


def run_agent(action: str, payload):
    from langgraph.types import Command

    graph = get_graph()
    config = {
        "configurable": {"thread_id": st.session_state["search_id"]},
        "max_concurrency": 2,
    }
    if action == "start":
        stream_input = {"request": payload}
    elif action == "resume":
        stream_input = Command(resume=payload)
    else:
        stream_input = None

    st.session_state["error_message"] = ""
    st.session_state["can_retry"] = False
    st.session_state["questions"] = []
    st.session_state["current_step"] = "Reading your request"

    seen_steps: set[str] = set()
    broadened_shown = False

    with st.status("Working on your market brief...", expanded=True) as status:
        st.caption("Large searches can take several minutes because of free-tier limits.")
        try:
            for event in graph.stream(stream_input, config, stream_mode="updates"):
                if "__interrupt__" in event:
                    interrupts = event["__interrupt__"]
                    if interrupts:
                        st.session_state["questions"] = interrupts[0].value.get("questions", [])
                    st.session_state["current_step"] = "Waiting for your answer"
                    status.update(label="Waiting for your answer", state="complete")
                    return

                for step_name, update in event.items():
                    if step_name == "fetch" and isinstance(update, dict):
                        attempts = update.get("attempts", 1)
                        if attempts > 1 and not broadened_shown:
                            st.write("Broadening search to find more postings")
                            st.session_state["current_step"] = "Broadening search"
                            broadened_shown = True
                        elif step_name not in seen_steps:
                            st.write(STEP_LABELS[step_name])
                            st.session_state["current_step"] = STEP_LABELS[step_name]
                            seen_steps.add(step_name)
                    elif step_name in STEP_LABELS and step_name not in seen_steps:
                        st.write(STEP_LABELS[step_name])
                        st.session_state["current_step"] = STEP_LABELS[step_name]
                        seen_steps.add(step_name)

            snapshot = graph.get_state(config)
            values = snapshot.values or {}
            if snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
                for t in snapshot.tasks:
                    if t.interrupts:
                        st.session_state["questions"] = t.interrupts[0].value.get("questions", [])
                st.session_state["current_step"] = "Waiting for your answer"
                status.update(label="Waiting for your answer", state="complete")
                return

            st.session_state["brief"] = values.get("brief")
            st.session_state["run_meta"] = {
                "role": values.get("role", ""),
                "locations": values.get("locations", []),
                "fetched": len(values.get("jobs", [])),
                "relevant": len(values.get("relevant", [])),
                "errors": values.get("errors", []),
            }
            st.session_state["current_step"] = "Brief ready"
            status.update(label="Brief ready", state="complete")
        except Exception as exc:
            traceback.print_exc()
            msg, can_retry = classify_error(exc)
            st.session_state["error_message"] = msg
            st.session_state["can_retry"] = can_retry
            st.session_state["current_step"] = "Stopped due to an error"
            status.update(label="Stopped due to an error", state="error")


def _evidence_csv(rows):
    out = io.StringIO()
    if rows:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return out.getvalue()


def money(v, cur):
    if v is None:
        return "No data"
    if cur == "INR":
        return f"₹{v / 100000:.1f}L"
    symbol = {"USD": "$", "GBP": "£"}.get(cur, cur + " ")
    return f"{symbol}{v / 1000:.0f}K"


def bars(rows, label, value, title):
    if not rows:
        st.caption("Not enough data")
        return
    chart = alt.Chart(pd.DataFrame(rows)).mark_bar(cornerRadiusEnd=3).encode(
        x=alt.X(f"{value}:Q", title=title),
        y=alt.Y(f"{label}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
        tooltip=[label, value])
    st.altair_chart(chart, width="stretch")


LINKS = {"url": st.column_config.LinkColumn("link", display_text="Open")}


def salary_tab(b, cur):
    jobs = b.get("job_evidence", [])
    pays = [p for j in jobs if (p := _parse_pay_midpoint(j.get("pay", ""))) is not None]
    if len(pays) < 5:
        st.info("Fewer than 5 disclosed salaries, so there is no chart or offer check.")
        return
    with st.form("offer_form", border=False):
        offer = st.number_input(f"Your annual offer ({cur})", min_value=0, value=None,
                                step=10000, key="offer_amount")
        st.form_submit_button("Check offer")
    hist = alt.Chart(pd.DataFrame({"pay": pays})).mark_bar(opacity=0.8).encode(
        x=alt.X("pay:Q", bin=alt.Bin(maxbins=20), title=f"Advertised annual pay ({cur})"),
        y=alt.Y("count()", title="Postings"))
    lines = [{"pay": b.get("salary_median"), "line": "Median"}]
    if offer:
        lines.append({"pay": offer, "line": "Your offer"})
    rules = alt.Chart(pd.DataFrame(lines)).mark_rule(strokeWidth=3).encode(
        x="pay:Q", color=alt.Color("line:N", title=None,
            scale=alt.Scale(domain=["Median", "Your offer"], range=["#0F172A", "#DC2626"])))
    st.altair_chart(hist + rules, width="stretch")
    r = evaluate_offer(offer, jobs) if offer else None
    if r:
        diff = r["diff_from_median"]
        where = "at the median" if diff == 0 else (
            f"{money(abs(diff), cur)} {'above' if diff > 0 else 'below'} the median")
        st.markdown(f"**Your offer:** {cur} {offer:,.0f}")
        st.markdown(f"Higher than {r['below_pct']:g}% of {r['count']} salaries, {where}. {r['position']}")
        st.dataframe(pd.DataFrame(r["closest"]), hide_index=True, width="stretch",
                     column_config=LINKS)
    else:
        st.markdown("Enter an annual salary to compare it")
    st.caption("This compares advertised pay, not the likelihood of hiring.")


def render_brief(b, meta):
    role = meta.get("role", "")
    fetched = b.get("fetched_count", meta.get("fetched", 0))
    relevant = b.get("relevant_count", meta.get("relevant", 0))
    api_errors = meta.get("errors", [])

    if not role:
        st.warning("No job role was found in your request. Please enter both a role and a location.")
        return

    if api_errors:
        if fetched == 0:
            st.error(
                "The job search service could not be reached, so no postings were fetched. "
                "Please try again in a moment."
            )
            return
        st.warning("Some job search requests failed, so these results are incomplete.")

    if relevant == 0:
        st.info("No matching postings were found for this request. Try a broader job title or wider location.")

    if any(note.startswith("Broadened results") for note in b.get("run_notes", [])):
        st.warning("Too few results for your location, so the search was widened.")

    band = b.get("salary_band", "")
    m = re.match(r"^([A-Z]{3})\b", band)
    cur = m.group(1) if m else "INR"
    jobs = b.get("job_evidence", [])

    st.subheader(st.session_state.get("searched") or b["suggested_title"])
    md, js, new, _ = st.columns([1, 1, 1, 3])
    md.download_button("Export MD", render_markdown(b), "brief.md", width="stretch")
    js.download_button("Export JSON", json.dumps(b, indent=2), "brief.json", width="stretch")
    new.button("New search", on_click=clear_for_new_search, width="stretch")

    box = {"Favourable": st.success, "Competitive": st.warning}.get(b["hiring_outlook"], st.error)
    box(f"**{b['hiring_outlook']}.** {b['outlook_reason']}")

    cards = [("Relevant postings", b.get("relevant_count", 0)),
             ("Employers", b.get("employer_count", 0)),
             ("Median pay", money(b.get("salary_median"), cur)),
             ("Pay disclosed", f"{b.get('pay_disclosed_pct', 0):.0f}%")]
    for col, (label, value) in zip(st.columns(4), cards):
        col.metric(label, value, border=True)

    over, pay, evid, notes = st.tabs(["Overview", "Salary", "Jobs", "Run notes"])
    with over:
        left, right = st.columns(2)
        with left.container(border=True):
            st.markdown("**Summary**")
            st.write(b["summary"])
            st.caption(f"Suggested title: {b['suggested_title']}. Salary band: {band}")
        with left.container(border=True):
            st.markdown("**Top skills (% of postings)**")
            total = b.get("relevant_count") or 1
            bars([{"Skill": format_skill(d["name"]),
                   "Percent": round(100 * d["count"] / total, 1)}
                  for d in b.get("top_skills_data", [])],
                 "Skill", "Percent", "% of postings")
        with right.container(border=True):
            st.markdown("**Insights**")
            dot = {"High": "🟢", "Medium": "🟡", "Low": "🔴"}
            st.table(pd.DataFrame([
                {"Finding": i["finding"],
                 "Confidence": f"{dot[i['confidence']]} {i['confidence']}",
                 "Postings": i["postings"]} for i in b["insights"]
            ]).set_index("Finding"))
        with right.container(border=True):
            st.markdown("**Top employers**")
            bars([{"Employer": d["name"], "Postings": d["count"]}
                  for d in b.get("top_employers", [])],
                 "Employer", "Postings", "Postings")
    with pay:
        salary_tab(b, cur)
    with evid:
        if jobs:
            st.dataframe(pd.DataFrame(jobs), hide_index=True, width="stretch",
                         column_config=LINKS)
            st.download_button("Download CSV", _evidence_csv(jobs), "jobs.csv")
        else:
            st.caption("No job evidence in this brief.")
    with notes:
        for n in b["run_notes"]:
            st.markdown(f"- {n}")


def main():
    init_state()
    missing = missing_env_keys()
    if missing:
        st.error("Missing keys: " + ", ".join(missing) + ". Add them to .env and restart.")
        return

    busy = st.session_state["running"]
    with st.sidebar:
        st.header("Talent Market Scout")
        st.text_input("Hiring request", key="request_input",
                      placeholder="Data Analyst, Bangalore", disabled=busy)
        go = st.button("Generate brief", type="primary", width="stretch", disabled=busy)
        st.caption("Examples")
        for i, ex in enumerate(EXAMPLES):
            st.button(ex, key=f"example_{i}", on_click=set_example, args=(ex,),
                      width="stretch", disabled=busy)
    if go:
        req = st.session_state["request_input"].strip()
        if not req:
            st.warning("Enter a job role and a location.")
        else:
            reset_search()
            st.session_state["searched"] = req
            st.session_state["pending_action"] = ("start", req)
            st.session_state["running"] = True
            st.rerun()

    if busy:
        st.subheader(f"Working on: {st.session_state.get('searched', '')}")

    if not (busy or st.session_state["brief"] or st.session_state["questions"]
            or st.session_state["error_message"]):
        st.title("Know the market before you post the job")
        st.write("Enter a role and a city in the sidebar.")
        blocks = [("Demand", "Postings and employers"), ("Pay", "Advertised salary range"),
                  ("Skills", "What employers ask for"), ("Outlook", "How hard to hire")]
        for col, (heading, text) in zip(st.columns(4), blocks):
            with col.container(border=True):
                st.markdown(f"**{heading}**")
                st.caption(text)

    if st.session_state["running"] and st.session_state["pending_action"]:
        action, payload = st.session_state["pending_action"]
        st.session_state["pending_action"] = None
        run_agent(action, payload)
        st.session_state["running"] = False
        st.rerun()

    if st.session_state["error_message"]:
        st.error(st.session_state["error_message"])
        if st.session_state["can_retry"] and st.button("Try again"):
            st.session_state["pending_action"] = ("retry", None)
            st.session_state["running"] = True
            st.rerun()

    if st.session_state["questions"]:
        st.subheader("A quick clarification")
        for q in st.session_state["questions"]:
            st.write(f"- {q}")
        answer = st.text_input("Your answer", key="clarify_answer", disabled=busy)
        if st.button("Continue", type="primary", disabled=busy):
            st.session_state["pending_action"] = ("resume", answer.strip() or "no preference")
            st.session_state["running"] = True
            st.rerun()

    if st.session_state["brief"]:
        render_brief(st.session_state["brief"], st.session_state["run_meta"])


if __name__ == "__main__":
    main()
