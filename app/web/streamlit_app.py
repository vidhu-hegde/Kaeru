"""Kaeru web app (Streamlit). Run locally, with the API running on port 8000:

    streamlit run app/web/streamlit_app.py

Screens: sign up / sign in, my trips, one trip (a different view for each trip status), and
profile and emergency contacts. Everything goes through the web API (docs/api.md); this file
never touches the database or the agents directly.

Rules kept here (CLAUDE.md):
- The app never books or pays. It shows the Recreation.gov link, built by code from the ID.
- Planning starts only after the user ticks all six booking fields.
- Numbers are shown exactly as the API sends them.
- Text from an email or the web is shown as plain text (`plain()` or `st.code`), never as HTML.
- The browser never sees a phone number: the API sends masked ones only.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import streamlit as st

# `streamlit run` puts this folder on the path, not the repo root, so add the root for `app.web`.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.web import theme
from app.web.client import ApiClient, ApiProblem
from app.web.format import (
    EXPERIENCE,
    FIELD_LABELS,
    FITNESS,
    RELATIONSHIPS,
    SHORT_STATUSES,
    booking_link,
    campground_name,
    field_value,
    hazards_for,
    hike_day,
    hikes,
    later_return,
    local_time,
    mask_hint,
    nice_date,
    nice_time,
    nights,
    open_check_in,
    park_from_title,
    park_of,
    plain,
    safety_checks,
    source_label,
    starts_today,
    status_label,
    trip_title,
    us_phone,
)

API_URL = os.environ.get("API_URL", "http://localhost:8000")
# Profile form limits (miles and feet climbed on the longest recent hike).
MAX_MILES = 100.0
MAX_CLIMB_FT = 30000


def now() -> datetime:
    """The time now. Tests set `st.session_state["now"]` to stand on a hike's own day."""
    return st.session_state.get("now") or datetime.now(UTC)


# ---- session helpers ---------------------------------------------------------------------
def api() -> ApiClient:
    if "api" not in st.session_state:
        st.session_state.api = ApiClient(API_URL)
    return st.session_state.api


def go(page: str, trip_id: str | None = None) -> None:
    st.session_state.page = page
    st.session_state.trip_id = trip_id
    st.rerun()


def run(action, *args, success: str | None = None) -> Any:
    """Call the API and show its plain message if it says no. Returns None on a problem."""
    try:
        result = action(*args)
    except ApiProblem as e:
        if e.status == 401 and not api().signed_in:
            st.session_state.flash = (
                "warning",
                "Your session ended. Please sign in again.",
            )
            st.rerun()
        st.error(e.message)
        return None
    if success:
        st.session_state.flash = ("success", success)
    return result


def html(markup: str) -> None:
    """Our own fixed markup from app/web/theme.py (every value inside it is escaped there)."""
    st.markdown(markup, unsafe_allow_html=True)


def show_flash() -> None:
    kind, text = st.session_state.pop("flash", (None, None))
    if kind:
        getattr(st, kind)(text)


# ---- sign in -----------------------------------------------------------------------------
def sign_in_page() -> None:
    html(
        theme.hero(
            "Kaeru",
            "Plan a safe camping and hiking trip in Yosemite or Acadia.",
            kicker="Your trip copilot",
            photo=theme.PHOTOS["yose"],
            tall=True,
            with_logo=True,
        )
    )
    html(theme.features())
    show_flash()
    log_in_tab, sign_up_tab = st.tabs(["Sign in", "Create an account"])
    with log_in_tab, st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary") and run(
            api().log_in, email, password
        ):
            go("trips")
    with sign_up_tab, st.form("signup"):
        name = st.text_input("Your first name")
        email = st.text_input("Email", key="su_email")
        password = st.text_input(
            "Password (at least 10 characters)", type="password", key="su_pw"
        )
        if st.form_submit_button("Create my account", type="primary") and run(
            api().sign_up, email, password, name
        ):
            go("profile")


