from types import SimpleNamespace
import pytest
from langgraph.types import Command, Send

import src.analysis as analysis
import src.graph as graph_mod
import src.nodes as nodes
from src.schemas import BatchSkills, Intake, JobSkills, Narrative, Relevant


def _make_job(
    title="Data Analyst",
    company="Acme",
    location="Bangalore",
    salary_min=1_000_000,
    salary_max=1_200_000,
    predicted=False,
    created="2026-12-10T00:00:00Z",
    description="SQL and Python",
):
    return {
        "title": title,
        "company": company,
        "location": location,
        "description": description,
        "salary_min": salary_min,
        "salary_max": salary_max,
        "predicted": predicted,
        "created": created,
    }


def _fake_structured_router(mapping):
    class _Runner:
        def __init__(self, schema):
            self.schema = schema

        def invoke(self, prompt):
            val = mapping[self.schema]
            return val(prompt) if callable(val) else val

    return lambda schema: _Runner(schema)


# 1. Routing
def test_route_intake_behaviour():
    assert graph_mod.route_intake({"is_clear": False, "role": "Engineer"}) == "ask_user"
    # Asks only once even if still marked unclear after user answers
    assert (
        graph_mod.route_intake({"is_clear": False, "answers": "Software", "role": "Software Engineer"})
        == "fetch"
    )
    # Missing role after answers routes straight to write_brief
    assert graph_mod.route_intake({"is_clear": False, "answers": "anything", "role": ""}) == "write_brief"
    assert graph_mod.route_intake({"is_clear": True, "role": ""}) == "write_brief"


# 2. Retries & batching
def test_route_enough_retries_and_batches_of_50():
    # Under 30 relevant postings with attempts < 3 -> fetch again
    assert graph_mod.route_enough({"relevant": [_make_job()] * 29, "attempts": 1}) == "fetch"
    assert graph_mod.route_enough({"relevant": [_make_job()] * 29, "attempts": 2}) == "fetch"

    # Stops retrying after 3 attempts; 0 relevant -> write_brief
    assert graph_mod.route_enough({"relevant": [], "attempts": 3}) == "write_brief"

    # Stops retrying at 3 attempts and batches remaining postings
    sends_after_3 = graph_mod.route_enough({"relevant": [_make_job()] * 10, "attempts": 3})
    assert isinstance(sends_after_3, list) and len(sends_after_3) == 1
    assert isinstance(sends_after_3[0], Send)
    assert sends_after_3[0].node == "analyse_batch"
    assert len(sends_after_3[0].arg["batch"]) == 10

    # 30 or more relevant postings split into batches of 50
    sends = graph_mod.route_enough({"relevant": [_make_job()] * 120, "attempts": 1})
    assert len(sends) == 3
    assert [len(s.arg["batch"]) for s in sends] == [50, 50, 20]


# 3. Confidence boundaries
@pytest.mark.parametrize(
    ("count", "expected"),
    [(9, "Low"), (10, "Medium"), (29, "Medium"), (30, "High")],
)
def test_confidence_boundaries(count, expected):
    assert analysis.confidence(count) == expected


# 4. Salary filtering & thresholds
def test_salary_excludes_predicted_and_outliers(monkeypatch):
    monkeypatch.setattr(
        analysis,
        "structured",
        _fake_structured_router(
            {
                Narrative: Narrative(
                    summary="Summary",
                    suggested_title="Data Analyst",
                    hiring_outlook="Competitive",
                    outlook_reason="Reason",
                )
            }
        ),
    )

    jobs = [
        _make_job(company="C1", salary_min=1_000_000, salary_max=1_000_000),
        _make_job(company="C2", salary_min=1_200_000, salary_max=1_200_000),
        _make_job(company="C3", salary_min=1_400_000, salary_max=1_400_000),
        _make_job(company="C4", salary_min=1_600_000, salary_max=1_600_000),
        _make_job(company="C5", salary_min=1_800_000, salary_max=1_800_000),
        # Predicted salary should be excluded
        _make_job(company="Pred", salary_min=9_000_000, salary_max=9_000_000, predicted=True),
        # Extreme hourly/monthly outlier (< median/5 and > median*5) should be excluded
        _make_job(company="LowOutlier", salary_min=50_000, salary_max=50_000),
        _make_job(company="HighOutlier", salary_min=50_000_000, salary_max=50_000_000),
    ]
    brief = analysis.write_brief(
        {
            "country": "in",
            "role": "Data Analyst",
            "locations": ["Bangalore"],
            "relevant": jobs,
            "jobs": jobs,
            "searches": [{"what": "Data Analyst", "where": "Bangalore"}],
            "batch_skills": [],
        }
    )["brief"]
    assert brief["salary_band"] == "INR 1,100,000 to 1,700,000 (median 1,400,000)"
    assert any("5 of 8 disclose usable pay" in i["finding"] for i in brief["insights"])

    # Fewer than 5 usable postings -> Not enough disclosed salaries
    brief_few = analysis.write_brief(
        {
            "country": "in",
            "role": "Data Analyst",
            "locations": ["Bangalore"],
            "relevant": jobs[:4] + [jobs[5]],
            "jobs": jobs[:5],
            "searches": [],
            "batch_skills": [],
        }
    )["brief"]
    assert brief_few["salary_band"] == "Not enough disclosed salaries"


