from typing import Literal
from pydantic import BaseModel, Field

class Intake(BaseModel):
    role: str = Field(description="Job title, empty if unknown")
    locations: list[str] = Field(description="Cities or states, empty if unknown")
    country: str = Field(description="Adzuna country code: in, us, gb etc.")
    is_clear: bool
    questions: list[str] = Field(default_factory=list, description="1-3 questions if unclear")
    seniority: str = Field(default="", description="e.g. junior, senior; empty if not given")
    work_mode: str = Field(default="", description="remote, hybrid, on-site or empty")
    currency: str = Field(default="", description="Requested currency code, or empty")
    must_have: list[str] = Field(default_factory=list, description="Skills named in the request")

class Relevant(BaseModel):
    keep: list[int]

class JobSkills(BaseModel):
    number: int
    skills: list[str]

class BatchSkills(BaseModel):
    jobs: list[JobSkills]

class Narrative(BaseModel):
    summary: str
    suggested_title: str = Field(description="A job ad title only, e.g. 'Data Analyst'")
    hiring_outlook: Literal["Favourable", "Competitive", "Hard to fill"]
    outlook_reason: str

class Insight(BaseModel):
    finding: str
    confidence: Literal["High", "Medium", "Low"]
    postings: int

class MarketBrief(Narrative):
    insights: list[Insight]
    salary_band: str
    top_skills: list[str]
    run_notes: list[str]
    fetched_count: int = 0
    relevant_count: int = 0
    employer_count: int = 0
    salary_min: float | None = None
    salary_q1: float | None = None
    salary_median: float | None = None
    salary_q3: float | None = None
    salary_max: float | None = None
    pay_disclosed_count: int = 0
    pay_disclosed_pct: float = 0.0
    top_skills_data: list[dict] = Field(default_factory=list)
    top_employers: list[dict] = Field(default_factory=list)
    job_evidence: list[dict] = Field(default_factory=list)
