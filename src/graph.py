from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver
from src.state import ScoutState
from src.nodes import intake, ask_user, fetch

def route_intake(state):
    # ask only once, so a vague answer can't loop forever
    if not state["is_clear"] and not state.get("answers"):
        return "ask_user"
    return "fetch"

builder = StateGraph(ScoutState)
builder.add_node("intake", intake)
builder.add_node("ask_user", ask_user)
builder.add_node("fetch", fetch)
builder.add_edge(START, "intake")
builder.add_conditional_edges("intake", route_intake, ["ask_user", "fetch"])
builder.add_edge("ask_user", "intake")
builder.add_edge("fetch", END)

graph = builder.compile(checkpointer=MemorySaver())