# ---- my trips ----------------------------------------------------------------------------
def trips_page() -> None:
    html(
        theme.hero(
            "My trips",
            "Campsites, hikes and check-ins, all in one place.",
            kicker=f"Hi {api().display_name or 'hiker'}",
            photo=theme.PHOTOS["acad"],
        )
    )
    show_flash()
    if st.button("Plan a new trip", type="primary", icon=":material/add:"):
        trip = run(api().new_trip)
        if trip:
            go("trip", trip["trip_id"])
    trips = run(api().trips) or []
    if not trips:
        st.info("No trips yet. Tap **Plan a new trip** to start.")
    for t in trips:
        park = park_from_title(t.get("title"))
        html(
            theme.trip_card(
                trip_title(t),
                t["status"],
                theme.photo_for(park, "coast" if park == "acad" else "forest"),
                when=theme.PARK_NAMES.get(park or "", ""),
                meta=f"Last change: {local_time(t.get('updated_at'))}",
            )
        )
        if st.button(
            "Open trip", key=f"open_{t['trip_id']}", icon=":material/arrow_forward:"
        ):
            go("trip", t["trip_id"])


# ---- one trip ----------------------------------------------------------------------------
def trip_page(trip_id: str) -> None:
    if st.button("Back to my trips", icon=":material/arrow_back:", type="tertiary"):
        go("trips")
    show_flash()
    trip = run(api().trip, trip_id)
    if trip is None:
        return
    status = trip["status"]
    title = (trip.get("watch") or {}).get("nickname") or "Your trip"
    park = park_of(trip)
    html(
        theme.hero(
            title,
            kicker=f"{theme.PARK_NAMES[park]} National Park" if park else "New trip",
            photo=theme.photo_for(park),
            badge=status_label(status),
        )
    )
    html(theme.steps(status))

    if status in SHORT_STATUSES:
        working_view(trip_id)
    elif status == "intake":
        intake_view(trip)
    elif status in ("watching", "awaiting_booking"):
        watching_view(trip)
    elif status == "awaiting_confirmation":
        confirm_view(trip)
    elif status == "plan_ready":
        plan_view(trip)
    elif status in ("hike_active", "overdue"):
        hike_view(trip)
    elif status == "escalated":
        escalation_view(trip)
    else:
        st.info(
            "This trip is closed. Any location data from it has already been deleted."
        )
        if trip.get("plan"):
            plan_table(trip)

    actions = trip.get("allowed_actions", [])
    if "cancel" in actions:
        with st.expander("Cancel this trip"):
            st.write("This stops the campsite watch and the plan. It can't be undone.")
            if st.button("Yes, cancel the trip", key="cancel_trip") and run(
                api().cancel, trip_id, success="Trip cancelled."
            ):
                st.rerun()
    with st.expander("Why the app did what it did"):
        for e in run(api().events, trip_id) or []:
            st.text(f"{local_time(e['created_at'])}  {e['type']}  ({e['producer']})")


@st.fragment(run_every="3s")
def working_view(trip_id: str) -> None:
    """A step that takes seconds (reading the email, planning). Check again every 3 seconds."""
    with st.spinner("Working on it..."):
        trip = run(api().trip, trip_id)
    if trip and trip["status"] not in SHORT_STATUSES:
        st.rerun()  # the step is done: show the new page


def intake_view(trip: dict[str, Any]) -> None:
    trip_id = trip["trip_id"]
    key = f"intake_{trip_id}"
    if key not in st.session_state:
        # The API has no "current question" endpoint yet. "change resume" is not a real answer:
        # Intake says it can't change that and repeats the current question, changing nothing.
        # (Asked Vidhatri for GET /trips/{id}/intake; then this goes.)
        resumed = run(api().send_message, trip_id, "change resume")
        if not resumed:
            return
        intake = resumed["intake"]
        intake["reply"] = intake["reply"].replace(
            "That answer can't be changed right now.", ""
        )
        st.session_state[key] = intake
    intake = st.session_state[key]

    with st.chat_message("assistant", avatar=":material/forest:"):
        reply = intake["reply"].strip()
        st.markdown(plain(reply).replace("\n", "  \n"))
        # Intake keeps a trip's warnings (like a stay limit) for every later question. Skip one
        # the reply already says, and show the rest as a small note, not a yellow box that
        # reads as part of the current question.
        for w in intake.get("warnings", []):
            if w.strip() not in reply:
                st.caption(f":material/info: {plain(w)}")

    q = intake.get("question")
    if not q and intake.get("has_booking"):
        # Already booked: there is no campsite to watch, so the trip stays in intake until the
        # booking email arrives. Show the paste box here, or the page has nothing to click.
        booking_email_box(trip_id)
        return
    if not q:
        st.success("All set. Refresh to see the next step.")
        if st.button("Continue"):
            st.session_state.pop(key, None)
            st.rerun()
        return

    if q["id"] == "arrive":
        dates = trip_dates_input()
        if dates:
            send_dates(trip_id, key, *dates)
        return
    answer = question_input(q)
    if answer is not None:
        result = run(api().send_message, trip_id, answer)
        if result:
            st.session_state[key] = result["intake"]
            if result["status"] != "intake":
                st.session_state.pop(key, None)
            st.rerun()

    st.caption(
        "Already booked your campsite? Paste the confirmation email after these questions."
    )


