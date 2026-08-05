from datetime import datetime, timedelta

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


def test_no_tasks_returns_whole_window():
    scheduler, owner, pet = make_scheduler()
    slots = scheduler.get_free_slots(pet.id, TODAY)
    assert len(slots) == 1
    start, end = slots[0]
    assert start.time().isoformat("minutes") == "07:00"
    assert end.time().isoformat("minutes") == "21:00"


def test_fully_booked_day_returns_empty_list():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=7, duration_minutes=14 * 60))
    slots = scheduler.get_free_slots(pet.id, TODAY)
    assert slots == []


def test_back_to_back_tasks_report_no_false_gap():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=9, duration_minutes=60))
    scheduler.add_task(make_task(2, hour=10, duration_minutes=60))
    slots = scheduler.get_free_slots(pet.id, TODAY)
    # Free before 9am and after 11am, but nothing between the two tasks.
    assert len(slots) == 2
    assert slots[0][1].time().isoformat("minutes") == "09:00"
    assert slots[1][0].time().isoformat("minutes") == "11:00"


def test_task_outside_window_is_clipped():
    scheduler, owner, pet = make_scheduler()
    # Starts before day_start (07:00) and runs past it.
    scheduler.add_task(make_task(1, hour=6, minute=30, duration_minutes=90))
    slots = scheduler.get_free_slots(pet.id, TODAY)
    assert len(slots) == 1
    start, _ = slots[0]
    assert start.time().isoformat("minutes") == "08:00"


def test_gap_between_two_tasks():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=9, duration_minutes=30))
    scheduler.add_task(make_task(2, hour=15, duration_minutes=30))
    slots = scheduler.get_free_slots(pet.id, TODAY)
    # Free before 9am, between the two tasks, and after 3:30pm.
    assert len(slots) == 3
    gap = slots[1]
    assert gap[0].time().isoformat("minutes") == "09:30"
    assert gap[1].time().isoformat("minutes") == "15:00"


def test_would_conflict_true_for_overlapping_candidate():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=9, duration_minutes=60))
    candidate = make_task(999, hour=9, minute=30, duration_minutes=30)
    assert scheduler.would_conflict(candidate) is True


def test_would_conflict_false_for_free_slot():
    scheduler, owner, pet = make_scheduler()
    scheduler.add_task(make_task(1, hour=9, duration_minutes=60))
    candidate = make_task(999, hour=15, duration_minutes=30)
    assert scheduler.would_conflict(candidate) is False
