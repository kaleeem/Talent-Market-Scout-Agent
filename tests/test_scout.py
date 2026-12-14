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
    url="https://example.com/job/1",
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
        "url": url,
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
    assert brief["fetched_count"] == 8
    assert brief["relevant_count"] == 8
    assert brief["employer_count"] == 8
    assert brief["salary_min"] == 1_000_000
    assert brief["salary_q1"] == 1_100_000
    assert brief["salary_median"] == 1_400_000
    assert brief["salary_q3"] == 1_700_000
    assert brief["salary_max"] == 1_800_000
    assert brief["pay_disclosed_count"] == 5
    assert brief["pay_disclosed_pct"] == 62.5
    assert "Date range: last 60 days" in brief["run_notes"]
    pred_row = [r for r in brief["job_evidence"] if r["company"] == "Pred"][0]
    assert pred_row["pay"] == ""
    assert pred_row["url"] == "https://example.com/job/1"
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
    assert brief_few["salary_min"] is None
    assert brief_few["salary_median"] is None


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
    assert len(brief["top_skills_data"]) == 2
    assert all(item["pct"] == 100.0 for item in brief["top_skills_data"])
    assert len(brief["top_employers"]) == 5
    assert len(brief["job_evidence"]) == 35
    assert any("Searched: Software Engineer in Austin; Software Engineer in Dallas" in n for n in brief["run_notes"])


def test_max_days_old_dropped_only_on_last_retry(monkeypatch):
    seen_args = []
    fake_msg = SimpleNamespace(
        tool_calls=[{"args": {"what": "Rust Developer", "where": "Mysuru"}}]
    )
    monkeypatch.setattr(
        nodes,
        "llm",
        SimpleNamespace(bind_tools=lambda *a, **kw: SimpleNamespace(invoke=lambda p: fake_msg)),
    )

    def _capture_search(args):
        seen_args.append(dict(args))
        return []

    monkeypatch.setattr(nodes, "search_jobs", SimpleNamespace(invoke=_capture_search))

    nodes.fetch({"role": "Rust Developer", "locations": ["Mysuru"], "country": "in", "attempts": 0, "jobs": []})
    assert "max_days_old" not in seen_args[-1]  # uses tool default (60)

    nodes.fetch({"role": "Rust Developer", "locations": ["Mysuru"], "country": "in", "attempts": 2, "searches": [{"what": "Rust Developer", "where": "Mysuru"}], "jobs": []})
    assert seen_args[-1]["where"] == ""
    assert seen_args[-1]["max_days_old"] is None

    brief = analysis.write_brief(
        {
            "country": "in",
            "role": "Rust Developer",
            "locations": ["Mysuru"],
            "attempts": 3,
            "relevant": [],
            "jobs": [],
            "searches": [],
            "batch_skills": [],
        }
    )["brief"]
    assert "Date range: all available dates (last retry dropped 60-day limit)" in brief["run_notes"]


def test_dashboard_renders_without_errors_on_empty_and_populated(monkeypatch):
    from pathlib import Path
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    class _FakeGraph:
        def __init__(self, brief):
            self.brief = brief

        def stream(self, inp, cfg, stream_mode="updates"):
            yield {"write_brief": {"brief": self.brief}}

        def get_state(self, cfg):
            return SimpleNamespace(
                tasks=[],
                values={
                    "role": "Data Analyst",
                    "jobs": [_make_job()] * self.brief["fetched_count"],
                    "relevant": [_make_job()] * self.brief["relevant_count"],
                    "errors": [],
                    "brief": self.brief,
                },
            )

    monkeypatch.setattr(
        analysis,
        "structured",
        _fake_structured_router(
            {
                Narrative: Narrative(
                    summary="Summary text.",
                    suggested_title="Data Analyst",
                    hiring_outlook="Favourable",
                    outlook_reason="Healthy demand.",
                )
            }
        ),
    )
    jobs = [_make_job(company=f"Co{i}", salary_min=1_000_000 + i * 100_000, salary_max=1_200_000 + i * 100_000) for i in range(6)]
    brief = analysis.write_brief(
        {
            "country": "in",
            "role": "Data Analyst",
            "locations": ["Bangalore"],
            "relevant": jobs,
            "jobs": jobs,
            "searches": [{"what": "Data Analyst", "where": "Bangalore"}],
            "batch_skills": [["sql", "python"]] * 6,
        }
    )["brief"]

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    st.cache_resource.clear()
    monkeypatch.setattr(graph_mod, "graph", _FakeGraph(brief))
    at = AppTest.from_file(app_path).run(timeout=20)
    at.sidebar.text_input[0].set_value("Data Analyst, Bangalore").run(timeout=20)
    gen_btn = [b for b in at.sidebar.button if b.label == "Generate brief"][0]
    gen_btn.click().run(timeout=20)
    assert not at.exception
    assert not at.error
    assert len(at.metric) == 4
    assert len(at.table) == 1
    assert len(at.dataframe) == 1
    assert len(at.tabs) == 4
    assert any("Enter an annual salary to compare it" in m.value for m in at.markdown)

    # Empty brief shows "Not enough data" / insufficient salary info
    empty_brief = analysis.write_brief(
        {
            "country": "in",
            "role": "Data Analyst",
            "locations": ["Bangalore"],
            "relevant": [],
            "jobs": [_make_job()],
            "searches": [{"what": "Data Analyst", "where": "Bangalore"}],
            "batch_skills": [],
        }
    )["brief"]
    st.cache_resource.clear()
    monkeypatch.setattr(graph_mod, "graph", _FakeGraph(empty_brief))
    at_empty = AppTest.from_file(app_path).run(timeout=20)
    at_empty.sidebar.text_input[0].set_value("Data Analyst, Bangalore").run(timeout=20)
    gen_btn_empty = [b for b in at_empty.sidebar.button if b.label == "Generate brief"][0]
    gen_btn_empty.click().run(timeout=20)
    assert not at_empty.exception
    assert sum(c.value == "Not enough data" for c in at_empty.caption) >= 2
    assert any("Fewer than 5 disclosed salaries" in i.value for i in at_empty.info)


