from typing import TypedDict

class ScoutState(TypedDict, total=False):
    request: str          # what the user typed
    role: str
    location: str
    country: str          # Adzuna code: in, us, gb
    is_clear: bool
    questions: list[str]
    answers: str
    jobs: list[dict]
    error: str