def trip_dates_input() -> tuple[date, date] | None:
    """Arrive and leave on one calendar, like booking a flight: tap the first day, then the last."""
    today = date.today()
    start = st.session_state.get("picked_arrive") or today + timedelta(days=30)
    picked = st.date_input(
        "Tap your arrival day, then the day you leave",
        value=(start, start + timedelta(days=2)),
        min_value=today,
        max_value=today + timedelta(days=500),
        format="MM/DD/YYYY",
        key="trip_dates",
    )
    html(theme.date_legend())
    if not isinstance(picked, tuple) or len(picked) < 2:
        st.caption("Now tap the day you leave.")
        return None
    arrive, leave = picked
    if leave <= arrive:
        st.warning("Pick a leave day after your arrival day.")
        return None
    html(
        theme.ticket(
            "Your trip", arrive.isoformat(), leave.isoformat(), (leave - arrive).days
        )
    )
    if st.button("Use these dates", type="primary", use_container_width=True):
        return arrive, leave
    return None


def send_dates(trip_id: str, key: str, arrive: date, leave: date) -> None:
    """Intake asks arrive and leave as two questions: answer both, one after the other."""
    st.session_state.picked_arrive = arrive
    result = run(api().send_message, trip_id, arrive.isoformat())
    if result and (result["intake"].get("question") or {}).get("id") == "leave":
        result = run(api().send_message, trip_id, leave.isoformat()) or result
    if result:
        st.session_state[key] = result["intake"]
        if result["status"] != "intake":
            st.session_state.pop(key, None)
        st.rerun()


def question_input(q: dict[str, Any]) -> str | None:
    """One question, with the right input for its kind. Returns the answer text when sent."""
    kind, qid = q["kind"], q["id"]
    choices = q.get("choices") or []
    if q.get("note"):
        st.caption(q["note"])
    if kind in ("choice", "review"):
        for i, c in enumerate(choices):
            primary = kind == "review" and i == 0  # "Looks good, save it"
            if st.button(
                c["label"],
                key=f"q_{qid}_{c['value']}",
                type="primary" if primary else "secondary",
                use_container_width=True,
            ):
                if q.get("checkbox") and st.session_state.get(f"q_{qid}_box"):
                    return f"{c['value']}, accessible"
                return c["value"]
        if q.get("checkbox"):
            st.checkbox(q["checkbox"], key=f"q_{qid}_box")
        return None
    with st.form(f"q_{qid}", clear_on_submit=True):
        if kind == "multi":
            labels = {c["label"]: c["value"] for c in choices}
            picked = st.multiselect("Pick one or more", list(labels))
            value = ", ".join(labels[p] for p in picked)
        elif kind == "date":
            d = st.date_input("Date", value=None, format="YYYY-MM-DD")
            value = d.isoformat() if d else ""
        elif kind == "phone":
            value = st.text_input("Mobile number (US)", placeholder="(207) 555-1234")
        elif kind == "email":
            value = st.text_input("Email", placeholder="name@example.com")
        else:
            value = st.text_input("Your answer")
        if st.form_submit_button("Send", type="primary"):
            if not str(value).strip():
                st.warning("Please answer before sending.")
                return None
            return value
    return None


def watching_view(trip: dict[str, Any]) -> None:
    watch, opening = trip.get("watch"), trip.get("opening")
    if trip["status"] == "awaiting_booking" and opening:
        st.success(
            "A campsite opened up that matches your trip. Book it before someone else does!"
        )
        html(
            theme.ticket(
                campground_name(opening["campground_id"]),
                opening["start_date"],
                opening["end_date"],
                opening["nights"],
                tag="Free now",
                extra=[
                    ("Site", opening["site_name"]),
                    ("Loop", opening.get("loop") or "-"),
                    ("Type", (opening.get("site_type") or "-").title()),
                ],
            )
        )
        link = booking_link(opening["campground_id"])
        if link:
            st.link_button("Book it on Recreation.gov", link, type="primary")
        st.caption(
            "Kaeru never books or pays for you. Book it yourself, then paste the email."
        )
    elif watch:
        st.info(
            "We're watching for a cancellation. You'll get an alert when a site opens up."
        )
        names = " or ".join(
            campground_name(c).split(" (")[0] for c in watch.get("campground_ids", [])
        )
        html(
            theme.ticket(
                names,
                watch.get("start_date"),
                watch.get("end_date"),
                tag="Watching",
                extra=[
                    ("At least", nights(watch.get("min_nights"))),
                    ("Alerts", "Text and email"),
                ],
            )
        )
    if "submit_booking_email" in trip.get("allowed_actions", []):
        booking_email_box(trip["trip_id"])


