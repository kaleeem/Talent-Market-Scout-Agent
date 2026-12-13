import json
import os
import re
import traceback
import uuid

from dotenv import load_dotenv
import altair as alt
import pandas as pd
import streamlit as st

load_dotenv()

st.set_page_config(page_title="Talent Market Scout", layout="centered")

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
        "questions": [],
        "brief": None,
        "run_meta": {},
        "error_message": "",
        "can_retry": False,
        "running": False,
        "pending_action": None,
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


def set_example(text: str):
    st.session_state["request_input"] = text


def clear_for_new_search():
    reset_search()
    st.session_state["request_input"] = ""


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
                    status.update(label="Waiting for your answer", state="complete")
                    return

                for step_name, update in event.items():
                    if step_name == "fetch" and isinstance(update, dict):
                        attempts = update.get("attempts", 1)
                        if attempts > 1 and not broadened_shown:
                            st.write("Broadening search to find more postings")
                            broadened_shown = True
                        elif step_name not in seen_steps:
                            st.write(STEP_LABELS[step_name])
                            seen_steps.add(step_name)
                    elif step_name in STEP_LABELS and step_name not in seen_steps:
                        st.write(STEP_LABELS[step_name])
                        seen_steps.add(step_name)

            snapshot = graph.get_state(config)
            values = snapshot.values or {}
            if snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
                for t in snapshot.tasks:
                    if t.interrupts:
                        st.session_state["questions"] = t.interrupts[0].value.get("questions", [])
                status.update(label="Waiting for your answer", state="complete")
                return

            st.session_state["brief"] = values.get("brief")
            st.session_state["run_meta"] = {
                "role": values.get("role", ""),
                "fetched": len(values.get("jobs", [])),
                "relevant": len(values.get("relevant", [])),
                "errors": values.get("errors", []),
            }
            status.update(label="Brief ready", state="complete")
        except Exception as exc:
            traceback.print_exc()
            msg, can_retry = classify_error(exc)
            st.session_state["error_message"] = msg
            st.session_state["can_retry"] = can_retry
            status.update(label="Stopped due to an error", state="error")


def median_salary_label(salary_band: str) -> str:
    match = re.search(r"^([A-Z]{3}|[^\d]+?)\s+.*?\(median ([^)]+)\)", salary_band)
    if match:
        return f"{match.group(1).strip()} {match.group(2)}"
    return "Not disclosed"


def outlook_label(outlook: str, reason: str) -> str:
    if "not assessed" in reason.lower():
        return f":gray[{outlook}]"
    colors = {
        "Favourable": "green",
        "Competitive": "orange",
        "Hard to fill": "red",
    }
    color = colors.get(outlook, "gray")
    return f":{color}[{outlook}]"


def style_confidence(val: str) -> str:
    if val == "High":
        return "color: #15803d; font-weight: 600;"
    if val == "Medium":
        return "color: #b45309; font-weight: 600;"
    if val == "Low":
        return "color: #6b7280; font-weight: 600;"
    return ""