# 5. Duplicate postings removed
def test_fetch_removes_duplicates(monkeypatch):
    fake_msg = SimpleNamespace(
        tool_calls=[{"args": {"what": "Data Analyst", "where": "Bangalore"}}]
    )
    monkeypatch.setattr(
        nodes,
        "llm",
        SimpleNamespace(bind_tools=lambda *a, **kw: SimpleNamespace(invoke=lambda p: fake_msg)),
    )
    monkeypatch.setattr(
        nodes,
        "search_jobs",
        SimpleNamespace(
            invoke=lambda args: [
                _make_job(title="Data Analyst", company="Acme Corp", location="Bangalore"),
                _make_job(title="data analyst", company="acme corp", location="bangalore"),
                _make_job(title="Senior Data Analyst", company="Acme Corp", location="Bangalore"),
            ]
        ),
    )

    out = nodes.fetch(
        {"role": "Data Analyst", "locations": ["Bangalore"], "country": "in", "jobs": []}
    )
    assert len(out["jobs"]) == 2
    assert {j["title"].lower() for j in out["jobs"]} == {"data analyst", "senior data analyst"}


# 6. Failed skill batch still produces a brief with a run note
def test_failed_skill_batch_produces_brief_with_note(monkeypatch):
    def _boom(_schema):
        class _Runner:
            def invoke(self, _prompt):
                raise RuntimeError("model unavailable")

        return _Runner()

    monkeypatch.setattr(analysis, "structured", _boom)
    batch_out = analysis.analyse_batch({"batch": [_make_job(), _make_job(company="Beta")]})
    assert batch_out == {"batch_skills": [], "failed_batches": [2]}

    monkeypatch.setattr(
        analysis,
        "structured",
        _fake_structured_router(
            {
                Narrative: Narrative(
                    summary="Summary",
                    suggested_title="Data Analyst",
                    hiring_outlook="Competitive",
                    outlook_reason="Reason",
                )
            }
        ),
    )
    brief = analysis.write_brief(
        {
            "country": "in",
            "role": "Data Analyst",
            "locations": ["Bangalore"],
            "relevant": [_make_job(), _make_job(company="Beta")],
            "jobs": [_make_job(), _make_job(company="Beta")],
            "searches": [],
            "batch_skills": batch_out["batch_skills"],
            "failed_batches": batch_out["failed_batches"],
        }
    )["brief"]
    assert "Skill extraction failed for 2 postings; skill counts are incomplete" in brief["run_notes"]


# 7. Full graph: "Engineer, Texas" pauses, resumes with answer, returns a brief
def test_full_graph_engineer_texas_pause_and_resume(monkeypatch):
    def _intake_fn(prompt):
        if "Answers: none" in prompt:
            return Intake(
                role="Engineer",
                locations=["Texas"],
                country="us",
                is_clear=False,
                questions=["What type of engineer?", "Which cities in Texas?"],
            )
        return Intake(
            role="Software Engineer",
            locations=["Austin", "Dallas"],
            country="us",
            is_clear=True,
            questions=[],
        )

    def _relevant_fn(_prompt):
        return Relevant(keep=list(range(35)))

    def _skills_fn(_prompt):
        return BatchSkills(jobs=[JobSkills(number=i, skills=["python", "sql"]) for i in range(35)])

    router = _fake_structured_router(
        {
            Intake: _intake_fn,
            Relevant: _relevant_fn,
            BatchSkills: _skills_fn,
            Narrative: Narrative(
                summary="Software Engineer hiring is active in Austin and Dallas.",
                suggested_title="Software Engineer",
                hiring_outlook="Competitive",
                outlook_reason="Steady demand across both cities.",
            ),
        }
    )
    monkeypatch.setattr(nodes, "structured", router)
    monkeypatch.setattr(analysis, "structured", router)

    fake_tool_msg = SimpleNamespace(
        tool_calls=[
            {"args": {"what": "Software Engineer", "where": "Austin"}},
            {"args": {"what": "Software Engineer", "where": "Dallas"}},
        ]
    )
    monkeypatch.setattr(
        nodes,
        "llm",
        SimpleNamespace(bind_tools=lambda *a, **kw: SimpleNamespace(invoke=lambda p: fake_tool_msg)),
    )

    def _fake_search(args):
        city = args.get("where", "Austin")
        return [
            _make_job(
                title=f"Software Engineer {i}",
                company=f"Company {i}",
                location=f"{city}, TX",
                salary_min=130_000 + i * 1000,
                salary_max=150_000 + i * 1000,
            )
            for i in range(18)
        ]

    monkeypatch.setattr(nodes, "search_jobs", SimpleNamespace(invoke=_fake_search))

    config = {"configurable": {"thread_id": "test-engineer-tx"}}
    paused = graph_mod.graph.invoke({"request": "Engineer, Texas"}, config)
    assert "__interrupt__" in paused
    assert paused["__interrupt__"][0].value["questions"] == [
        "What type of engineer?",
        "Which cities in Texas?",
    ]

    resumed = graph_mod.graph.invoke(Command(resume="Software engineer in Austin and Dallas"), config)
    assert "__interrupt__" not in resumed
    brief = resumed["brief"]
    assert brief["suggested_title"] == "Software Engineer"
    assert set(brief["top_skills"]) == {"python", "sql"}
    assert any("Searched: Software Engineer in Austin; Software Engineer in Dallas" in n for n in brief["run_notes"])
