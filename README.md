# Talent Market Scout

Turns a hiring request like "Data Analyst, Bangalore" into a short market
brief built from live job postings: demand, pay, skills and how hard the role
may be to hire.

If the request is vague, it asks before searching.

Live demo: https://talent-market-scout-agent-m7ela6xnnghiyqcpv5kckw.streamlit.app/
(runs on free API tiers, so it may hit daily limits)

## What you get
- A summary and a hiring outlook (Favourable, Competitive or Hard to fill)
- Insights, each with a confidence level and posting count
- A suggested job title, salary band and top skills
- Run notes: questions, answers, searches and assumptions
- JSON and Markdown output

## Architecture

```mermaid
flowchart TB
    subgraph User["User Interaction"]
        user_req["User Hiring Request\nNatural-language input via CLI or Streamlit"]
        user_reply["Human Clarification\nResumes paused run with Command(resume=answer)"]
    end

    subgraph Graph["LangGraph StateGraph + MemorySaver (in-memory checkpointer)"]
        state_box["Shared ScoutState (TypedDict)\nRequest: request, role, locations, country, seniority, work_mode, currency, must_have\nClarification: is_clear, questions, answers\nRetrieval: jobs, relevant, searches, attempts, errors\nAggregation (operator.add): batch_skills, failed_batches | Output: brief"]

        intake["intake (LLM + Pydantic Intake)\nExtract role, locations, country, seniority, work_mode, currency, must_have"]
        route_intake{"route_intake\nClear or answered? Role present?"}
        ask_user["ask_user (LangGraph interrupt)\nPause execution and emit 1-3 questions"]
        fetch["fetch (LLM bind_tools + Python)\nCall search_jobs, paginate up to 250/search, dedupe on title/company/location"]
        filter_jobs["filter_jobs (LLM + Pydantic Relevant)\nScore relevance & seniority in 50-title chunks"]
        route_enough{"route_enough\nrelevant >= 30 or attempts == 3?"}
        send_fanout["LangGraph Send API\nFan out batches of 50 (max_concurrency=2)"]

        subgraph Workers["Parallel Batch Workers"]
            b1["analyse_batch #1\nLLM + BatchSkills"]
            b2["analyse_batch #2\nLLM + BatchSkills"]
            bn["analyse_batch #N\nLLM + BatchSkills"]
        end

        write_brief["write_brief (Python + Pydantic Narrative/MarketBrief)\nCompute quartiles, confidence, top skills/employers, fallbacks & summary"]
    end

    subgraph External["External Services"]
        gemini["Google Gemini API\ngemini-3.5-flash-lite + InMemoryRateLimiter (0.2 req/s)"]
        adzuna["Adzuna Jobs API\nsearch_jobs @tool (max_days_old=60, 429/5xx retries)"]
    end

    subgraph Output["Output"]
        brief["MarketBrief Output\nStreamlit Dashboard, Markdown, JSON & Job Evidence CSV"]
    end

    user_req --> intake
    intake --> route_intake
    route_intake -->|"unclear and no answers"| ask_user
    ask_user -->|"interrupt()"| user_reply
    user_reply -->|"Command(resume=...)"| intake
    route_intake -->|"no role"| write_brief
    route_intake -->|"clear or answered"| fetch

    fetch <-->|"search_jobs @tool (up to 5 pages x 50)"| adzuna
    fetch --> filter_jobs
    filter_jobs --> route_enough

    route_enough -->|"relevant < 30 and attempts < 3 (max 2 retries)"| fetch
    route_enough -->|"relevant == 0"| write_brief
    route_enough -->|"relevant > 0: batches of 50"| send_fanout

    send_fanout --> b1
    send_fanout --> b2
    send_fanout --> bn

    b1 -->|"operator.add"| write_brief
    b2 -->|"operator.add"| write_brief
    bn -->|"operator.add"| write_brief

    intake -.->|"structured(Intake)"| gemini
    fetch -.->|"bind_tools"| gemini
    filter_jobs -.->|"structured(Relevant)"| gemini
    b2 -.->|"structured(BatchSkills)"| gemini
    write_brief -.->|"structured(Narrative)"| gemini

    write_brief --> brief

    classDef human fill:#fef3c7,stroke:#d97706,color:#1e293b
    classDef llm fill:#dbeafe,stroke:#2563eb,color:#1e293b
    classDef py fill:#dcfce7,stroke:#16a34a,color:#1e293b
    classDef ext fill:#f1f5f9,stroke:#475569,color:#0f172a
    classDef out fill:#ede9fe,stroke:#6d28d9,color:#1e293b

    class user_req,user_reply,ask_user human
    class intake,filter_jobs,b1,b2,bn llm
    class route_intake,fetch,route_enough,send_fanout,write_brief py
    class gemini,adzuna ext
    class brief,state_box out
```

## Architecture & Execution Flow