def test_evaluate_offer_positions_closest_and_insufficient_data():
    from src.offer import evaluate_offer

    evidence = [
        {"title": f"Role {i}", "company": f"Co {i}", "location": "Austin", "pay": f"USD {val:,.0f}", "url": f"https://example.com/{i}"}
        for i, val in enumerate([100_000, 120_000, 140_000, 160_000, 180_000, 200_000])
    ]
    # Predicted or empty pay entries must be ignored
    evidence.append({"title": "Pred", "company": "P", "location": "Austin", "pay": "USD 500,000 (predicted)", "url": "https://example.com/p"})
    evidence.append({"title": "Blank", "company": "B", "location": "Austin", "pay": "", "url": "https://example.com/b"})

    assert evaluate_offer(150_000, evidence[:4]) is None

    low = evaluate_offer(90_000, evidence)
    assert low["below_pct"] == 0.0
    assert low["position"] == "Below the middle 50% of advertised salaries."
    assert len(low["closest"]) == 5

    mid = evaluate_offer(150_000, evidence)
    assert mid["below_pct"] == 50.0
    assert mid["diff_from_median"] == 0.0
    assert mid["position"] == "Within the middle 50% of advertised salaries."
    assert mid["closest"][0]["url"].startswith("https://example.com/")

    high = evaluate_offer(220_000, evidence)
    assert high["below_pct"] == 100.0
    assert high["position"] == "Above the middle 50% of advertised salaries."


def test_offer_panel_updates_without_rerunning_graph(monkeypatch):
    from pathlib import Path
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    class _CountingGraph:
        def __init__(self, brief):
            self.brief = brief
            self.stream_calls = 0

        def stream(self, inp, cfg, stream_mode="updates"):
            self.stream_calls += 1
            yield {"write_brief": {"brief": self.brief}}

        def get_state(self, cfg):
            return SimpleNamespace(
                tasks=[],
                values={
                    "role": "Data Analyst",
                    "jobs": [_make_job()] * self.brief["fetched_count"],
                    "relevant": [_make_job()] * self.brief["relevant_count"],
                    "errors": [],
                    "brief": self.brief,
                },
            )

    monkeypatch.setattr(
        analysis,
        "structured",
        _fake_structured_router(
            {
                Narrative: Narrative(
                    summary="Summary text.",
                    suggested_title="Data Analyst",
                    hiring_outlook="Favourable",
                    outlook_reason="Healthy demand.",
                )
            }
        ),
    )
    jobs = [_make_job(company=f"Co{i}", salary_min=1_000_000 + i * 100_000, salary_max=1_200_000 + i * 100_000) for i in range(6)]
    brief = analysis.write_brief(
        {
            "country": "in",
            "role": "Data Analyst",
            "locations": ["Bangalore"],
            "relevant": jobs,
            "jobs": jobs,
            "searches": [{"what": "Data Analyst", "where": "Bangalore"}],
            "batch_skills": [["sql", "python"]] * 6,
        }
    )["brief"]

    fg = _CountingGraph(brief)
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    st.cache_resource.clear()
    monkeypatch.setattr(graph_mod, "graph", fg)
    at = AppTest.from_file(app_path).run(timeout=20)
    at.sidebar.text_input[0].set_value("Data Analyst, Bangalore").run(timeout=20)
    gen_btn = [b for b in at.sidebar.button if b.label == "Generate brief"][0]
    gen_btn.click().run(timeout=20)
    assert fg.stream_calls == 1
    assert any("Enter an annual salary to compare it" in m.value for m in at.markdown)

    at.number_input[0].set_value(1_350_000)
    check_btn = [b for b in at.button if b.label == "Check offer"][0]
    check_btn.click().run(timeout=20)
    assert fg.stream_calls == 1
    assert any("**Your offer:** INR 1,350,000" in m.value for m in at.markdown)
    assert any("at the median" in m.value for m in at.markdown)
    assert any("compares advertised pay" in c.value for c in at.caption)

    # New search clears offer and searched state
    new_btn = [b for b in at.button if b.label == "New search"][0]
    new_btn.click().run(timeout=20)
    assert at.session_state["offer_amount"] is None
