# PawPal+ — AI Scheduling Advisor: Implementation Spec for Claude Code

## 0. Read This First (for Claude Code)

This spec was written from the project's `README.md` and `reflection.md`, **not** from the actual
source files (`pet.py`, `task.py`, `scheduler.py`, `app.py`, `main.py`). Before making any changes:

1. Read the real `Pet`, `Task`, and `Scheduler` classes to confirm actual method names/signatures —
   the ones referenced below (`sort_by_time`, `get_conflicts`, `filter_tasks`, `add_task`,
   `mark_task_complete`) are taken from the README's documentation and may not match exactly.
2. Confirm how app state currently persists between Streamlit reruns (in-memory `session_state`,
   a file, or a database). This determines whether the new `AIAdvisor` needs its own state handling.
3. Confirm the "active hours" window to use when computing free time (default assumption below: 7am–9pm).
4. Ask the project owner (Carlos) to clarify any of the above rather than guessing silently.

---

## 1. Goal

Add an AI feature that looks at a pet owner's existing schedule and today's weather, then proactively
suggests an activity to fill open time — e.g. *"You're free from 3–5pm and it's clear outside — Buddy
hasn't had a walk today, want to schedule one?"*

This satisfies the course rubric's **Retrieval-Augmented Generation** requirement: the AI must
actively use retrieved data to shape its response, not just print computed data next to a canned
answer. It also adds a light **Agentic Workflow** element (propose → check own work → refine), which
strengthens the submission since only one AI feature is required but combining two is allowed.

---

## 2. New Components

### 2.1 `Scheduler.get_free_slots(pet_id, date, day_start="07:00", day_end="21:00")`
- Pulls all tasks for `pet_id` on `date` (reuse existing filtering/sorting logic).
- Walks the sorted task list and returns the gaps between `day_start`, each task's window, and `day_end`.
- Edge cases to handle: no tasks that day (whole window is free), fully booked day (empty list),
  back-to-back tasks (zero-length gaps excluded), tasks that start before `day_start` or end after
  `day_end` (clip to window).

### 2.2 `WeatherClient`
- Wraps a call to **Open-Meteo** (`https://api.open-meteo.com/v1/forecast`) — no API key required,
  generous free tier, good fit for a course project.
- Takes lat/lon (owner can enter their city once, or hardcode for now) and a date; returns a simple
  summary: condition (clear/rain/etc.), temp range.
- Cache the day's result in memory/session so repeated suggestion requests don't re-hit the API.
- On failure (network error, bad response), fail gracefully — return `None` and let the advisor prompt
  proceed without weather context rather than crashing the app.

### 2.3 `AIAdvisor`
- Wraps the Gemini API call. Holds the API key from an environment variable (`GEMINI_API_KEY`),
  never hardcoded, never committed.
- Input: pet info, free slots (from 2.1), today's existing tasks, weather summary (from 2.2, optional).
- Output: ask Gemini to respond in **JSON mode** (structured output) with fields like:
  ```json
  {
    "pet_id": "...",
    "activity": "walk",
    "start_time": "15:00",
    "duration_minutes": 60,
    "reason": "Clear skies, no walk logged today, and you're free until 5pm."
  }
  ```
  Structured JSON output (rather than freeform text) is what lets the UI reliably render this as a
  card instead of parsing prose.
- Model suggestion: a lightweight Gemini Flash-tier model — cheap/fast, good enough for this task, and
  supports JSON response mode. Confirm the current recommended model name in Google's docs at
  implementation time, since these are versioned and change over time.

### 2.4 Self-check loop (the agentic piece)
- After `AIAdvisor` returns a suggestion, run it through the existing conflict-detection logic
  (`Scheduler.get_conflicts()` or equivalent) as if it were about to be added.
- If it conflicts, re-prompt Gemini once or twice with the conflict info included, asking for an
  alternative slot from the remaining free time.
- Cap retries at 2–3. If no conflict-free suggestion is found, show "No ideal slot found today"
  rather than looping indefinitely or silently returning a broken suggestion.

---

## 3. Data Flow

