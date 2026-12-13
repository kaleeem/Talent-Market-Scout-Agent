# Talent Market Scout Agent — Technical Write-Up

## Architecture and State

The agent is implemented as a LangGraph `StateGraph` (`src/graph.py`) backed by a shared `ScoutState` `TypedDict` (`src/state.py`). `ScoutState` tracks the raw `request`, parsed intake fields (`role`, `locations`, `country`, `seniority`, `work_mode`, `currency`, `must_have`), clarification state (`is_clear`, `questions`, `answers`), retrieval state (`jobs`, `relevant`, `attempts`, `searches`, `errors`), parallel map-reduce accumulators (`batch_skills` and `failed_batches` annotated with `operator.add`), and the final `brief`.

All LLM calls use `ChatGoogleGenerativeAI` (`src/llm.py`, defaulting to `gemini-3.5-flash-lite`) with `InMemoryRateLimiter(requests_per_second=0.2, max_bucket_size=1)` and `max_retries=2`, wrapped in `structured(schema)` (`with_structured_output` + `with_retry(stop_after_attempt=3)`) for Pydantic-validated outputs (`src/schemas.py`).

Execution flows through six nodes:
1. `intake` (`src/nodes.py`) extracts structured fields from the user request.
2. `fetch` (`src/nodes.py`) binds the `search_jobs` tool (`src/tools.py`) to query Adzuna across requested locations (up to 5 pages of 50 results per call, capped at 5 calls) and deduplicates postings by `(title, company, location)`.
3. `filter_jobs` (`src/nodes.py`) evaluates fetched titles in chunks of 50 against the target role and seniority.
4. `route_enough` (`src/graph.py`) triggers up to two retry loops back to `fetch` if fewer than 30 relevant postings remain (`attempts < 3`). On `attempts == 2`, `fetch` falls back to a country-wide search (`where=""`).
5. `analyse_batch` (`src/analysis.py`) runs in parallel via LangGraph `Send` over 50-posting batches (`max_concurrency: 2` in `main.py`) to extract skills and normalize aliases (`ALIASES`).
6. `write_brief` (`src/analysis.py`) computes employer counts, recent 30-day activity, interquartile salary bands (excluding predicted salaries and `[median / 5, median * 5]` outliers), work-mode and `must_have` skill insights, and generates a `MarketBrief` saved to `samples/`.

## Human-in-the-Loop and Resume

Ambiguous requests—such as missing a role or location, or using a generic role (`engineer`, `developer`, `manager`, `analyst`, `consultant`)—set `is_clear = False` in `intake`. `route_intake` routes to `ask_user`, which calls `interrupt({"questions": state["questions"]})`. The graph is compiled with `MemorySaver()`, allowing `main.py` to catch `"__interrupt__"`, display the questions, and resume execution on the same `thread_id` via `graph.invoke(Command(resume=answer), config)`. To prevent infinite clarification loops when a user gives a vague answer, `route_intake` only routes to `ask_user` when `not state.get("answers")`; if `role` is still empty afterward, it routes directly to `write_brief`.

## Failure Modes and Mitigations

- **Adzuna API errors (`src/tools.py`, `src/nodes.py`)**: `search_jobs` retries HTTP `429` and `5xx` responses up to 3 times with a 20-second sleep. Remaining `requests.RequestException` errors are caught in `fetch` and recorded by exception type in `errors` without logging request URLs or API keys.
- **LLM rate limits and transient outages (`src/llm.py`, `src/analysis.py`)**: `InMemoryRateLimiter` paces calls to 0.2 req/s (12 RPM) to stay below Free Tier RPM limits. `analyse_batch` catches exceptions and records `failed_batches` counts so partial runs still produce a brief with an incomplete-skills note; `write_brief` catches `Narrative` generation failures and substitutes a fallback summary and run note.

## What's Next

1. **Persistent checkpointing**: Replace `MemorySaver` with SQLite or Postgres checkpointing so interrupted sessions survive process restarts.
2. **Automated test suite**: Add unit and integration tests (mocking Adzuna and Gemini) covering intake routing, retry broadening, salary outlier filtering, and fallback paths.
3. **Richer data & normalization**: Fetch full job descriptions where available, convert hourly/monthly pay and currencies, and replace keyword-based work-mode matching with structured classification.

