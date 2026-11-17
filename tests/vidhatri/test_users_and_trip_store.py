"""Trip ownership, trips that survive a restart, the profile screen, and deleting an account."""

from __future__ import annotations

import pytest
from orch_helpers import REF, to_plan_ready

from orchestrator import (
    Orchestrator,
    TripStatus,
    UnknownTrip,
    WrongStatus,
    fakes,
    make_stub_agents,
)
from orchestrator.service import OrchestratorError
from orchestrator.state import TripRecord
from orchestrator.stores import (
    InMemoryTripStore,
    InMemoryUserStore,
    trip_from_json,
    trip_to_json,
)
from orchestrator.stubs import StubIntake

S = TripStatus


def _orch(**kwargs):
    agents = make_stub_agents(**kwargs.pop("agents", {}))
    return Orchestrator(agents, clock=lambda: fakes.NOW, **kwargs), agents


# ---- ownership ---------------------------------------------------------------------------


def test_another_users_trip_looks_like_a_trip_that_does_not_exist():
    orch, _ = _orch()
    orch.create_trip("t-1", user_id="user-1")
    assert orch.owned("t-1", "user-1").trip_id == "t-1"
    with pytest.raises(UnknownTrip) as other:
        orch.owned("t-1", "user-2")
    with pytest.raises(UnknownTrip) as missing:
        orch.owned("t-none", "user-2")
    assert str(other.value).replace("t-1", "X") == str(missing.value).replace(
        "t-none", "X"
    )


def test_a_user_sees_only_their_own_trips_newest_first():
    times = iter(fakes.NOW.replace(hour=h) for h in range(1, 10))
    orch = Orchestrator(make_stub_agents(), clock=lambda: next(times))
    orch.create_trip("a", user_id="user-1")
    orch.create_trip("b", user_id="user-2")
    orch.create_trip("c", user_id="user-1")
    assert [t.trip_id for t in orch.list_trips("user-1")] == ["c", "a"]
    assert [t.trip_id for t in orch.list_trips("user-2")] == ["b"]
    assert orch.list_trips("nobody") == []


def test_intake_is_told_who_the_user_is_and_a_profile_for_someone_else_is_refused():
    intake = StubIntake()
    orch, _ = _orch(agents={"intake": intake})
    orch.create_trip("t-1", user_id="user-1")
    orch.handle_intake("t-1", "hello")
    assert intake.user_ids == ["user-1"]

    stranger = StubIntake(
        profile=fakes.make_profile().model_copy(update={"user_id": "user-9"}),
        adopt_user=False,
    )
    orch2, _ = _orch(agents={"intake": stranger})
    orch2.create_trip("t-1", user_id="user-1")
    with pytest.raises(OrchestratorError, match="different user"):
        orch2.handle_intake("t-1", "hello")
    assert orch2.get("t-1").profile is None


def test_a_trip_without_an_owner_takes_the_profile_user():
    orch, _ = _orch()
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hello")
    assert orch.get("t-1").user_id == "user-1"


# ---- contacts stay out of the trip --------------------------------------------------------


def test_the_trip_keeps_an_id_and_a_name_and_the_user_store_keeps_the_phone():
    users = InMemoryUserStore()
    orch, _ = _orch(users=users)
    orch.create_trip("t-1", user_id="user-1")
    orch.handle_intake("t-1", "hello")
    trip = orch.get("t-1")
    assert [(c.contact_id, c.name) for c in trip.contacts] == [("contact-1", "Mom")]
    assert "+1207" not in trip_to_json(trip)
    assert {c.role for c in users.contacts("user-1")} == {"self", "emergency"}
    assert any(c.phone for c in users.contacts("user-1"))


# ---- trips survive a restart ---------------------------------------------------------------


def test_a_trip_round_trips_through_json():
    orch, _ = _orch()
    trip = to_plan_ready(orch)
    again = trip_from_json(trip_to_json(trip))
    assert again == trip


def test_trips_come_back_after_a_restart_and_can_carry_on():
    store, users = InMemoryTripStore(), InMemoryUserStore()
    orch, _ = _orch(store=store, users=users)
    to_plan_ready(orch)
    before = orch.get("t-1")

    restarted, agents = _orch(store=store, users=users)
    after = restarted.get("t-1")
    assert after == before
    assert after.status == S.PLAN_READY
    restarted.start_hike("t-1", REF)  # a trip that was saved can still start its hike
    assert restarted.get("t-1").status == S.HIKE_ACTIVE
    assert REF in agents.checkin.started


def test_a_deleted_trip_does_not_come_back():
    store = InMemoryTripStore()
    orch, _ = _orch(store=store)
    orch.create_trip("t-1", user_id="user-1")
    orch.delete_user("user-1")
    assert store.load_all() == []


def test_an_empty_store_gives_an_empty_orchestrator():
    orch, _ = _orch(store=InMemoryTripStore())
    assert orch.trips == {}
    assert isinstance(TripRecord("x", S.INTAKE), TripRecord)


# ---- the profile screen --------------------------------------------------------------------


