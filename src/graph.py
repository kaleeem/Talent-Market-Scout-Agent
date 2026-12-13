from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Send
from src.state import ScoutState
from src.nodes import intake, ask_user, fetch, filter_jobs
from src.analysis import analyse_batch, write_brief

def route_intake(state):
    if not state["is_clear"] and not state.get("answers"):
        return "ask_user"
    if not state["role"]:
        return "write_brief"
    return "fetch"

def route_enough(state):
    if len(state["relevant"]) < 30 and state["attempts"] < 3:   # 1 try + 2 retries
        return "fetch"
    jobs = state["relevant"]
    if not jobs:
        return "write_brief"
    return [Send("analyse_batch", {"batch": jobs[i:i + 50]}) for i in range(0, len(jobs), 50)]

builder = StateGraph(ScoutState)
for node in (intake, ask_user, fetch, filter_jobs, analyse_batch, write_brief):
    builder.add_node(node.__name__, node)
builder.add_edge(START, "intake")
builder.add_conditional_edges("intake", route_intake, ["ask_user", "write_brief", "fetch"])
builder.add_edge("ask_user", "intake")
builder.add_edge("fetch", "filter_jobs")
builder.add_conditional_edges("filter_jobs", route_enough,
                              ["fetch", "analyse_batch", "write_brief"])
builder.add_edge("analyse_batch", "write_brief")
builder.add_edge("write_brief", END)

graph = builder.compile(checkpointer=MemorySaver())
