# Talent Market Scout Agent

A CLI-based LangGraph agent that turns a natural-language hiring request into a structured **Talent Market Brief** (Markdown and JSON) using live job postings from the Adzuna API and Google Gemini (`langchain-google-genai`).

## What It Does

1. **Parses the hiring request** (`intake`): Extracts `role`, `locations`, `country`, `seniority`, `work_mode`, `currency`, and `must_have` skills into a Pydantic `Intake` schema.
2. **Clarifies ambiguity once** (`ask_user`): If the role/location is missing or the role is a generic title (e.g., `engineer`, `developer`, `manager`, `analyst`, `consultant`), it pauses with LangGraph `interrupt` to ask 1–3 questions.
3. **Fetches & broadens job searches** (`fetch`): Queries Adzuna (`results_per_page=50`, up to 5 pages per search, up to 5 searches). If fewer than 30 relevant postings are found, it retries up to 2 more times—broadening the query or, on the final retry, searching the whole country.
4. **Filters irrelevant titles** (`filter_jobs`): Reviews fetched titles in chunks of 50 to keep only postings matching the target role and requested seniority.
5. **Extracts skills in parallel & writes the brief** (`analyse_batch` → `write_brief`): Fans out batches of 50 postings via `Send`, normalizes common skill aliases (`ALIASES`), computes salary quartiles (excluding predicted salaries and extreme outliers), and generates a `MarketBrief` saved to `samples/<request>.md` and `samples/<request>.json`.

## Graph Architecture

```mermaid
flowchart TD
    START([START]) --> intake[intake]
    intake -->|unclear and no answers| ask_user[ask_user]
    ask_user --> intake
    intake -->|no role| write_brief[write_brief]
    intake -->|clear| fetch[fetch]
    fetch --> filter_jobs[filter_jobs]
    filter_jobs -->|relevant < 30 and attempts < 3| fetch
    filter_jobs -->|relevant == 0 after retries| write_brief
    filter_jobs -->|Send batches of 50| analyse_batch[analyse_batch]
    analyse_batch --> write_brief
    write_brief --> END([END])
```

## Setup

### Windows (PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install langgraph langchain-core langchain-google-genai pydantic requests python-dotenv
```

### macOS / Linux
```bash
python3 -m venv venv
source venv/bin/activate
pip install langgraph langchain-core langchain-google-genai pydantic requests python-dotenv
```

## Environment Variables

Copy `.env.example` to `.env` and fill in your keys:

| Variable | Description |
| --- | --- |
| `ADZUNA_APP_ID` | Adzuna API application ID |
| `ADZUNA_APP_KEY` | Adzuna API application key |
| `GOOGLE_API_KEY` | Google Gemini API key |
| `GEMINI_MODEL` | Gemini model name (defaults to `gemini-3.5-flash-lite` in `src/llm.py`) |

## How to Run

Activate the virtual environment and run:

```bash
python main.py
```

Enter a hiring request when prompted (for example, `Data Analyst, Bangalore` or `Senior Full Stack Developer, London, hybrid, Python`). If clarifying questions are shown, type your answer to resume the run. Outputs are printed to the terminal and saved to `samples/`.

## Confidence Thresholds

In `src/analysis.py`, `confidence(n)` assigns:
- **High**: `n >= 30` postings (large enough sample for directional stability across employers, skills, and pay)
- **Medium**: `10 <= n < 30` postings (moderate sample; useful signal but more sensitive to individual listings)
- **Low**: `n < 10` postings (small sample; treat as directional only)

For work-mode insights (`remote`, `hybrid`, `on-site`), `confidence(m)` is additionally downgraded to **Low** if fewer than 20% of relevant postings (`m < 0.2 * n`) mention the work mode. Salary bands require at least 5 non-predicted postings after outlier filtering (`[median / 5, median * 5]`).

## Known Limitations

- **Short Adzuna descriptions**: Adzuna search snippets are truncated, so extracted skills are undercounted.
- **Free-tier rate limits**: `src/llm.py` throttles requests via `InMemoryRateLimiter(requests_per_second=0.2, max_bucket_size=1)`; only `analyse_batch` and the summary generation in `write_brief` have fallback handling on model errors.
- **No currency conversion**: Requested currencies differing from the country's local currency (`INR`, `USD`, `GBP`) are noted without conversion, and hourly pay is not converted to annual.
- **Widened searches**: Retry attempts (`attempts > 1`) can broaden queries to related titles or the whole country, so results may include other locations.
- **Keyword-only work mode**: `remote`, `hybrid`, and `on-site` detection relies on simple substring matching in titles and descriptions.
- **No candidate supply data**: Hiring outlook is inferred from posting volume, employers, and salary disclosure only; applicant supply is unknown.
- **In-memory checkpointing**: `MemorySaver` stores state only in memory, so interrupted runs are lost when the process exits.
- **No automated tests**: Verification has been performed via manual CLI runs rather than an automated test suite.
