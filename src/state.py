import operator
from typing import Annotated, TypedDict

class ScoutState(TypedDict, total=False):
    request: str
    role: str
    locations: list[str]
    country: str
    seniority: str
    work_mode: str
    currency: str
    must_have: list[str]
    is_clear: bool
    questions: list[str]
    answers: str
    jobs: list[dict]        # everything fetched
    relevant: list[dict]    # only matching titles
    attempts: int
    searches: list[dict]    # search arguments used
    errors: list[str]
    batch_skills: Annotated[list, operator.add]  # parallel results get appended
    failed_batches: Annotated[list, operator.add]
    brief: dict