def booking_email_box(trip_id: str) -> None:
    st.subheader("Paste your booking email")
    st.caption(
        "Copy the whole confirmation email from Recreation.gov and paste it here. We only read "
        "the booking details from it, and you check every one before anything is planned."
    )
    with st.form("booking_email", clear_on_submit=True):
        text = st.text_area("Booking email", height=220, max_chars=50_000)
        if st.form_submit_button("Read my booking", type="primary"):
            if not text.strip():
                st.warning("Paste the email first.")
            elif run(api().booking_email, trip_id, text):
                st.rerun()


def confirm_view(trip: dict[str, Any]) -> None:
    pending = trip.get("pending_confirmation") or {}
    fields = pending.get("fields", {})
    sources = pending.get("source_text", {})
    missing = set(pending.get("missing", []))
    html(
        theme.ticket(
            field_value("campground_id", fields.get("campground_id")),
            fields.get("arrival_date"),
            fields.get("departure_date"),
            tag="Read from your email",
            extra=[
                ("Site", fields.get("site_name") or "-"),
                ("People", fields.get("party_size") or "-"),
                ("Confirmation", fields.get("confirmation_no") or "-"),
            ],
        )
    )
    st.write(
        "Check each detail we read from your email. Tick it if it's right. "
        "Nothing is planned until all six are ticked."
    )
    with st.form("confirm"):
        ticked: list[str] = []
        corrections: dict[str, Any] = {}
        for field, label in FIELD_LABELS.items():
            with st.container(border=True):
                if field in missing or fields.get(field) is None:
                    st.markdown(f"**{label}**: we couldn't find this. Please type it.")
                    typed = st.text_input(
                        label, key=f"fix_{field}", label_visibility="collapsed"
                    )
                    if typed.strip():
                        corrections[field] = typed.strip()
                        ticked.append(field)
                    continue
                if st.checkbox(
                    f"**{label}:** {plain(field_value(field, fields[field]))}",
                    key=f"ok_{field}",
                ):
                    ticked.append(field)
                if sources.get(field):
                    st.caption("From your email:")
                    st.code(sources[field], language=None)  # shown as plain text
                wrong = st.text_input(
                    "Wrong? Type the right value",
                    key=f"cor_{field}",
                    placeholder="optional",
                )
                if wrong.strip():
                    corrections[field] = wrong.strip()
        submitted = st.form_submit_button(
            "These are right, plan my trip", type="primary"
        )
        if submitted and run(api().confirm, trip["trip_id"], ticked, corrections):
            st.rerun()


def plan_table(trip: dict[str, Any]) -> None:
    plan = trip.get("plan") or {}
    for day in plan.get("days", []):
        st.subheader(nice_date(day["date"]))
        for hike in day.get("hikes", []):
            with st.container(border=True):
                st.markdown(f"**{plain(hike['name'])}**")
                a, b, c = st.columns(3)
                a.metric("Distance", f"{hike['distance_miles']} mi")
                b.metric("Climb", f"{hike['elevation_gain_ft']:g} ft")
                c.metric("Time", f"{hike['est_duration_minutes']} min")
                st.caption(
                    f"Start {nice_time(hike.get('start_time'))} · back by "
                    f"{nice_time(hike.get('expected_return'))}"
                    + (
                        f" · turn around by {nice_time(hike['turnaround_time'])}"
                        if hike.get("turnaround_time")
                        else ""
                    )
                )
                for note in hazards_for(hike.get("trail_id")):
                    st.warning(plain(note), icon=":material/warning:")
                st.caption(
                    f":material/info: Numbers from {plain(source_label(hike.get('provenance')))}"
                )
        if day.get("gear"):
            with st.expander(f"What to pack for {nice_date(day['date'])}"):
                st.markdown("\n".join(f"- {plain(g)}" for g in day["gear"]))


