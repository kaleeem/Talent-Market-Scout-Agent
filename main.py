import json
import os
import re
from langgraph.types import Command
from src.graph import graph

config = {"configurable": {"thread_id": "run-1"}, "max_concurrency": 2}
request = input("Hiring request: ")
result = graph.invoke({"request": request}, config)

while "__interrupt__" in result:
    for q in result["__interrupt__"][0].value["questions"]:
        print("-", q)
    answer = input("Your answer: ").strip() or "no preference"
    result = graph.invoke(Command(resume=answer), config)

b = result["brief"]
md = "\n".join(
    ["# Talent Market Brief", "", b["summary"], "", "## Insights"]
    + [f"- {i['finding']} ({i['confidence']}, {i['postings']} postings)" for i in b["insights"]]
    + ["", "## Recommendations", f"- Title: {b['suggested_title']}",
       f"- Salary band: {b['salary_band']}", f"- Top skills: {', '.join(b['top_skills'])}",
       "", "## Hiring outlook", f"**{b['hiring_outlook']}**: {b['outlook_reason']}",
       "", "## Run notes"]
    + [f"- {n}" for n in b["run_notes"]])

name = re.sub(r"[^a-z0-9]+", "-", request.lower()).strip("-")[:40]
os.makedirs("samples", exist_ok=True)
with open(f"samples/{name}.json", "w", encoding="utf-8") as f:
    json.dump(b, f, indent=2)
with open(f"samples/{name}.md", "w", encoding="utf-8") as f:
    f.write(md)
print(md)