def render_brief(brief: dict, meta: dict):
    from src.render import render_markdown

    role = meta.get("role", "")
    fetched = meta.get("fetched", 0)
    relevant = meta.get("relevant", 0)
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
        st.warning(
            "Some job search requests failed, so these results are incomplete."
        )

    if relevant == 0:
        st.info(
            "No matching postings were found for this request. Try a broader job title or wider location."
        )

    if any(note.startswith("Broadened results") for note in brief.get("run_notes", [])):
        st.warning("Too few results for your location, so the search was widened.")

    card1, card2, card3 = st.columns(3)
    with card1.container(border=True):
        st.caption("Postings analysed")
        st.markdown(f"### {relevant}")
    with card2.container(border=True):
        st.caption("Median salary")
        st.markdown(f"### {median_salary_label(brief['salary_band'])}")
    with card3.container(border=True):
        st.caption("Hiring outlook")
        st.markdown(f"### {outlook_label(brief['hiring_outlook'], brief['outlook_reason'])}")

    st.write(f"**Salary band:** {brief['salary_band']}")
    st.write(f"**Suggested title:** {brief['suggested_title']}")
    st.write(f"**Outlook note:** {brief['outlook_reason']}")

    st.subheader("Summary")
    with st.container(border=True):
        st.write(brief["summary"])

    st.subheader("Top skills")
    if brief.get("top_skills"):
        st.markdown(" ".join(f":gray-badge[{s}]" for s in brief["top_skills"]))
        skill_counts = []
        for skill in brief["top_skills"]:
            count = next(
                (
                    item["postings"]
                    for item in brief.get("insights", [])
                    if item["finding"].startswith(f"{skill} appears in ")
                ),
                None,
            )
            if count is not None:
                skill_counts.append({"Skill": skill, "Postings": count})
        if skill_counts:
            skill_df = pd.DataFrame(skill_counts).sort_values("Postings", ascending=False)
            chart = (
                alt.Chart(skill_df)
                .mark_bar()
                .encode(
                    x=alt.X("Postings:Q", title="Postings"),
                    y=alt.Y("Skill:N", sort="-x", title=None),
                    tooltip=["Skill", "Postings"],
                )
                .properties(height=max(140, 32 * len(skill_df)))
            )
            st.altair_chart(chart, width="stretch")
    else:
        st.write("None extracted")

    st.subheader("Insights")
    rows = [
        {
            "Finding": item["finding"],
            "Confidence": item["confidence"],
            "Postings": item["postings"],
        }
        for item in brief["insights"]
    ]
    insights_df = pd.DataFrame(rows)
    st.dataframe(
        insights_df.style.map(style_confidence, subset=["Confidence"]),
        width="stretch",
        hide_index=True,
    )

    with st.expander("Run notes", expanded=False):
        for note in brief["run_notes"]:
            st.write(f"- {note}")

    slug = re.sub(r"[^a-z0-9]+", "-", st.session_state["request_input"].lower()).strip("-")[:40] or "brief"
    md_text = render_markdown(brief)
    json_text = json.dumps(brief, indent=2)

    dl1, dl2, dl3 = st.columns(3)
    dl1.download_button(
        "Download Markdown",
        data=md_text,
        file_name=f"{slug}.md",
        mime="text/markdown",
        disabled=st.session_state["running"],
    )
    dl2.download_button(
        "Download JSON",
        data=json_text,
        file_name=f"{slug}.json",
        mime="application/json",
        disabled=st.session_state["running"],
    )
    dl3.button(
        "New search",
        on_click=clear_for_new_search,
        disabled=st.session_state["running"],
    )


def main():
    init_state()

    st.title("Talent Market Scout")
    st.write("Create a hiring market brief from live job postings.")

    missing = missing_env_keys()
    if missing:
        st.error(
            "Missing required API keys in your environment (.env): "
            + ", ".join(missing)
            + ". Add them to .env and restart the app."
        )
        return

    st.text_input(
        "Hiring request",
        key="request_input",
        placeholder="e.g. Data Analyst, Bangalore",
        disabled=st.session_state["running"],
    )

    ex_cols = st.columns(3)
    for idx, example in enumerate(EXAMPLES):
        ex_cols[idx].button(
            example,
            key=f"example_{idx}",
            on_click=set_example,
            args=(example,),
            width="stretch",
            disabled=st.session_state["running"],
        )

    if st.button(
        "Create brief",
        type="primary",
        disabled=st.session_state["running"],
    ):
        req = st.session_state["request_input"].strip()
        if not req:
            st.warning("Please enter a job role and a location.")
        else:
            reset_search()
            st.session_state["pending_action"] = ("start", req)
            st.session_state["running"] = True
            st.rerun()

    if st.session_state["running"] and st.session_state["pending_action"]:
        action, payload = st.session_state["pending_action"]
        st.session_state["pending_action"] = None
        run_agent(action, payload)
        st.session_state["running"] = False
        st.rerun()

    if st.session_state["error_message"]:
        st.error(st.session_state["error_message"])
        if st.session_state["can_retry"]:
            if st.button("Try again", disabled=st.session_state["running"]):
                st.session_state["pending_action"] = ("retry", None)
                st.session_state["running"] = True
                st.rerun()

    if st.session_state["questions"]:
        st.subheader("A quick clarification")
        for q in st.session_state["questions"]:
            st.write(f"- {q}")
        answer = st.text_input(
            "Your answer",
            key="clarify_answer",
            disabled=st.session_state["running"],
        )
        if st.button("Continue", type="primary", disabled=st.session_state["running"]):
            cleaned = answer.strip() or "no preference"
            st.session_state["pending_action"] = ("resume", cleaned)
            st.session_state["running"] = True
            st.rerun()

    if st.session_state["brief"]:
        render_brief(st.session_state["brief"], st.session_state["run_meta"])


if __name__ == "__main__":
    main()

