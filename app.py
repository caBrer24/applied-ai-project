import streamlit as st
from datetime import datetime, time

from dotenv import load_dotenv

from pawpal_system import (
    Owner, Pet, Task, Scheduler,
    ActivityType, TaskKind, TaskPriority, TaskStatus, TaskFrequency,
)
from weather_client import WeatherClient
from ai_advisor import AIAdvisor

load_dotenv()

st.set_page_config(page_title="PawPal+", page_icon="🐾", layout="centered")
st.title("🐾 PawPal+")

# ---------------------------------------------------------------------------
# Session state bootstrap
# Streamlit re-runs this file top-to-bottom on every interaction.
# Storing objects in st.session_state keeps them alive across re-runs.
# ---------------------------------------------------------------------------
if "scheduler" not in st.session_state:
    st.session_state.scheduler = Scheduler()

if "owner" not in st.session_state:
    st.session_state.owner = None

if "_ids" not in st.session_state:
    st.session_state._ids = {"pet": 1, "task": 1}

scheduler: Scheduler = st.session_state.scheduler

# ---------------------------------------------------------------------------
# Owner setup
# ---------------------------------------------------------------------------
st.subheader("Owner")
owner_name = st.text_input("Your name", value=st.session_state.owner.name if st.session_state.owner else "")

if st.button("Set Owner"):
    if owner_name.strip():
        if st.session_state.owner is None:
            owner = Owner(id=1, name=owner_name.strip())
            st.session_state.owner = owner
            scheduler.add_owner(owner)
        else:
            # Update name in place without resetting pets/tasks
            st.session_state.owner.name = owner_name.strip()
        st.success(f"Welcome, {st.session_state.owner.name}!")
    else:
        st.warning("Please enter a name before continuing.")

owner: Owner | None = st.session_state.owner

# Everything below requires an owner to be set first
if not owner:
    st.info("Set your name above to get started.")
    st.stop()

st.divider()

# ---------------------------------------------------------------------------
# Pets
# ---------------------------------------------------------------------------
st.subheader("My Pets")

with st.form("add_pet_form", clear_on_submit=True):
    col1, col2 = st.columns(2)
    with col1:
        pet_name  = st.text_input("Pet name")
        breed     = st.text_input("Breed")
    with col2:
        species   = st.selectbox("Species", ["dog", "cat", "other"])
        age       = st.number_input("Age", min_value=0, max_value=30, value=1)
    add_pet = st.form_submit_button("Add Pet")

if add_pet:
    if pet_name.strip():
        pet_id  = st.session_state._ids["pet"]
        new_pet = Pet(id=pet_id, name=pet_name.strip(), breed=breed, age=age, species=species)
        scheduler.add_pet(new_pet, owner_id=owner.id)
        st.session_state._ids["pet"] += 1
        st.success(f"{pet_name} added!")
    else:
        st.warning("Pet name cannot be empty.")

if owner.pet_ids:
    pets = [scheduler.pets[pid] for pid in owner.pet_ids]
    st.table([
        {"Name": p.name, "Species": p.species, "Breed": p.breed, "Age": p.age}
        for p in pets
    ])
else:
    st.info("No pets yet. Add one above.")

st.divider()

# ---------------------------------------------------------------------------
# Schedule a Task  (only shown once at least one pet exists)
# ---------------------------------------------------------------------------
if not owner.pet_ids:
    st.stop()

st.subheader("Schedule a Task")

pets        = [scheduler.pets[pid] for pid in owner.pet_ids]
pet_options = {p.name: p.id for p in pets}

with st.form("add_task_form", clear_on_submit=True):
    col1, col2 = st.columns(2)
    with col1:
        selected_pet    = st.selectbox("Pet", list(pet_options.keys()))
        activity        = st.selectbox("Activity",  [a.value for a in ActivityType])
        description     = st.text_input("Description")
        task_kind_val   = st.selectbox("Task type", [k.value for k in TaskKind])
    with col2:
        priority_val    = st.selectbox("Priority",  [p.value for p in TaskPriority], index=1)
        duration        = st.number_input("Duration (minutes)", min_value=1, max_value=300, value=30)
        frequency_val   = st.selectbox("Frequency", [f.value for f in TaskFrequency])
        scheduled_time  = st.time_input("Scheduled time", value=time(9, 0))
    add_task = st.form_submit_button("Add Task")

