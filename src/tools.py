import os
import time
import requests
from dotenv import load_dotenv
from langchain_core.tools import tool

load_dotenv()

@tool
def search_jobs(
    what: str, where: str, country: str, page: int = 1, max_days_old: int | None = 60
) -> list[dict]:
    """Search job postings. what=job title, where=city or state (empty for whole country), country=in/us/gb."""
    params = {"app_id": os.getenv("ADZUNA_APP_ID"), "app_key": os.getenv("ADZUNA_APP_KEY"),
              "what": what, "results_per_page": 50}
    if where:
        params["where"] = where
    if max_days_old:
        params["max_days_old"] = max_days_old
    for attempt in range(3):
        r = requests.get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}",
                         params=params, timeout=15)
        if (r.status_code != 429 and r.status_code < 500) or attempt == 2:
            break
        time.sleep(20)   # rate limited, wait and retry
    r.raise_for_status()
    return [{
        "title": j.get("title", ""),
        "company": j.get("company", {}).get("display_name", ""),
        "location": j.get("location", {}).get("display_name", ""),
        "description": j.get("description", ""),
        "salary_min": j.get("salary_min"),
        "salary_max": j.get("salary_max"),
        "predicted": str(j.get("salary_is_predicted")) == "1",
        "created": j.get("created", ""),
        "url": j.get("redirect_url", ""),
    } for j in r.json().get("results", [])]
