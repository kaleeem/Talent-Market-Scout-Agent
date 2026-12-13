# Talent Market Scout: write-up

## Architecture

I wanted each step to do one job, so I could see where things went wrong.

`intake → ask_user (if needed) → fetch → filter_jobs → analyse_batch → write_brief`

The state is a typed dictionary that moves through the graph. It holds the request details, the user's answers, fetched and relevant jobs, searches tried, retry count, errors and the final brief.

My main rule was that **the model reads and Python counts**. Gemini understands the request, picks search terms, filters titles, extracts skills and writes the summary. Counts, salary figures, confidence levels and retry limits are plain code, so numbers can be traced to postings.

Routing happens in the graph. Unclear requests go to the user. Fewer than 30 relevant jobs triggers a broader search, up to two times. Skill extraction runs in parallel batches of 50.

## Human-in-the-loop

If the role or location is unclear, `ask_user` calls `interrupt()`. The checkpointer saves the state, and `Command(resume=...)` continues the same thread with the answer.

The node does nothing except ask, because it runs again from the start on resume. I ask only once, so a vague answer can't trap the user in a loop. I also added a code check for generic titles like "Engineer", after the model sometimes treated them as clear.

## Where it falls short

- Adzuna only gives short descriptions, so skill counts are much lower than reality.
- Confidence uses raw counts. A skill in 30 of 400 jobs shows as High, though that's under 8%.
- A broadened search can bring in other cities, which affects the salary band.
- Hybrid and remote are simple keyword matches.
- The free Gemini tier is slow and has a daily limit.
- If the summary call fails, the outlook still says Competitive, marked "Not assessed". It shouldn't pick one at all.
- The outlook is a judgement from postings only. I have no data on how many candidates exist.

Testing taught me the most. A run could finish without errors and still be wrong: a "senior" search once counted every level, and a request for Austin also searched all of Texas.

## What I'd do next

1. Add tests for routing, salary maths and confidence levels.
2. Base confidence on both count and share of postings.
3. Keep the requested city's figures separate from the wider search.
4. Fetch from a second source with fuller descriptions.
5. Save state in a database and remember preferences such as currency.

Kaleem M