if add_task:
    scheduled_at     = datetime.combine(datetime.now().date(), scheduled_time)
    owner_id_for_task = None if task_kind_val == TaskKind.EVENT.value else owner.id
    task_id          = st.session_state._ids["task"]

    new_task = Task(
        id               = task_id,
        pet_id           = pet_options[selected_pet],
        task_kind        = TaskKind(task_kind_val),
        activity         = ActivityType(activity),
        priority         = TaskPriority(priority_val),
        duration_minutes = int(duration),
        status           = TaskStatus.PENDING,
        scheduled_at     = scheduled_at,
        description      = description,
        frequency        = TaskFrequency(frequency_val),
        owner_id         = owner_id_for_task,
    )
    conflict_warning = scheduler.add_task(new_task)
    st.session_state._ids["task"] += 1
    if conflict_warning:
        st.warning(conflict_warning)
    else:
        st.success(f"Task scheduled for {selected_pet} at {scheduled_time.strftime('%I:%M %p')}!")

st.divider()

# ---------------------------------------------------------------------------
# Today's Schedule
# ---------------------------------------------------------------------------
st.subheader("Today's Schedule")

col_filter, col_btn = st.columns([3, 1])
with col_filter:
    pet_names    = ["All pets"] + [scheduler.pets[pid].name for pid in owner.pet_ids]
    filter_pet   = st.selectbox("Filter by pet", pet_names, label_visibility="collapsed")
with col_btn:
    show_schedule = st.button("Generate Schedule", use_container_width=True)

if show_schedule:
    schedule = scheduler.get_todays_schedule(owner_id=owner.id)

    if filter_pet != "All pets":
        selected_pet_id = next(pid for pid in owner.pet_ids if scheduler.pets[pid].name == filter_pet)
        schedule = scheduler.filter_tasks(schedule, pet_id=selected_pet_id)

    if not schedule:
        st.info("No tasks scheduled for today. Add some above.")
    else:
        for task in schedule:
            pet        = scheduler.pets[task.pet_id]
            assigned   = f"{owner.name}" if task.owner_id else "Shared Event"
            status_icon = "✅" if task.status == TaskStatus.DONE else "⏳"

            with st.container(border=True):
                col1, col2 = st.columns([4, 1])
                with col1:
                    st.markdown(
                        f"**{status_icon} {task.scheduled_at.strftime('%I:%M %p')} — "
                        f"{pet.name} | {task.activity.value.replace('_', ' ').upper()}**"
                    )
                    st.caption(task.description or "No description.")
                    st.markdown(
                        f"`{task.priority.value}` priority · "
                        f"`{task.duration_minutes} min` · "
                        f"`{task.frequency.value}` · "
                        f"Assigned to: **{assigned}**"
                    )
                with col2:
                    if task.status == TaskStatus.PENDING:
                        if st.button("Mark done", key=f"done_{task.id}"):
                            next_task = scheduler.mark_task_complete(task.id)
                            if next_task:
                                st.toast(f"Next {task.frequency.value} recurrence scheduled for {next_task.scheduled_at.strftime('%b %d')}.")
                            st.rerun()
                    else:
                        st.caption("Completed")

st.divider()

# ---------------------------------------------------------------------------
# AI Suggestion
# ---------------------------------------------------------------------------
st.subheader("🤖 AI Suggestion")

if "weather_client" not in st.session_state:
    st.session_state.weather_client = WeatherClient()
if "ai_advisor" not in st.session_state:
    st.session_state.ai_advisor = AIAdvisor()
if "ai_suggestion" not in st.session_state:
    st.session_state.ai_suggestion = None
if "ai_suggestion_weather" not in st.session_state:
    st.session_state.ai_suggestion_weather = None
if "ai_error" not in st.session_state:
    st.session_state.ai_error = None
if "city_candidates" not in st.session_state:
    st.session_state.city_candidates = st.session_state.weather_client.search_cities("Houston, Texas")
if "selected_city" not in st.session_state:
    st.session_state.selected_city = st.session_state.city_candidates[0] if st.session_state.city_candidates else None

weather_client: WeatherClient = st.session_state.weather_client

