import os
import requests
from dotenv import load_dotenv
from langchain_core.tools import tool

load_dotenv()

@tool
def search_jobs(what: str, where: str, country: str) -> list[dict]:
    """Search job postings. what=job title, where=city or state, country=in/us/gb."""
    r = requests.get(
        f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
        params={
            "app_id": os.getenv("ADZUNA_APP_ID"),
            "app_key": os.getenv("ADZUNA_APP_KEY"),
            "what": what,
            "where": where,
            "results_per_page": 50,
        },
        timeout=15,
    )
    r.raise_for_status()
    return [
        {
            "id": j["id"],
            "title": j.get("title", ""),
            "company": j.get("company", {}).get("display_name", ""),
            "location": j.get("location", {}).get("display_name", ""),
            "description": j.get("description", ""),
            "salary_min": j.get("salary_min"),
            "salary_max": j.get("salary_max"),
            "salary_is_predicted": j.get("salary_is_predicted"),
            "created": j.get("created"),
        }
        for j in r.json().get("results", [])
    ]
