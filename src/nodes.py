import requests
from langgraph.types import interrupt
from src.llm import llm
from src.schemas import Intake
from src.tools import search_jobs

def intake(state):
    prompt = (
        "Read this hiring request. Mark it unclear if the role or location is ambiguous.\n"
        f"Request: {state['request']}\n"
        f"Questions asked: {state.get('questions', [])}\n"
        f"User's answers: {state.get('answers', 'none')}"
    )
    result = llm.with_structured_output(Intake).invoke(prompt)
    data = result.model_dump(exclude={"questions"})
    if not state.get("answers"):
        data["questions"] = result.questions[:3]
    return data

def ask_user(state):
    answers = interrupt({"questions": state["questions"]})
    return {"answers": answers}

def fetch(state):
    model = llm.bind_tools([search_jobs], tool_choice="any")
    msg = model.invoke(
        f"Search for {state['role']} jobs in {state['location']}, country {state['country']}."
    )
    jobs = {}
    try:
        for call in msg.tool_calls:
            for j in search_jobs.invoke(call["args"]):
                key = (j["title"].lower(), j["company"].lower(), j["location"].lower())
                jobs[key] = j          # removes duplicates
    except requests.RequestException as e:
        return {"jobs": [], "error": f"Jobs API failed: {type(e).__name__}"}
    return {"jobs": list(jobs.values())}
