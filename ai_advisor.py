import json
import os
from dataclasses import dataclass
from datetime import date, datetime, time as time_cls, timedelta
from typing import Optional

from google import genai
from google.genai import errors as genai_errors, types

from pawpal_system import (
    ActivityType, Pet, Scheduler, Task, TaskFrequency, TaskKind, TaskPriority, TaskStatus,
)

SUGGESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "pet_id": {"type": "integer"},
        "activity": {"type": "string", "enum": [a.value for a in ActivityType]},
        "start_time": {"type": "string", "description": "24-hour HH:MM"},
        "duration_minutes": {"type": "integer"},
        "reason": {"type": "string"},
    },
    "required": ["pet_id", "activity", "start_time", "duration_minutes", "reason"],
}

MAX_RETRIES = 3


@dataclass
class Suggestion:
    pet_id: int
    activity: str
    start_time: str
    duration_minutes: int
    reason: str


class AIAdvisor:
    """Wraps the Gemini API to turn a schedule + weather context into a structured activity suggestion."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or os.environ.get("API_KEY")
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
        self._client = genai.Client(api_key=self.api_key) if self.api_key else None

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def suggest(
        self,
        pet: Pet,
        free_slots: list[tuple[datetime, datetime]],
        existing_tasks: list[Task],
        weather: Optional[dict] = None,
        conflict_note: Optional[str] = None,
    ) -> Optional[Suggestion]:
        """Ask Gemini for one structured activity suggestion, or None if unavailable/unparseable."""
        if self._client is None:
            return None
        prompt = self._build_prompt(pet, free_slots, existing_tasks, weather, conflict_note)
        try:
            raw = self._call_gemini(prompt)
            data = json.loads(raw)
            return Suggestion(**data)
        except (json.JSONDecodeError, TypeError, KeyError, genai_errors.APIError, ConnectionError):
            return None

    def _call_gemini(self, prompt: str) -> str:
        response = self._client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=SUGGESTION_SCHEMA,
            ),
        )
        return response.text

    def _build_prompt(self, pet, free_slots, existing_tasks, weather, conflict_note) -> str:
        slots_text = "\n".join(
            f"  - {s.strftime('%H:%M')} to {e.strftime('%H:%M')}" for s, e in free_slots
        ) or "  (none)"
        tasks_text = "\n".join(
            f"  - {t.scheduled_at.strftime('%H:%M')} {t.activity.value} ({t.duration_minutes} min)"
            for t in existing_tasks
        ) or "  (none logged today)"
        weather_text = (
            f"{weather['condition']}, {weather['temp_min']}-{weather['temp_max']} degrees"
            if weather else "unavailable"
        )

        prompt = (
            f"You are a pet care scheduling assistant. Suggest ONE activity for the pet below to fill "
            f"open time today.\n\n"
            f"Pet: {pet.name}, a {pet.age}-year-old {pet.breed} {pet.species} (pet_id={pet.id}).\n"
            f"Free time windows today:\n{slots_text}\n"
            f"Tasks already scheduled today:\n{tasks_text}\n"
            f"Weather: {weather_text}\n\n"
            f"Pick an activity that fits inside one of the free windows and hasn't already been done "
            f"today. Respond with pet_id={pet.id}, an activity, a start_time (HH:MM, 24-hour) that "
            f"falls within a free window, a duration_minutes, and a short reason referencing the "
            f"schedule and/or weather."
        )
        if conflict_note:
            prompt += f"\n\nYour previous suggestion didn't work: {conflict_note}"
        return prompt

    def suggest_with_self_check(
        self,
        scheduler: Scheduler,
        pet: Pet,
        for_date: date,
        weather: Optional[dict] = None,
        day_start: str = "07:00",
        day_end: str = "21:00",
        max_retries: int = MAX_RETRIES,
    ) -> Optional[Suggestion]:
        """Get a suggestion and self-check it against Scheduler.get_conflicts, retrying on conflict."""
        existing_tasks = [
            t for t in scheduler.get_tasks_for_pet(pet.id) if t.scheduled_at.date() == for_date
        ]
        conflict_note = None

        for _ in range(max_retries):
            free_slots = scheduler.get_free_slots(pet.id, for_date, day_start, day_end)
            if not free_slots:
                return None

            suggestion = self.suggest(pet, free_slots, existing_tasks, weather, conflict_note)
            if suggestion is None:
                return None

            candidate = self._to_candidate_task(suggestion, pet.id, for_date)
            if not self._fits_a_free_slot(candidate, free_slots):
                conflict_note = (
                    f"the {suggestion.activity} at {suggestion.start_time} for "
                    f"{suggestion.duration_minutes} minutes does not fit entirely inside one of the "
                    f"free windows listed above — choose a start_time and duration that do."
                )
                continue

            if not scheduler.would_conflict(candidate):
                return suggestion

            conflict_note = (
                f"the {suggestion.activity} at {suggestion.start_time} conflicts with an existing "
                f"task for this pet — choose a different slot from the free windows above."
            )

        return None

    @staticmethod
    def _fits_a_free_slot(candidate: Task, free_slots: list[tuple[datetime, datetime]]) -> bool:
        candidate_end = candidate.scheduled_at + timedelta(minutes=candidate.duration_minutes)
        return any(
            slot_start <= candidate.scheduled_at and candidate_end <= slot_end
            for slot_start, slot_end in free_slots
        )

        return None

    @staticmethod
    def _to_candidate_task(suggestion: Suggestion, pet_id: int, for_date: date) -> Task:
        hour, minute = (int(p) for p in suggestion.start_time.split(":"))
        return Task(
            id=-1,
            pet_id=pet_id,
            task_kind=TaskKind.PERSONAL,
            activity=ActivityType(suggestion.activity),
            priority=TaskPriority.MEDIUM,
            duration_minutes=suggestion.duration_minutes,
            status=TaskStatus.PENDING,
            scheduled_at=datetime.combine(for_date, time_cls(hour, minute)),
            description=suggestion.reason,
            frequency=TaskFrequency.ONCE,
        )
