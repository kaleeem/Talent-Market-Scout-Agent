# Talent Market Scout: write-up

It turns a hiring request into a market brief an employer can check.
**The model reads, Python counts.**

## Architecture

```mermaid
flowchart LR
    A[intake] -->|unclear| B[ask_user]
    B --> A
    A -->|clear| C[fetch]
    C --> D[filter_jobs]
    D -->|too few, max 2 retries| C
    D -->|batches of 50| E[analyse_batch]
    E --> F[write_brief]
    D -->|nothing found| F
    A -->|no role| F
```

| State | What it holds |
|---|---|
| Request | role, locations, country, seniority, work mode, currency, skills |
| Conversation | questions, answers |
| Search | jobs, relevant jobs, searches, attempts, errors |
| Results | batch skills, failed batches, brief |

Gemini understands the request, filters titles, extracts skills and writes
the summary. Counts, salary figures, confidence and retry limits are code.

## Human-in-the-loop
When a request is unclear, `interrupt()` pauses the graph and the
checkpointer saves it. `Command(resume=...)` continues the same thread.
The pause has its own node because a node restarts on resume. I ask only
once, so a vague answer can't cause a loop.

## What testing taught me
Runs finished without errors and were still wrong:
- A "senior" search counted every level.
- A request for Austin also searched all of Texas.
- A widened search read as if every job was in the requested city.

I fixed these in code where possible, instead of trusting a prompt.

## Where it still falls short
- Short Adzuna descriptions mean skills are undercounted.
- Confidence uses counts, not share, so a rare skill can show as High.
- Widened searches mix locations in the salary figures.
- It sees job demand, not candidate supply, so the outlook is a judgement.
- Free-tier limits slow large searches.
- A paused run is lost if the app restarts.

## What's next
1. Base confidence on count and share.
2. Keep the requested city's pay separate from the wider search.
3. Let the user approve the search plan.
4. Add a second jobs source and saved preferences.

Kaleem M