def safety_list(safety: dict[str, Any] | None) -> None:
    """Every safety rule the plan was checked against, each with a tick or a flag."""
    checks = safety_checks(safety)
    if not checks:
        return
    with st.expander(
        f"Safety checks: {sum(ok for _, ok, _ in checks)} of {len(checks)} passed",
        expanded=any(not ok for _, ok, _ in checks),
    ):
        for label, ok, _ in checks:
            icon = (
                ":green[:material/check_circle:]" if ok else ":orange[:material/flag:]"
            )
            st.markdown(f"{icon} {plain(label)}")
        prov = (safety or {}).get("provenance")
        if prov:
            st.caption(f"Checked by {plain(source_label(prov))}")


def plan_view(trip: dict[str, Any]) -> None:
    trip_id, actions = trip["trip_id"], trip.get("allowed_actions", [])
    safety = trip.get("safety") or {}
    if safety.get("status") == "pass":
        st.success("This plan passed every safety rule.")
    if trip.get("plan_notes"):
        st.warning(plain(trip["plan_notes"]).replace("\n", "  \n"))
    if safety.get("explanation"):
        st.info(plain(safety["explanation"]))
    safety_list(safety)

    res = trip.get("reservation")
    if res:
        html(
            theme.ticket(
                campground_name(res["campground_id"]),
                res["arrival_date"],
                res["departure_date"],
                tag="Booked",
                extra=[
                    ("Site", res["site_name"]),
                    ("People", res["party_size"]),
                    ("Confirmation", res["confirmation_no"]),
                ],
            )
        )
    contacts = trip.get("emergency_contacts") or []
    if contacts:
        names = ", ".join(plain(c.get("name", "")) for c in contacts)
        st.caption(f"If you're late back from a hike, we tell: {names}")
        for warning in trip.get("contact_warnings") or []:
            st.warning(plain(warning))
    else:
        st.warning(
            "Add an emergency contact in your profile before you start a hike. "
            "Without one, nobody can be told if you're late."
        )

    plan_table(trip)
    st.divider()
    st.subheader("Going on a hike?")
    can_start = "start_hike" in actions
    on_today = {ref: starts_today(hike, now()) for ref, hike in hikes(trip)}
    if not can_start and any(on_today.values()):
        st.caption(
            "Start hike is off until the plan is approved and you have an emergency contact."
        )
    for ref, hike in hikes(trip):
        today = on_today[ref]
        day = hike_day(hike)
        if not today and day:
            start_tz = datetime.fromisoformat(hike["start_time"]).tzinfo
            past = day < now().astimezone(start_tz).date()
            st.caption(
                f"{plain(hike['name'])}: planned for {nice_date(day.isoformat())}, "
                "which has passed. Plan again to get a hike for a day still ahead."
                if past
                else f"{plain(hike['name'])}: you can start it on {nice_date(day.isoformat())}."
            )
        if st.button(
            f"Start hike: {hike['name']}",
            key=f"start_{ref}",
            disabled=not (can_start and today),
            type="primary",
        ) and run(
            api().start_hike,
            trip_id,
            ref,
            success="Have a good hike! Tap I'm back when you return.",
        ):
            st.rerun()

    st.divider()
    left, right = st.columns(2)
    if (
        "replan" in actions
        and left.button("Plan again with fresh data")
        and run(api().replan, trip_id)
    ):
        st.rerun()
    if (
        "finish" in actions
        and right.button("I'm home: finish the trip")
        and run(
            api().finish,
            trip_id,
            success="Trip finished. Its location data is deleted.",
        )
    ):
        st.rerun()


def hike_view(trip: dict[str, Any]) -> None:
    trip_id = trip["trip_id"]
    check = open_check_in(trip)
    if trip["status"] == "overdue":
        st.error(
            "You're past your return time. Your emergency contacts will be told. "
            "If you're safe, tap I'm back now."
        )
    if not check:
        st.info("No hike is running.")
        return
    ref = check["hike_ref"]
    trail = next((h["name"] for r, h in hikes(trip) if r == ref), ref.split("|")[-1])
    st.markdown(f"### {plain(trail)}")
    st.metric("Be back by", nice_time(check["expected_return_at"]))
    st.caption(
        f"After that, we wait {check['grace_minutes']} minutes, then tell your emergency contacts."
    )
    if st.button(
        "I'm back", type="primary", use_container_width=True, icon=":material/home:"
    ) and run(api().check_in, trip_id, ref, success="Welcome back!"):
        st.rerun()
    with st.expander("Running late? Change your return time"):
        old = datetime.fromisoformat(check["expected_return_at"])
        new_time = st.time_input(
            "New return time (park time)",
            value=(old + timedelta(hours=1)).time(),
            step=900,
        )
        if st.button("Save new return time"):
            iso = later_return(check["expected_return_at"], new_time)
            if run(api().extend, trip_id, ref, iso, success="Return time changed."):
                st.rerun()


