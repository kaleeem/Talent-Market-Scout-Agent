from pydantic import BaseModel, Field

class Intake(BaseModel):
    role: str
    location: str
    country: str = Field(description="Two-letter Adzuna country code, e.g. in, us, gb")
    is_clear: bool = Field(description="False if the role or location is ambiguous")
    questions: list[str] = Field(default_factory=list, description="1-3 questions if unclear")