# --- City search ---
st.markdown("**📍 Weather location**")
col1, col2 = st.columns([3, 1])
with col1:
    city_query = st.text_input("Search for your city", value="Houston, Texas", label_visibility="collapsed", placeholder="Search for your city")
with col2:
    search_city = st.button("Search", use_container_width=True)

if search_city:
    st.session_state.city_candidates = weather_client.search_cities(city_query)
    st.session_state.selected_city = st.session_state.city_candidates[0] if st.session_state.city_candidates else None
    if not st.session_state.city_candidates:
        st.warning(f"No cities found matching '{city_query}'.")

if st.session_state.city_candidates:
    labels = [WeatherClient.format_city_label(c) for c in st.session_state.city_candidates]
    chosen_label = st.selectbox("Matching cities", labels, label_visibility="collapsed")
    st.session_state.selected_city = st.session_state.city_candidates[labels.index(chosen_label)]

# --- Weather display (actual numbers, not just baked into the AI's prose) ---
current_weather = None
if st.session_state.selected_city:
    city = st.session_state.selected_city
    current_weather = weather_client.get_forecast_by_coords(
        city["latitude"], city["longitude"], datetime.now().date()
    )
    if current_weather:
        wcol1, wcol2, wcol3 = st.columns(3)
        wcol1.metric("Condition", current_weather["condition"].title())
        wcol2.metric("High", f"{current_weather['temp_max']:.0f}°F")
        wcol3.metric("Low", f"{current_weather['temp_min']:.0f}°F")
    else:
        st.caption("Weather unavailable for this location right now.")

st.divider()

col1, col2 = st.columns([3, 1])
with col1:
    suggestion_pet_name = st.selectbox("Get a suggestion for", list(pet_options.keys()), key="suggestion_pet")
with col2:
    get_suggestion = st.button("Get AI Suggestion", use_container_width=True)

if get_suggestion:
    advisor: AIAdvisor = st.session_state.ai_advisor
    if not advisor.is_configured:
        st.session_state.ai_suggestion = None
        st.session_state.ai_error = "unavailable"
    else:
        with st.spinner("Checking schedule and weather..."):
            suggestion_pet = scheduler.pets[pet_options[suggestion_pet_name]]
            today = datetime.now().date()
            suggestion = advisor.suggest_with_self_check(scheduler, suggestion_pet, today, weather=current_weather)
            st.session_state.ai_suggestion = suggestion
            st.session_state.ai_suggestion_weather = current_weather
            st.session_state.ai_error = None if suggestion else "no_slot"

if st.session_state.ai_error == "unavailable":
    st.error("Couldn't reach the AI advisor right now.")
elif st.session_state.ai_error == "no_slot":
    st.info("No ideal slot found today.")

if st.session_state.ai_suggestion:
    s = st.session_state.ai_suggestion
    suggestion_weather = st.session_state.ai_suggestion_weather
    suggestion_pet = scheduler.pets[s.pet_id]
    with st.container(border=True):
        st.markdown(
            f"**🐾 Suggestion for {suggestion_pet.name}: "
            f"{s.activity.replace('_', ' ').title()} at {s.start_time}**"
        )
        if suggestion_weather:
            st.caption(
                f"🌤️ {suggestion_weather['condition'].title()}, "
                f"{suggestion_weather['temp_min']:.0f}°–{suggestion_weather['temp_max']:.0f}°F"
            )
        st.caption(s.reason)
        st.markdown(f"`{s.duration_minutes} min`")
        if st.button("Add to schedule", key="add_suggestion"):
            hour, minute = (int(p) for p in s.start_time.split(":"))
            task_id = st.session_state._ids["task"]
            new_task = Task(
                id=task_id,
                pet_id=s.pet_id,
                task_kind=TaskKind.PERSONAL,
                activity=ActivityType(s.activity),
                priority=TaskPriority.MEDIUM,
                duration_minutes=s.duration_minutes,
                status=TaskStatus.PENDING,
                scheduled_at=datetime.combine(datetime.now().date(), time(hour, minute)),
                description=s.reason,
                frequency=TaskFrequency.ONCE,
                owner_id=owner.id,
            )
            conflict_warning = scheduler.add_task(new_task)
            st.session_state._ids["task"] += 1
            st.session_state.ai_suggestion = None
            if conflict_warning:
                st.warning(conflict_warning)
            else:
                st.success("Added to schedule!")
            st.rerun()
