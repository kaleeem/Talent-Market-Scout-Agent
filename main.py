from langgraph.types import Command
from src.graph import graph

config = {"configurable": {"thread_id": "run-1"}}
result = graph.invoke({"request": input("Hiring request: ")}, config)

while "__interrupt__" in result:
    for q in result["__interrupt__"][0].value["questions"]:
        print("-", q)
    result = graph.invoke(Command(resume=input("Your answer: ")), config)

if result.get("error"):
    print(result["error"])
print(len(result["jobs"]), "jobs found")
for j in result["jobs"][:5]:
    print(j["title"], "|", j["company"], "|", j["location"])
