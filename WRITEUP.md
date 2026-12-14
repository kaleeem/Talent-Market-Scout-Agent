# Talent Market Scout

A human-in-the-loop LangGraph agent that turns a natural-language hiring request into a grounded market brief covering job demand, salary benchmarks, skills, active employers, and hiring outlook.

**Live application:** https://talent-market-scout-agent-m7ela6xnnghiyqcpv5kckw.streamlit.app/  
**Repository:** https://github.com/kaleeem/Talent-Market-Scout-Agent

---

## Problem and Solution

Hiring teams often start with loose requests—like `"Engineer, Texas"` or `"Senior Full Stack Developer, Bengaluru, hybrid, Python"`—and rely on guesswork or manual searches to set title and pay expectations.

**Talent Market Scout** splits semantic reasoning from deterministic math: **the model reads, Python counts.** Google Gemini (`gemini-3.5-flash-lite`) parses requests, picks search terms, filters titles, extracts skills, and writes the summary. Python handles deduplication, salary quartiles, confidence levels, retry limits, and fallbacks.

---

## Architecture and Graph Design

The agent runs on a typed `ScoutState` `TypedDict` (`src/state.py`) through a compiled LangGraph `StateGraph` (`src/graph.py`) backed by `MemorySaver`.

```mermaid
flowchart LR
    START([START]) --> intake[intake]
    intake -->|unclear & no answers| ask_user[ask_user]
    ask_user --> intake
    intake -->|no role| write_brief[write_brief]
    intake -->|clear| fetch[fetch]
    fetch --> filter_jobs[filter_jobs]
    filter_jobs -->|relevant < 30 & attempts < 3| fetch
    filter_jobs -->|relevant == 0| write_brief
    filter_jobs -->|Send batches of 50| analyse_batch[analyse_batch]
    analyse_batch --> write_brief
    write_brief --> END([END])
```

- **Tool calling & retrieval (`src/tools.py`, `src/nodes.py`):** Adzuna is exposed as a `@tool` (`search_jobs`) bound via `llm.bind_tools(..., tool_choice="any")`. Each search paginates up to 5 pages of 50 postings (250 postings max) and deduplicates by `(title, company, location)`.
- **Adaptive retries & parallel batching (`src/graph.py`):** Under 30 relevant postings, `route_enough` loops back to `fetch` up to twice (`attempts < 3`), dropping the 60-day `max_days_old` filter and widening to country-wide (`where=""`) on the final retry. It then fans out 50-posting batches via `Send` to `analyse_batch`, accumulating `batch_skills` and `failed_batches` via `operator.add`.

---

## Human-in-the-Loop Design

Allowing an LLM to silently guess missing fields wastes API calls and produces the wrong brief—assuming `"Engineer, Texas"` means civil engineering in Houston instead of software engineering in Austin.

When `intake` sees an unclear request, missing role/location, or generic title (`engineer`, `developer`, `manager`, `analyst`, `consultant`), `route_intake` routes to `ask_user`, pausing execution with `interrupt({"questions": ...})`. `MemorySaver` checkpoints the state under `thread_id`, and the CLI (`main.py`) or Streamlit app (`app.py`) resumes the exact run via `Command(resume=answer)`.

`ask_user` sits in its own node because LangGraph re-runs an interrupted node from the start upon resume. To prevent vague replies from causing infinite loops, `route_intake` only routes to `ask_user` when `answers` is empty; if `role` remains empty afterward, it routes straight to `write_brief`.

---

## Data Analysis and Structured Output

Every LLM step uses `llm.with_structured_output(Schema).with_retry(stop_after_attempt=3)` against Pydantic models (`Intake`, `Relevant`, `BatchSkills`, `Narrative`, `MarketBrief` in `src/schemas.py`) so downstream Python never parses free-form text.

Python calculates all metrics deterministically in `src/analysis.py`:
- **Confidence levels:** **High** (`30+` relevant postings), **Medium** (`10–29`), and **Low** (`< 10`), with work-mode findings downgraded to **Low** below 20% prevalence. These reflect raw posting counts, not statistical confidence or full market coverage.
- **Salary methodology:** Computes midpoints of `salary_min`/`salary_max`, excludes Adzuna-predicted pay, drops outliers outside `[median / 5, median * 5]`, and requires at least **5** usable salaries before reporting quartiles or enabling offer comparison (`src/offer.py`). Undisclosed pay limits how representative benchmarks are.

---

## Engineering Decisions and Failure Modes

Live testing uncovered silent logic errors that passed without exceptions:

- **Location precision:** Early city requests sometimes led the model to query the surrounding state too, inflating results with non-city listings. I constrained `intake` and filtered initial `fetch` calls to `state["locations"]`, reserving widening for retries.
- **Seniority leakage:** Senior-role queries initially retained all experience levels from Adzuna. `fetch` now prepends `seniority` to search terms, and `filter_jobs` filters titles against `state["seniority"]`, though unlabelled job titles remain hard to classify.
- **Known trade-offs:** Short Adzuna snippets undercount skills; widened retries mix locations in salary figures; Gemini free-tier rate limits (`InMemoryRateLimiter` at 0.2 req/s) slow large runs; and `analyse_batch` / `Narrative` failures degrade gracefully via `failed_batches` run notes and `"Not assessed"` outlook fallbacks. The outlook uses posting demand only (no candidate-supply data), and `MemorySaver` loses paused runs if the app restarts.

---

## Product Experience, Testing, and What's Next

The Streamlit app (`app.py`) turns these briefs into a recruiter workflow: sidebar input with presets, live step progress, clarification prompts, outlook banner, four stat cards, two-column **Overview** (summary, skills bars, confidence-labelled insights, top employers), **Salary** histogram and offer check, **Jobs** table with source links, **Run notes**, `Try again` recovery, and CSV/JSON/Markdown exports.

**14 offline tests** (`pytest` in `tests/test_scout.py`) use `monkeypatch` and Streamlit `AppTest` to verify routing, retries, batching, confidence boundaries, salary filtering, deduplication, failed-batch fallbacks, pause/resume, and offer checks without spending API quota (live APIs are untested in CI).

**Planned next steps (not yet implemented):**
- Second job source with fuller descriptions and better skill extraction.
- Tighter geographic/seniority filtering, isolating requested-city metrics from retries.
- Currency and hourly-to-annual pay normalization.
- Candidate-supply signals alongside posting demand.
- Database checkpointing, search-plan approval, and quality monitoring.

Kaleem M