# The buttons say what happens next, not the status name ("Cancelled" read like it had
# already happened). Keys are the statuses in orchestrator/escalation.py `resume_to`.
ESCALATION_ACTIONS = {
    "awaiting_confirmation": "Check the booking details myself",
    "planning": "Try planning again",
    "watching": "Keep watching for a campsite",
    "cancelled": "Cancel this trip",
}


def escalation_view(trip: dict[str, Any]) -> None:
    esc = trip.get("escalation") or {}
    st.warning(plain(esc.get("message", "The app stopped and needs your decision.")))
    st.write("What would you like to do?")
    for choice in esc.get("resume_to", []):
        if choice == "reading_email":
            # Going back to "reading_email" runs nothing and offers no paste box, so the page
            # would spin forever. Hidden until the Orchestrator lets the user paste again there.
            continue
        label = ESCALATION_ACTIONS.get(choice, status_label(choice))
        if st.button(label, key=f"esc_{choice}") and run(
            api().resolve, trip["trip_id"], choice
        ):
            st.rerun()


# ---- profile -----------------------------------------------------------------------------
def profile_page() -> None:
    st.title("Profile and emergency contacts")
    show_flash()
    me = run(api().profile)
    if me is None:
        return
    prof = me.get("profile") or {}
    contacts = me.get("contacts") or []
    emergency = [c for c in contacts if c["role"] == "emergency"]
    st.caption(f"Signed in as {plain(me.get('email') or '')}")

    with st.form("profile"):
        name = st.text_input("Name", value=me.get("display_name") or "")
        exp_keys, fit_keys = list(EXPERIENCE), list(FITNESS)
        experience = st.selectbox(
            "How often do you hike?",
            exp_keys,
            index=exp_keys.index(prof["experience"])
            if prof.get("experience") in exp_keys
            else 0,
            format_func=EXPERIENCE.get,
        )
        fitness = st.selectbox(
            "Your fitness",
            fit_keys,
            index=fit_keys.index(prof["fitness_level"])
            if prof.get("fitness_level") in fit_keys
            else 1,
            format_func=FITNESS.get,
        )
        # Generous limits so real hikes (even a 50-mile ultra with 15,000 ft of climbing) save.
        # The range is in the label: on a phone Streamlit's "too big" warning is only a red
        # box with no text, so people can't tell why Save didn't keep their number.
        miles = st.number_input(
            f"Longest hike in the last 6 months (miles, 0 to {MAX_MILES:g})",
            min_value=0.0,
            max_value=MAX_MILES,
            value=min(float(prof.get("recent_longest_miles") or 0.0), MAX_MILES),
            step=0.5,
        )
        climb = st.number_input(
            f"Biggest climb on it (feet, 0 to {MAX_CLIMB_FT:,})",
            min_value=0,
            max_value=MAX_CLIMB_FT,
            value=min(int(prof.get("recent_climb_ft") or 0), MAX_CLIMB_FT),
            step=100,
        )

        st.subheader("Emergency contacts")
        st.caption(
            "We only tell them if you're late back from a hike. Phone numbers stay on our "
            "server and are only shown masked. Leave a number empty to keep the saved one."
        )
        new_contacts = []
        bad_phones: list[str] = []
        unreachable: list[str] = []
        rel_keys = list(RELATIONSHIPS)
        for i in range(2):
            old = emergency[i] if i < len(emergency) else {}
            with st.container(border=True):
                st.markdown(f"**Contact {i + 1}**" + (" (optional)" if i else ""))
                c_name = st.text_input(
                    "Name", value=old.get("name", ""), key=f"c{i}_name"
                )
                rel = st.selectbox(
                    "Relationship",
                    rel_keys,
                    index=rel_keys.index(old["relationship"])
                    if old.get("relationship") in rel_keys
                    else 0,
                    format_func=RELATIONSHIPS.get,
                    key=f"c{i}_rel",
                )
                phone = st.text_input(
                    f"Mobile number ({mask_hint(old.get('phone'))})", key=f"c{i}_phone"
                )
                email = st.text_input(
                    f"Email ({mask_hint(old.get('email'))})", key=f"c{i}_email"
                )
                informed = st.checkbox(
                    "I've told them they're my emergency contact",
                    value=bool(old.get("informed")),
                    key=f"c{i}_inf",
                )
                typed_phone = phone.strip()
                if typed_phone and us_phone(typed_phone) is None:
                    bad_phones.append(f"Contact {i + 1}")
                # Email is our only live alert channel (#84), so each contact needs one. Without
                # this check the server only answered "Please check: your input".
                if c_name.strip() and not (email.strip() or old.get("email")):
                    unreachable.append(f"Contact {i + 1}")
                if c_name.strip():
                    new_contacts.append(
                        {
                            "contact_id": old.get("contact_id"),
                            "role": "emergency",
                            "name": c_name.strip(),
                            "relationship": rel,
                            "phone": us_phone(typed_phone) if typed_phone else None,
                            "email": email.strip() or None,
                            "informed": informed,
                        }
                    )
        # Keep the user's own "self" contact (campsite alerts) as it is.
        for c in contacts:
            if c["role"] == "self":
                new_contacts.append(
                    {"contact_id": c["contact_id"], "role": "self", "name": c["name"]}
                )
        saved = st.form_submit_button("Save", type="primary")
        if saved and bad_phones:
            st.error(
                f"{', '.join(bad_phones)}: that doesn't look like a US mobile number. "
                "Please type 10 digits, like 607 555 0123."
            )
        elif saved and unreachable:
            st.error(
                f"{', '.join(unreachable)}: please add an email. "
                "That's how we reach them if you're late back."
            )
        elif saved:
            body = {
                "display_name": name.strip() or "Hiker",
                "experience": experience,
                "fitness_level": fitness,
                "recent_longest_miles": miles or None,
                "recent_climb_ft": int(climb) or None,
                "contacts": new_contacts,
            }
            if run(api().save_profile, body, success="Saved."):
                st.rerun()

    with st.expander("Delete my account"):
        st.write(
            "This deletes your account, trips, contacts and any location data. "
            "It can't be undone. You can't delete it while you're on a hike."
        )
        with st.form("delete_me"):
            pw = st.text_input("Your password", type="password")
            sure = st.checkbox("Yes, I'm sure")
            if st.form_submit_button("Delete everything"):
                if not sure:
                    st.warning("Tick 'Yes, I'm sure' first.")
                elif run(api().delete_account, pw) is None and not api().signed_in:
                    st.session_state.flash = (
                        "success",
                        "Your account and data are deleted.",
                    )
                    go("signin")


