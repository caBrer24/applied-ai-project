# PawPal+

## Base project

This builds on **PawPal+**, originally developed across Modules 1–3 as a Streamlit app for pet
owners to plan daily care tasks. The original project modeled `Owner`, `Pet`, `Task`, and
`Scheduler` classes (designed from a UML diagram first, then implemented in Python) and could
add pets and tasks, sort and filter a day's schedule, auto-schedule recurring tasks, and flag
time conflicts for a given pet.

## Title and summary

**PawPal+ AI Scheduling Advisor** adds a Retrieval-Augmented Generation feature on top of that
foundation: a button that looks at a pet's actual free time today and the local weather, then asks
Gemini to propose one activity to fill the gap — e.g. *"You're free from 3–5pm and it's clear
outside — Buddy hasn't had a walk today, want to schedule one?"* It matters because it turns a
passive schedule tracker into something that proactively notices unused time and grounds its
suggestion in the owner's real data, rather than generic advice.

## Architecture overview

Two Mermaid diagrams live in [`diagrams/`](diagrams/):

- [`system_architecture.mmd`](diagrams/system_architecture.mmd) — the AI feature's data flow:
  a **retriever** (`Scheduler.get_free_slots` + `WeatherClient`) builds a context bundle, an
  **agent** (`AIAdvisor` calling Gemini in JSON mode) generates a suggestion, an **evaluator**
  (a free-slot-fit check plus `Scheduler.get_conflicts`) validates it and retries on failure
  (max 3 attempts), a **human** reviews and confirms before anything is saved, and an automated
  **tester** (pytest, fully mocked) validates the retriever/agent/evaluator offline.
- [`uml_final.mmd`](diagrams/uml_final.mmd) — the underlying data model (`Owner`, `Pet`, `Task`,
  `Scheduler` and their relationships), unchanged by the AI feature.

At a glance, the AI request path is:

```
Owner clicks "Get AI Suggestion"
        │
        ├─► Scheduler.get_free_slots(pet, date)  ─┐
        │                                          ├─► context bundle ─► AIAdvisor.suggest() [Gemini]
        └─► WeatherClient.get_forecast_by_coords() ┘                              │
                                                                                    ▼
                                                          fits a free slot? ──no──► re-prompt (≤3x)
                                                                │yes                    │
                                                                ▼                       │
                                                    conflicts with a task? ──yes────────┘
                                                                │no
                                                                ▼
                                                    suggestion card shown to owner
                                                                │
                                          owner clicks "Add to schedule" ─► Scheduler.add_task()
```

## Setup instructions