def test_updating_the_profile_changes_the_contacts_on_the_users_open_trips():
    users = InMemoryUserStore()
    orch, _ = _orch(users=users)
    to_plan_ready(orch)
    profile = orch.get("t-1").profile.model_copy(update={"display_name": "Alexandra"})
    orch.update_profile("user-1", profile, fakes.make_contacts(2))
    trip = orch.get("t-1")
    assert trip.profile.display_name == "Alexandra"
    assert [c.name for c in trip.contacts] == ["Mom", "Sam"]
    assert len(users.contacts("user-1")) == 3


def test_at_most_two_emergency_contacts():
    orch, _ = _orch()
    to_plan_ready(orch)
    third = fakes.make_contacts(2)[-1].model_copy(update={"contact_id": "contact-3"})
    with pytest.raises(OrchestratorError, match="at most 2"):
        orch.update_profile(
            "user-1", orch.get("t-1").profile, (*fakes.make_contacts(2), third)
        )


def test_the_profile_must_belong_to_the_user():
    orch, _ = _orch()
    to_plan_ready(orch)
    with pytest.raises(OrchestratorError, match="this user"):
        orch.update_profile("user-2", orch.get("t-1").profile, ())


def test_no_emergency_contact_can_be_removed_while_a_hike_is_running():
    orch, _ = _orch()
    to_plan_ready(orch)
    orch.start_hike("t-1", REF)
    profile = orch.get("t-1").profile
    with pytest.raises(WrongStatus, match="I'm back"):
        orch.update_profile("user-1", profile, fakes.make_contacts(0))
    assert [c.name for c in orch.get("t-1").contacts] == ["Mom"]
    # changing someone's details is fine; only removing is refused
    renamed = fakes.make_contacts(1)[1].model_copy(update={"name": "Mother"})
    orch.update_profile("user-1", profile, (fakes.make_contacts(0)[0], renamed))
    assert [c.name for c in orch.get("t-1").contacts] == ["Mother"]


# ---- deleting the account -------------------------------------------------------------------


def test_deleting_an_account_removes_everything_stored_for_it():
    users, store = InMemoryUserStore(), InMemoryTripStore()
    orch, agents = _orch(users=users, store=store)
    to_plan_ready(orch)
    orch.create_trip("t-2", user_id="user-2")
    assert orch.delete_user("user-1") == 1
    assert "t-1" not in orch.trips and "t-2" in orch.trips
    assert users.profile("user-1") is None and users.contacts("user-1") == ()
    assert [t.trip_id for t in store.load_all()] == ["t-2"]
    assert agents.checkin.forgotten == ["t-1"]
    with pytest.raises(UnknownTrip):
        orch.owned("t-1", "user-1")


def test_an_account_cannot_be_deleted_during_a_hike_because_the_late_alert_would_stop():
    orch, agents = _orch()
    to_plan_ready(orch)
    orch.start_hike("t-1", REF)
    with pytest.raises(WrongStatus, match="I'm back"):
        orch.delete_user("user-1")
    assert orch.get("t-1").status == S.HIKE_ACTIVE
    assert agents.checkin.forgotten == []
    orch.check_in("t-1", REF)
    assert orch.delete_user("user-1") == 1


def test_deleting_an_account_with_no_trips_is_fine():
    orch, _ = _orch()
    assert orch.delete_user("nobody") == 0


# ---- Intake's saved conversation (Sahana's review of #41) -----------------------------------


def test_deleting_an_account_tells_intake_to_forget_each_trip():
    intake = StubIntake()
    orch, _ = _orch(agents={"intake": intake})
    to_plan_ready(orch)
    orch.create_trip("t-2", user_id="user-1")
    orch.delete_user("user-1")
    assert sorted(intake.forgotten) == ["t-1", "t-2"]


def test_a_trip_that_ends_tells_intake_to_forget_it():
    intake = StubIntake()
    orch, _ = _orch(agents={"intake": intake})
    to_plan_ready(orch)
    orch.start_hike("t-1", REF)
    orch.check_in("t-1", REF)
    assert intake.forgotten == ["t-1"]


def test_an_intake_that_cannot_forget_yet_does_not_break_cleanup():
    class OldIntake:  # the real agent today: no `forget`
        def handle(self, trip_id, message, user_id=None):
            return StubIntake().handle(trip_id, message, user_id)

    orch, _ = _orch(agents={"intake": OldIntake()})
    to_plan_ready(orch)
    assert orch.cancel("t-1").status == S.CANCELLED


@pytest.mark.xfail(
    strict=True,
    reason="IntakeAgent.forget does not exist yet: Sahana adds it in her Nov 17 memory task. "
    "When it does, this passes: remove the marker.",
)
def test_the_real_intake_keeps_nothing_after_the_account_is_deleted():
    from agents.intake import InMemoryStore, IntakeAgent

    store = InMemoryStore()
    real = IntakeAgent(store=store, clock=lambda: fakes.NOW)
    orch, _ = _orch(agents={"intake": real})
    orch.create_trip("t-1", user_id="user-7")
    orch.handle_intake("t-1", "hello")
    orch.handle_intake("t-1", "Maya")  # the name is saved in Intake's conversation
    assert store.get("t-1") is not None
    orch.delete_user("user-7")
    assert store.get("t-1") is None
