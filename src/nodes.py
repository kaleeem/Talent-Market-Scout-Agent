import requests
from langgraph.types import interrupt
from src.llm import llm
from src.schemas import Intake, Relevant
from src.tools import search_jobs

def structured(schema):
    return llm.with_structured_output(schema).with_retry(stop_after_attempt=3)

def intake(state):
    r = structured(Intake).invoke(
        "Read this hiring request. It is unclear if the role or location is ambiguous. "
        "Never invent a role. 'Hiring someone' or 'anything' is not a role. "
        "A generic title such as Engineer or Developer without a field is unclear. "
        "The country code must match the location. "
        "If a city is given, locations must contain only the city or cities, not the state or country.\n"
        f"Request: {state['request']}\nAnswers: {state.get('answers', 'none')}")
    data = r.model_dump(exclude={"questions"})
    data["country"] = r.country.lower() or "in"
    if not r.role or not r.locations:
        data["is_clear"] = False
    if not state.get("answers"):
        data["questions"] = r.questions[:3] or ["Which role and location do you mean?"]
    else:
        data["role"] = r.role
        data["locations"] = r.locations or [""]
    generic = {"engineer", "developer", "manager", "analyst", "consultant"}
    if not state.get("answers") and r.role.lower().strip() in generic:
        data["is_clear"] = False
    return data

def ask_user(state):
    return {"answers": interrupt({"questions": state["questions"]})}

def fetch(state):
    title = state["role"]
    level = state.get("seniority", "")
    if level and level.lower() not in title.lower():
        title = f"{level} {title}"
    searches = list(state.get("searches", []))
    errors = list(state.get("errors", []))
    jobs = {(j["title"].lower(), j["company"].lower(), j["location"].lower()): j
            for j in state.get("jobs", [])}
    prompt = (f"Find {title} jobs. Country: {state['country']}. "
              f"Locations: {state['locations']}. Call search_jobs once per location.")
    if searches:
        prompt += (f" Earlier searches found too few: {searches}. "
                   "Broaden with a more general title or a wider area.")
    msg = llm.bind_tools([search_jobs], tool_choice="any").invoke(prompt)
    calls = [c["args"] for c in msg.tool_calls]
    if not searches:
        calls += [{"what": title, "where": loc} for loc in state["locations"]
                  if not any(loc.lower() in c.get("where", "").lower() for c in calls)]
        allowed = {loc.lower().strip() for loc in state["locations"]}
        calls = [c for c in calls if c.get("where", "").lower().strip() in allowed]
        if not calls:
            calls = [{"what": title, "where": loc} for loc in state["locations"]]
    if state.get("attempts", 0) == 2:
        calls = [{"what": state["role"], "where": ""}]
    for call in calls[:5]:
        args = {**call, "country": state["country"]}
        if state.get("attempts", 0) == 2:
            args["where"] = ""   # last retry: whole country
        searches.append({"what": args["what"], "where": args.get("where", ""), "country": args["country"]})
        for page in range(1, 6):
            try:
                search_args = {**args, "where": args.get("where", ""), "page": page}
                if state.get("attempts", 0) == 2:
                    search_args["max_days_old"] = None
                found = search_jobs.invoke(search_args)
            except requests.RequestException as e:
                errors.append(f"Jobs API failed: {type(e).__name__}")  # never log the URL, it has keys
                break
            for j in found:
                jobs[(j["title"].lower(), j["company"].lower(), j["location"].lower())] = j
            if len(found) < 50:
                break
    return {"jobs": list(jobs.values()), "searches": searches, "errors": errors,
            "attempts": state.get("attempts", 0) + 1}

def filter_jobs(state):
    jobs, keep = state["jobs"], []
    for start in range(0, len(jobs), 50):
        chunk = jobs[start:start + 50]
        titles = "\n".join(f"{i}. {j['title']}" for i, j in enumerate(chunk))
        r = structured(Relevant).invoke(
            f"Role: '{state['role']}'. Return the numbers of ALL titles that are relevant to this role, and leave out unrelated ones."
            f" Requested seniority: {state.get('seniority') or 'any'}. If a seniority is given, leave out titles clearly meant for a different level.\n{titles}")
        kept = [chunk[i] for i in set(r.keep) if 0 <= i < len(chunk)]
        print(f"Filter chunk: kept {len(kept)} of {len(chunk)}")
        keep += kept
    return {"relevant": keep}