1. **State-driven orchestration (`src/state.py`, `src/graph.py`):** Every node reads from and returns partial updates to a typed `ScoutState` `TypedDict`. List fields produced by parallel workers (`batch_skills` and `failed_batches`) use `Annotated[list, operator.add]` reducers so LangGraph merges concurrent batch outputs safely.
2. **Intake and conditional clarification (`src/nodes.py`, `src/schemas.py`):** `intake` parses the request into a Pydantic `Intake` schema (`role`, `locations`, `country`, `seniority`, `work_mode`, `currency`, `must_have`). A deterministic guard marks generic titles (`engineer`, `developer`, `manager`, `analyst`, `consultant`) unclear. `route_intake` routes unclear requests without prior answers to `ask_user`, and routes straight to `write_brief` if no role remains after clarification.
3. **Tool-based job retrieval (`src/nodes.py`, `src/tools.py`):** `fetch` binds `search_jobs` (`@tool`) to Gemini with `tool_choice="any"`. On the initial attempt, Python filters tool calls to the requested `locations` so a city search does not spill into the wider state. Each search paginates up to 5 pages of 50 results (up to 250 postings per search), retries HTTP `429`/`5xx` responses up to 3 times, and deduplicates postings by `(title, company, location)`.
4. **Relevance filtering and bounded retries (`src/nodes.py`, `src/graph.py`):** `filter_jobs` evaluates fetched titles in 50-posting chunks against the target role and `seniority`. If fewer than 30 relevant postings remain and `attempts < 3`, `route_enough` loops back to `fetch` (maximum 2 retries). On the final retry (`attempts == 2`), `fetch` widens to a whole-country search (`where=""`) and drops the default 60-day `max_days_old` filter.
5. **Parallel batch analysis with LangGraph `Send` (`src/graph.py`, `src/analysis.py`):** When `relevant` is non-empty after filtering/retries, `route_enough` emits `Send("analyse_batch", {"batch": ...})` tasks in chunks of 50 (capped at `max_concurrency: 2` and throttled via `InMemoryRateLimiter` at 0.2 req/s). Each worker extracts mentioned skills via `BatchSkills` and normalizes aliases (`ALIASES`), recording failed batch counts in `failed_batches` instead of crashing the run.
6. **Result aggregation and brief generation (`src/analysis.py`, `src/render.py`):** `write_brief` aggregates postings, deduplicated skill counts, top 5 employers, 30-day recency, count-based confidence (`High` >= 30, `Medium` 10–29, `Low` < 10; work-mode < 20% downgraded to `Low`), and interquartile salary bands (excluding predicted pay and `[median / 5, median * 5]` outliers, requiring >= 5 usable salaries). Gemini writes only the `Narrative` summary (with a deterministic fallback if unavailable), producing a `MarketBrief` exported to JSON, Markdown, CSV, and the Streamlit UI.
7. **Checkpointing and human-in-the-loop execution (`src/graph.py`, `main.py`, `app.py`):** The graph is compiled with `MemorySaver()`, which checkpoints execution state by `thread_id` in memory (non-persistent across process restarts). `ask_user` calls `interrupt({"questions": ...})` to pause execution until the user supplies clarification, and `Command(resume=answer)` resumes the checkpoint back into `intake`—with `not state.get("answers")` preventing infinite clarification loops.

| Design Decision | Why It Was Chosen |
| --- | --- |
| LangGraph `StateGraph` | Explicit orchestration, cyclic retries, and conditional control flow |
| Typed shared state (`ScoutState`) | Consistent schema and `operator.add` merging across nodes and parallel workers |
| `interrupt()` + single-ask guard | Clarifies ambiguous requests instead of guessing, without risking infinite loops |
| Adzuna as LangChain `@tool` | Structured tool-based retrieval with bounded pagination and URL-safe error capture |
| Pagination and deduplication | Collects up to 250 postings per search while removing cross-page/city duplicates |
| LangGraph `Send` | Parallel skill extraction across 50-posting batches with isolated failure handling |
| Pydantic schemas (`with_structured_output`) | Predictable typed outputs from Gemini with automatic retry (`stop_after_attempt=3`) |
| Python calculations | Deterministic, auditable counts, outlier-filtered salary quartiles, and confidence levels |
| `MemorySaver` | In-memory execution checkpointing to support pause/resume and `Try again` recovery |

## Setup

You need Python, a free [Adzuna API key](https://developer.adzuna.com/) and a
free [Gemini API key](https://aistudio.google.com/apikey). Tested on Python 3.14.

```bash
git clone https://github.com/kaleeem/Talent-Market-Scout-Agent.git
cd Talent-Market-Scout-Agent
python -m venv venv
```

Activate it:

```bash
venv\Scripts\activate        # Windows
source venv/bin/activate     # macOS/Linux
```

Then:

```bash
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in:

```
ADZUNA_APP_ID=
ADZUNA_APP_KEY=
GOOGLE_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
```

## Run it

```bash
streamlit run app.py    # web UI
python main.py          # command line, saves to samples/
```

Try `Data Analyst, Bangalore` (runs straight through) or `Engineer, Texas`
(asks first). Requests can also include seniority, work mode, currency and
required skills (currency is not converted). Large searches can take a few
minutes on the free tier.

## Run tests

```bash
pip install -r requirements-dev.txt
pytest
```

The test suite runs offline with mocked model and Adzuna responses (no API quota used).

## Confidence levels

| Level | Postings behind the finding |
|---|---|
| High | 30 or more |
| Medium | 10 to 29 |
| Low | Under 10 |

30 is a common rule of thumb for a usable sample, and under 10 is too thin to
rely on. Work mode (remote, hybrid, on-site) is also marked Low when under 20%
of postings mention it.

## Salary method
The midpoint of each posting's salary range is used. Predicted salaries and
extreme outliers are excluded. A band is shown only with at least five figures.

## Known limitations
- Adzuna returns short descriptions, so skills are undercounted.
- Confidence uses raw counts, not the share of postings.
- Gemini's free tier has per-minute and daily limits.
- Only skill analysis and the summary have fallbacks for model errors.
- If the summary fails, the outlook defaults to Competitive, marked
  "Not assessed".
- Widened searches can include other locations or related titles.
- No currency conversion or hourly-to-annual conversion.
- Remote and hybrid are keyword matches.
- The outlook has no data on candidate supply.
- A paused run is lost if the app closes.

## Samples
See [`samples/`](samples/) for example briefs, and [`WRITEUP.md`](WRITEUP.md) for a one-page technical write-up.
