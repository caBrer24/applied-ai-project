import json
from datetime import datetime, timedelta

from google.genai import errors as genai_errors

from ai_advisor import AIAdvisor
from pawpal_system import (
    Owner, Pet, Task, Scheduler,
    ActivityType, TaskKind, TaskPriority, TaskStatus, TaskFrequency,
)

TODAY = datetime.now().date()


def make_task(task_id, hour, minute=0, duration_minutes=30, pet_id=1):
    return Task(
        id=task_id, pet_id=pet_id, owner_id=1,
        task_kind=TaskKind.PERSONAL, activity=ActivityType.WALK,
        priority=TaskPriority.MEDIUM, duration_minutes=duration_minutes,
        status=TaskStatus.PENDING,
        scheduled_at=datetime.combine(TODAY, datetime.min.time()) + timedelta(hours=hour, minutes=minute),
        description="Test task", frequency=TaskFrequency.ONCE,
    )


def make_scheduler():
    scheduler = Scheduler()
    owner = Owner(id=1, name="Test Owner")
    pet = Pet(id=1, name="Buddy", breed="Lab", age=2, species="dog")
    scheduler.add_owner(owner)
    scheduler.add_pet(pet, owner_id=1)
    return scheduler, owner, pet


def suggestion_json(start_time, activity="walk", duration_minutes=30, reason="Nice weather"):
    return json.dumps({
        "pet_id": 1,
        "activity": activity,
        "start_time": start_time,
        "duration_minutes": duration_minutes,
        "reason": reason,
    })


def make_advisor():
    # Fake key so is_configured is True; _call_gemini is monkeypatched per-test so no network call happens.
    return AIAdvisor(api_key="test-key", model="gemini-flash-latest")


def test_not_configured_without_api_key():
    advisor = AIAdvisor(api_key=None)
    assert advisor.is_configured is False
    assert advisor.suggest(Pet(id=1, name="Buddy", breed="Lab", age=2, species="dog"), [], []) is None


def test_conflict_free_suggestion_passes_on_first_try():
    scheduler, owner, pet = make_scheduler()
    advisor = make_advisor()
    advisor._call_gemini = lambda prompt: suggestion_json("15:00")

    suggestion = advisor.suggest_with_self_check(scheduler, pet, TODAY)
    assert suggestion is not None
    assert suggestion.start_time == "15:00"


def test_conflicting_suggestion_triggers_one_reprompt_and_resolves():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=15, duration_minutes=60))  # 15:00-16:00 booked

    calls = []

    def fake_call(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return suggestion_json("15:00")  # conflicts
        return suggestion_json("17:00")  # clear

    advisor = make_advisor()
    advisor._call_gemini = fake_call

    suggestion = advisor.suggest_with_self_check(scheduler, pet, TODAY)
    assert suggestion is not None
    assert suggestion.start_time == "17:00"
    assert len(calls) == 2
    assert "free window" in calls[1].lower()


def test_gemini_api_error_fails_gracefully_instead_of_crashing():
    scheduler, owner, pet = make_scheduler()
    advisor = make_advisor()

    def raise_server_error(prompt):
        raise genai_errors.ServerError(503, {"error": {"message": "model overloaded"}})

    advisor._call_gemini = raise_server_error

    suggestion = advisor.suggest_with_self_check(scheduler, pet, TODAY)
    assert suggestion is None


def test_fully_booked_day_returns_none_without_calling_gemini():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=7, duration_minutes=14 * 60))  # 07:00-21:00, whole window

    calls = []
    advisor = make_advisor()
    advisor._call_gemini = lambda prompt: calls.append(prompt) or suggestion_json("15:00")

    suggestion = advisor.suggest_with_self_check(scheduler, pet, TODAY)
    assert suggestion is None
    assert calls == []  # no free slots at all, so Gemini is never even called


def test_suggestion_outside_any_free_slot_is_rejected_and_retried():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=15, duration_minutes=60))  # 15:00-16:00 booked

    calls = []

    def fake_call(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return suggestion_json("15:00")  # 15:00-15:30 doesn't fit any free window
        return suggestion_json("10:00")  # fits the 07:00-15:00 free window

    advisor = make_advisor()
    advisor._call_gemini = fake_call

    suggestion = advisor.suggest_with_self_check(scheduler, pet, TODAY)
    assert suggestion is not None
    assert suggestion.start_time == "10:00"
    assert len(calls) == 2
    assert "does not fit" in calls[1].lower()


def test_loop_terminates_with_no_slot_after_max_retries():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=15, duration_minutes=60))

    calls = []

    def always_conflicting(prompt):
        calls.append(prompt)
        return suggestion_json("15:00")  # always conflicts

    advisor = make_advisor()
    advisor._call_gemini = always_conflicting

    suggestion = advisor.suggest_with_self_check(scheduler, pet, TODAY, max_retries=3)
    assert suggestion is None
    assert len(calls) == 3
