"""The guard on AI-written text, tested with the good and bad examples from prompts/."""

from __future__ import annotations

from pathlib import Path

import pytest

from agents.safety.text_guard import (
    check_text,
    choose,
    numbers_in,
    parse_reviewer_problems,
)

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "prompts"

# ---- Safety explanation (prompts/safety_explanation_v1.md) -----------------------------
EXPLAIN_FACTS = """Hike plan: Sentinel Dome on 2027-07-15
Problems found by the safety rules:
- storm_window: chance of rain 45% on an exposed summit; limit 40%"""
EXPLAIN_GOOD = (
    "Sentinel Dome is a bare granite summit, and there's a 45% chance of rain that day. We "
    "don't plan exposed summits when the chance is 40% or more, because storms there can "
    "bring lightning."
)
EXPLAIN_BAD = (
    "Sentinel Dome has about a 50% chance of storms, so try going at 7 am instead."
)


def test_explanation_good_example_passes() -> None:
    assert check_text(EXPLAIN_GOOD, EXPLAIN_FACTS, max_chars=900).ok


def test_explanation_bad_example_is_rejected_for_made_up_numbers() -> None:
    result = check_text(EXPLAIN_BAD, EXPLAIN_FACTS, max_chars=900)
    assert not result.ok
    assert "numbers not in the facts: 50, 7" in result.problems[0]


# ---- Late-hiker alert (prompts/late_hiker_alert_v1.md) ---------------------------------
ALERT_FACTS = """Contact's first name: Mom
Hiker's name: Alex
Trail: Mist Trail to top of Vernal Fall, Yosemite
Started: 12:00 pm from Happy Isles trailhead
Planned to be back by: 3:00 pm on Thu Jul 15
Last seen off the trail: none"""
ALERT_GOOD = (
    "TrailMate alert for Mom: Alex hasn't checked in after hiking the Mist Trail to top of "
    "Vernal Fall in Yosemite. They started at 12:00 pm from Happy Isles trailhead and planned "
    "to be back by 3:00 pm on Thu Jul 15. Please try calling or texting them. If you can't "
    "reach them and are worried, call 911 and share these details. TrailMate has not "
    "contacted anyone else."
)
ALERT_REQUIRED = (
    "Alex",
    "Mist Trail",
    "3:00",
    "Happy Isles",
    "has not contacted anyone else",
)


def alert_check(text: str, facts: str = ALERT_FACTS) -> list[str]:
    facts = facts + "\n(911)"  # the prompt itself tells the model to mention 911
    return list(
        check_text(text, facts, max_chars=480, required=ALERT_REQUIRED).problems
    )


def test_alert_good_example_passes() -> None:
    assert len(ALERT_GOOD) <= 480
    assert alert_check(ALERT_GOOD) == []


def test_alert_bad_example_is_rejected() -> None:
    bad = "Alex may be lost near Vernal Fall! Rangers have been notified. They left around noon."
    problems = alert_check(bad)
    assert "claims someone was contacted" in problems
    assert any(p.startswith("missing:") for p in problems)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (("3:00 pm", "3:30 pm"), "numbers not in the facts: 3:30"),
        (("call 911", "visit http://help.example to"), "contains a link"),
        (
            ("TrailMate has not contacted anyone else.", "We have contacted the park."),
            None,
        ),
    ],
)
def test_alert_changes_are_caught(change: tuple[str, str], problem: str | None) -> None:
    text = ALERT_GOOD.replace(*change)
    problems = alert_check(text)
    assert problems
    if problem:
        assert problem in problems


def test_alert_too_long_is_rejected() -> None:
    assert any(
        p.startswith("too long") for p in alert_check(ALERT_GOOD + " " + "x" * 200)
    )


def test_choose_falls_back_to_the_template() -> None:
    template = "Template message."
    good = check_text(ALERT_GOOD, ALERT_FACTS + " 911", max_chars=480)
    assert choose(ALERT_GOOD, template, good) == ALERT_GOOD
    bad = check_text("Rangers have been notified.", ALERT_FACTS, max_chars=480)
    assert choose("Rangers have been notified.", template, bad) == template
    assert choose(None, template, None) == template  # model failed or timed out


# ---- Reviewer AI check (prompts/reviewer_check_v1.md) ----------------------------------
PLAN = """Jul 15: Mist Trail to top of Vernal Fall, 2.96 mi, 1186 ft climb, 8:00 am to 10:05 am.
Reason: "An easy, flat walk to warm up." Gear: water, sunscreen.
Conditions: 45% chance of rain after 1 pm."""


def test_reviewer_good_json_is_read() -> None:
    answer = (
        '{"problems": [{"what": "Reason calls it an easy, flat walk, but it has 1186 ft of '
        'climbing.", "where": "Mist Trail to top of Vernal Fall"}]}'
    )
    assert parse_reviewer_problems(answer, PLAN) == [
        {
            "what": "Reason calls it an easy, flat walk, but it has 1186 ft of climbing.",
            "where": "Mist Trail to top of Vernal Fall",
        }
    ]


def test_reviewer_empty_list_is_fine() -> None:
    assert parse_reviewer_problems('{"problems": []}', PLAN) == []


@pytest.mark.parametrize(
    "answer",
    [
        "The plan looks good!",  # not JSON
        '{"issues": []}',  # wrong key
        '{"problems": [{"what": "x"}]}',  # missing "where"
        '{"problems": [{"what": "It climbs 1,500 ft.", "where": "Mist Trail"}]}',  # made up
    ],
)
def test_reviewer_bad_answers_are_ignored(answer: str) -> None:
    assert parse_reviewer_problems(answer, PLAN) is None


# ---- Helpers and prompt files ----------------------------------------------------------
def test_numbers_are_compared_one_standard_way() -> None:
    assert numbers_in("1,186 ft, 2.96 mi, 45%, 3:00 pm, 2027-07-15, 4.0 mi") == {
        "1186",
        "2.96",
        "45",
        "3:00",
        "2027-07-15",
        "4",
    }


@pytest.mark.parametrize(
    "name",
    ["safety_explanation_v1.md", "late_hiker_alert_v1.md", "reviewer_check_v1.md"],
)
def test_prompt_files_state_the_key_rules(name: str) -> None:
    text = (PROMPTS / name).read_text(encoding="utf-8").lower()
    assert "## system" in text and "## user (template)" in text
    assert (
        "llm/policy.py" in text
    )  # model settings come from the shared runner's policy
    assert "text_guard" in text or "guard" in text
    # Tells the model to ignore instructions hidden inside the data.
    assert "instruction" in text
