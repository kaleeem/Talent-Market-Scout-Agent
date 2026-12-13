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

## How it works

```mermaid
flowchart TD
    A[intake] -->|unclear| B[ask_user]
    B --> A
    A -->|clear| C[fetch]
    A -->|no role given| G[write_brief]
    C --> D[filter_jobs]
    D -->|under 30, retries left| C
    D -->|batches of 50| E[analyse_batch]
    D -->|nothing relevant| G
    E --> G
```

- The model reads the request, picks search terms, filters titles, extracts
  skills and writes the summary.
- Python handles counting, salary figures, confidence levels and retry limits.
- Searches return up to 250 postings each, with duplicates removed.
- Under 30 relevant postings, the search is broadened up to two times.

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