# ---- layout ------------------------------------------------------------------------------
def sidebar() -> None:
    with st.sidebar:
        html(theme.brand())
        st.caption(f"Signed in as {plain(api().display_name or 'Hiker')}")
        if st.button("My trips", use_container_width=True):
            go("trips")
        if st.button("Profile and contacts", use_container_width=True):
            go("profile")
        if st.button("Sign out", use_container_width=True):
            try:
                api().log_out()
            except ApiProblem:
                pass
            go("signin")
        status = None
        try:
            status = api().status()
        except ApiProblem:
            pass
        replay = bool(status) and status.get("availability") == "replay"
        if status and (
            status.get("stub_agents") or not status.get("alerts_reach_people") or replay
        ):
            st.divider()
            notes = []
            if replay:
                notes.append(
                    "campsite openings are replayed from saved answers, not live"
                )
            if status.get("stub_agents"):
                notes.append("some parts use sample data")
            if not status.get("alerts_reach_people"):
                notes.append("alerts are not sent to people yet")
            st.caption("Demo version: " + ", and ".join(notes) + ".")


def main() -> None:
    st.set_page_config(page_title="Kaeru", page_icon=str(theme.LOGO_PNG))
    html(theme.CSS)
    if not api().signed_in:
        sign_in_page()
        return
    sidebar()
    page = st.session_state.get("page", "trips")
    if page == "trip" and st.session_state.get("trip_id"):
        trip_page(st.session_state.trip_id)
    elif page == "profile":
        profile_page()
    else:
        trips_page()


main()
