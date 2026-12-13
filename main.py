import json
import os
import re
from langgraph.types import Command
from src.graph import graph
from src.render import render_markdown

config = {"configurable": {"thread_id": "run-1"}, "max_concurrency": 2}
request = input("Hiring request: ")
result = graph.invoke({"request": request}, config)

while "__interrupt__" in result:
    for q in result["__interrupt__"][0].value["questions"]:
        print("-", q)
    answer = input("Your answer: ").strip() or "no preference"
    result = graph.invoke(Command(resume=answer), config)

b = result["brief"]
md = render_markdown(b)

name = re.sub(r"[^a-z0-9]+", "-", request.lower()).strip("-")[:40]
os.makedirs("samples", exist_ok=True)
with open(f"samples/{name}.json", "w", encoding="utf-8") as f:
    json.dump(b, f, indent=2)
with open(f"samples/{name}.md", "w", encoding="utf-8") as f:
    f.write(md)
print(md)