```
Streamlit UI ("Get Suggestion" button)
        |
        v
Scheduler.get_free_slots(pet, date)  --------\
        |                                     |
        v                                     v
WeatherClient.get_forecast(date)   -->  context bundle
        |                                     |
        v                                     v
                              AIAdvisor.suggest(context)
                                        |
                                        v
                         Scheduler.get_conflicts(suggestion)?
                              |                  |
                          no conflict       conflict found
                              |                  |
                              v                  v
                     show suggestion    re-prompt AIAdvisor (max 2-3x)
                        card in UI               |
                              |<-----------------/
                              v
                  user clicks "Add" -> Scheduler.add_task(...)
```

---

## 4. Mermaid Diagram (for rubric submission as `diagram.mmd`)

```mermaid
flowchart TD
    UI[Streamlit UI: Get Suggestion button]
    FS[Scheduler.get_free_slots]
    WC[WeatherClient: Open-Meteo]
    CTX[Context bundle: free slots + tasks + weather]
    AI[AIAdvisor: Gemini API, JSON mode]
    CHK[Scheduler.get_conflicts self-check]
    CARD[Suggestion card in UI]
    ADD[Scheduler.add_task on user confirm]

    UI --> FS
    UI --> WC
    FS --> CTX
    WC --> CTX
    CTX --> AI
    AI --> CHK
    CHK -- conflict found, retry <= 3 --> AI
    CHK -- no conflict --> CARD
    CARD --> ADD
    ADD -- human confirms before task is created --> UI
```

---

## 5. UI Changes (`app.py`)

- Add a "Get AI Suggestion" button (per-pet or global).
- Show a loading spinner while the Gemini/weather calls are in flight.
- Render the returned suggestion as a card matching the existing task-card style, with an "Add to
  schedule" button that calls the real `add_task()` — the AI never writes to the schedule directly;
  the human confirms first.
- Handle API failures visibly but calmly: a small inline message ("Couldn't reach the AI advisor right
  now"), not a crash or stack trace.

---

## 6. Testing Additions (for rubric section 4: Reliability and Evaluation)

- **Mock all external calls** (Gemini, Open-Meteo) in the test suite — no live API calls in `pytest`.
- Unit tests for `get_free_slots`:
  - No tasks scheduled → entire window returned as free.
  - Fully booked day → empty list.
  - Back-to-back tasks → no false gap reported.
  - Task partially outside the active-hours window → clipped correctly.
- Tests for the self-check loop:
  - Conflict-free suggestion passes through on first try.
  - Conflicting suggestion triggers exactly one re-prompt (mocked) and resolves.
  - Loop terminates and returns "no slot found" after max retries, never hangs.
- A small human-evaluation table (per rubric) logging a handful of real suggestion outputs you
  reviewed manually, e.g.:

  | Test Input | Evaluation Criteria | Result |
  |---|---|---|
  | Free afternoon, no walk logged, clear weather | Suggests a walk in the free window | Pass |
  | Fully booked day | Returns "no slot found" instead of a bad suggestion | Pass |
  | Weather API unreachable | Falls back to schedule-only suggestion, doesn't crash | Pass |

---

## 7. Environment / Setup Additions

- Add `GEMINI_API_KEY` to `.env.example` (placeholder only) and `README.md` setup steps.
- Add the Gemini Python SDK and any HTTP client needed for Open-Meteo to `requirements.txt`.
- Note in `README.md`'s Design Decisions section *why* Open-Meteo was chosen (no key required, good
  fit for a student project) and why suggestions require human confirmation before being added
  (keeps the human in the loop per rubric section 2).

---

## 8. Open Questions to Resolve Before/During Implementation

- Confirm real method/class names in the actual source before wiring anything up (see Section 0).
- Confirm state persistence approach — affects whether weather/suggestion caching needs extra plumbing.
- Confirm default "active hours" window (7am–9pm assumed here) — Carlos should set this per his
  actual use case.
- Decide whether the self-check/retry loop (Section 2.4) is in scope for this pass, or whether a
  simpler "suggest only, no self-check" version should ship first with the loop added later.