```bash
python -m venv venv
source venv/Scripts/activate   # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

To use the AI Suggestion feature, copy `.env.example` to `.env` and fill in your own Gemini API key:

```bash
cp .env.example .env
```

```
API_KEY=your-gemini-api-key-here
GEMINI_MODEL=gemini-flash-latest
```

`.env` is loaded automatically via `python-dotenv` when `app.py` starts. Without a key set, the AI
Suggestion section stays visible but shows "Couldn't reach the AI advisor right now" instead of
crashing the app.

Run the app:

```bash
streamlit run app.py
```

Run the tests:

```bash
python -m pytest -v
```

For a terminal-only demo of the core scheduling logic (no AI), run `python main.py`.

## Core scheduling features

| Feature | Method(s) | Notes |
|---------|-----------|-------|
| Sorting | `Scheduler.sort_by_time(tasks)` | Ascending by `scheduled_at`; used by `get_todays_schedule` |
| Filtering | `Scheduler.filter_tasks(tasks, pet_id, status)` | By pet ID, completion status, or both |
| Conflict detection | `Scheduler.get_conflicts(tasks)` | Flags overlapping time windows for the same pet; `add_task` returns a warning string |
| Recurring tasks | `Scheduler.mark_task_complete(task_id)` | DAILY/WEEKLY tasks auto-schedule their next occurrence via `timedelta` |
| Multi-owner pets | `Owner`/`Pet` `*..*` | A pet can have multiple owners; tasks with no `owner_id` are shared events |

## AI Suggestion feature

**Retrieval.** `Scheduler.get_free_slots(pet_id, date)` computes the gaps between a pet's existing
tasks and a configurable active-hours window (7am–9pm by default), clipping tasks that start
before or end after the window and excluding zero-length back-to-back gaps.
`WeatherClient.search_cities(query)` wraps Open-Meteo's geocoding endpoint so the owner can search
for their city and pick the right match from a dropdown (e.g. "Houston" → "Houston, Texas, United
States"). Once a city is chosen, `WeatherClient.get_forecast_by_coords(lat, lon, date)` pulls a
same-day forecast (condition, high, low) from Open-Meteo — no API key required — caching each
coordinate/date pair in memory. The real numbers are shown directly in the UI (a "Weather
location" section with condition/high/low, echoed again on the suggestion card) rather than only
folded into the AI's prose.

**Generation.** `AIAdvisor` sends the free slots, today's tasks, and the weather as grounding
context to Gemini (`gemini-flash-latest`, read from `GEMINI_MODEL` so it can be swapped without a
code change) in JSON mode, constrained to a fixed schema (`pet_id`, `activity`, `start_time`,
`duration_minutes`, `reason`) so the UI can render a card directly instead of parsing prose.

**Agentic self-check.** Before showing a suggestion, `AIAdvisor.suggest_with_self_check()` checks
it actually fits inside a real free window and runs it through the same `Scheduler.get_conflicts()`
logic used for manually-added tasks, as if it were about to be added. If either check fails, it
re-prompts Gemini with the specific problem, up to 3 attempts. If no clean suggestion is found, the
UI says "No ideal slot found today" instead of looping forever or showing a broken suggestion.

**Human in the loop.** The AI never writes to the schedule directly. A suggestion only becomes a
real task when the owner clicks "Add to schedule," which calls the same `Scheduler.add_task()`
used everywhere else in the app.

## Sample interactions

These are real, logged outputs from `AIAdvisor.suggest_with_self_check()` against the live Gemini
and Open-Meteo APIs (not fabricated) — captured while exercising the edge cases below.

**1. Free afternoon, no walk logged, real weather**

Input: Buddy (dog) has one task today — a 30-min bath at 09:00. City: Houston, TX (Overcast,
80–97°F).

```json
{
  "pet_id": 1,
  "activity": "walk",
  "start_time": "07:30",
  "duration_minutes": 45,
  "reason": "A morning walk at 07:30 fits nicely in the 07:00 to 09:00 free window before Buddy's scheduled bath at 09:00 and takes advantage of cooler morning temperatures."
}
```

**2. Fully booked day**

Input: Buddy has a single task spanning the entire active-hours window (07:00–21:00).

```
suggestion = None
```

`get_free_slots()` returns `[]`, so `suggest_with_self_check()` short-circuits and returns `None`
without even calling Gemini. The UI shows "No ideal slot found today."

**3. Weather API unreachable**

Input: city search for a nonexistent place returns no geocoding match, so
`WeatherClient.get_forecast()` returns `None`. Buddy's schedule is otherwise open.

```json
{
  "pet_id": 1,
  "activity": "walk",
  "start_time": "08:00",
  "duration_minutes": 45,
  "reason": "Buddy has a completely open schedule today, so an 08:00 morning walk fits easily within his 07:00-21:00 free window."
}
```

The advisor falls back to schedule-only reasoning instead of crashing when weather is unavailable.

## Design decisions

- **Open-Meteo over a keyed weather API** — no signup/API key needed, generous free tier, good fit
  for a student project with no billing setup.
- **City search + dropdown instead of raw lat/lon** — Open-Meteo's geocoding endpoint lets the
  owner type a city name and pick the right match, which is far more usable than asking for
  coordinates.
- **JSON-mode structured output** — a fixed schema (`activity`, `start_time`, `duration_minutes`,
  `reason`) lets the UI render a card directly, instead of parsing freeform prose.
- **Self-check before showing a suggestion** — checking fit-in-free-slot and conflicts up front,
  and retrying with the specific failure explained, catches bad suggestions before the owner ever
  sees them, rather than trusting the model's first answer.
- **Human confirmation before adding a suggestion** — keeps a person in the loop for anything that
  changes the schedule; the AI proposes, it never commits.
- **In-memory caching, keyed by coordinates/date** — mirrors how the rest of the app's state lives
  in `st.session_state` for the lifetime of the Streamlit session; no extra persistence layer was
  needed.

## Testing summary

38 tests pass (`pytest`), covering the original scheduling logic plus the new AI feature. All
Gemini and Open-Meteo calls are mocked in the test suite — no live network calls happen during
`pytest`.

| Category | Coverage |
|---|---|
| `get_free_slots` | No tasks (whole window free), fully booked (empty list), back-to-back tasks (no false gap), tasks clipped to the active-hours window |
| Self-check loop | Conflict-free suggestion passes on the first try; a conflicting suggestion triggers exactly one re-prompt and resolves; the loop terminates with "no slot found" after max retries instead of hanging |
| `WeatherClient` | City search returns formatted candidates; forecast lookups are cached by coordinate+date; unknown city and network failures both return `None` gracefully |
| `AIAdvisor` | Not configured without an API key; a raw Gemini `APIError` is caught and returns `None` instead of crashing |

**What worked:** the core scheduling logic (sorting, conflicts, recurrence, filtering) needed no
changes to support the AI feature — `get_free_slots` and the self-check loop could reuse
`sort_by_time` and `get_conflicts` as-is.

**What didn't work at first, and what that taught me:** running the feature against the *real*
APIs (not just mocks) surfaced three bugs the mocked tests alone had missed:
1. The pinned Gemini model (`gemini-2.5-flash`) had been deprecated for new API keys — switched to
   the `gemini-flash-latest` alias so it can't silently go stale again.
2. A fully-booked day could still get a suggestion crammed at the exact boundary of an existing
   task, because conflict-checking alone doesn't verify the suggestion falls inside an actual free
   window — added an explicit "fits a free slot" check.
3. A transient Gemini `503` crashed the app with a raw traceback instead of the calm fallback
   message the UI promises — broadened the exception handling to catch `genai.errors.APIError`.

The lesson: mocked tests prove the *logic* is right, but only a live run proves the *integration*
is right — model names expire, and real APIs fail in ways a mock won't unless you think to mock
that specific failure.

## Reflection

The graded reflection (system design tradeoffs, AI collaboration, and what I'd change next) is in
[`model_card.md`](model_card.md), not here. Briefly: building the AI layer reinforced that
grounding matters more than model choice — the retrieval + self-check loop caught real correctness
bugs during live testing that a plain, ungrounded LLM call would have gotten wrong silently.
