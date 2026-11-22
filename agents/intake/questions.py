"""The Intake questions (agents/intake/QUESTIONS.md), as code.

Each question says when it is asked, how an answer is read, and the check that guards it.
Checks are code, never an LLM (CLAUDE.md). A check that fails raises `AnswerError` with a
plain-words message, and the same question is asked again.

Answers are stored as plain JSON values (strings, numbers, lists, small dicts), so the memory
task can save them as they are and a restart picks up where the user left off.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .data import PARK_NAMES, campgrounds, campgrounds_in
from .models import Choice

Answers = Mapping[str, Any]

MAX_NIGHTS = 4  # proposal: trips of 1 to 4 nights
MAX_NICKNAME = 40


class AnswerError(ValueError):
    """The answer didn't pass a check. The message is shown to the user as is."""


@dataclass(frozen=True)
class Ctx:
    answers: Answers
    today: date

    def get(self, key: str, default: Any = None) -> Any:
        return self.answers.get(key, default)


@dataclass(frozen=True)
class Spec:
    id: str
    section: str
    text: str | Callable[[Ctx], str]
    kind: str  # choice | multi | text | phone | email | date
    choices: Callable[[Ctx], list[Choice]] | None = None
    applies: Callable[[Ctx], bool] = lambda c: True
    # Returns a warning (or None); raises AnswerError when the answer doesn't pass.
    validate: Callable[[Any, Ctx], str | None] | None = None
    checkbox: str | None = None
    note: str | None = None
    optional: bool = False  # asked only when the user taps Change on the review screen
    depends_on: tuple[str, ...] = field(default_factory=tuple)

    def question_text(self, ctx: Ctx) -> str:
        return self.text(ctx) if callable(self.text) else self.text

    def choice_list(self, ctx: Ctx) -> list[Choice]:
        return self.choices(ctx) if self.choices else []


def _c(*pairs: tuple[str, str]) -> Callable[[Ctx], list[Choice]]:
    return lambda ctx: [Choice(value=v, label=label) for v, label in pairs]


# ---- shared helpers ---------------------------------------------------------------------
def watching(ctx: Ctx) -> bool:
    return ctx.get("has_booking") == "no"


def nights(ctx: Ctx) -> int | None:
    a, d = ctx.get("arrive"), ctx.get("leave")
    if not a or not d:
        return None
    return (date.fromisoformat(d) - date.fromisoformat(a)).days


def chosen_campgrounds(ctx: Ctx) -> list[int]:
    return [int(c) for c in ctx.get("campgrounds") or []]


def phone_e164(text: str) -> str:
    """US mobile numbers only (v1). Returns +1XXXXXXXXXX or raises AnswerError."""
    digits = re.sub(r"\D", "", str(text))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] in "01" or digits[3] in "01":
        raise AnswerError(
            "That doesn't look like a US mobile number. Please type 10 digits, like 207 555 0123."
        )
    return "+1" + digits


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def check_email(text: str) -> str:
    value = str(text).strip()
    if not EMAIL.match(value):
        raise AnswerError("That doesn't look like an email address. Please check it.")
    return value


def parse_date(text: str) -> str:
    """Accepts 2027-06-10 or 06/10/2027 (US order). Returns YYYY-MM-DD."""
    value = str(text).strip()
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)
    if m:
        try:
            return date(int(m[3]), int(m[1]), int(m[2])).isoformat()
        except ValueError:
            pass
    raise AnswerError("Please pick a date from the calendar.")


# ---- checks -----------------------------------------------------------------------------
def _v_name(value: Any, ctx: Ctx) -> None:
    if not str(value).strip():
        raise AnswerError("Please type a name.")
    if len(str(value).strip()) > 60:
        raise AnswerError("That's a bit long. Please use a shorter name.")


def _v_campgrounds(value: Any, ctx: Ctx) -> None:
    park = ctx.get("park")
    allowed = {c.campground_id for c in campgrounds_in(park)} if park else set()
    ids = [int(v) for v in value]
    if not ids or any(i not in allowed for i in ids):
        raise AnswerError(
            f"Please pick a campground in {PARK_NAMES.get(park, 'your park')}."
        )


def _season_problems(ctx: Ctx, days: list[date]) -> tuple[list[str], list[str]]:
    """(errors, warnings) for the chosen campgrounds on these days."""
    chosen = [campgrounds()[i] for i in chosen_campgrounds(ctx)]
    errors: list[str] = []
    warnings: list[str] = []
    if not chosen:
        return errors, warnings
    for day in days:
        seasons = {c.name: c.season_on(day) for c in chosen}
        if all(s == "closed" for s in seasons.values()):
            names = " and ".join(seasons)
            # From the closure that covers this day (any announced one, #94), not just the
            # next one, following back-to-back closures.
            reopens = [c.reopens_on(day) for c in chosen]
            if any(r is None for r in reopens):
                # A campground with no reopening date: never guess one.
                when = "The park hasn't said when it reopens."
            else:
                reopen = max(r for r in reopens if r is not None)
                when = f"It reopens on {reopen:%b} {reopen.day}, {reopen.year}."
            errors.append(
                f"{names} {'is' if len(seasons) == 1 else 'are'} closed on "
                f"{day:%b} {day.day}. {when} Please pick another day."
            )
            break
        for name, s in seasons.items():
            if s == "closed":
                warnings.append(
                    f"{name} is closed then, so only the other campground can open up."
                )
            elif s == "unknown":
                warnings.append(
                    "The park hasn't announced its dates for then yet. We'll keep watching, "
                    "but check with the park before you go."
                )
    return errors, sorted(set(warnings))


def _v_arrive(value: Any, ctx: Ctx) -> str | None:
    day = date.fromisoformat(parse_date(value))
    if day <= ctx.today:
        raise AnswerError("Please pick a day after today.")
    errors, warnings = _season_problems(ctx, [day])
    if errors:
        raise AnswerError(errors[0])
    return warnings[0] if warnings else None


def _v_leave(value: Any, ctx: Ctx) -> str | None:
    leave = date.fromisoformat(parse_date(value))
    arrive_text = ctx.get("arrive")
    if not arrive_text:
        return None  # checked again once the arrival day is known
    arrive = date.fromisoformat(arrive_text)
    span = (leave - arrive).days
    if span < 1:
        raise AnswerError("Please pick a day after you arrive.")
    if span > MAX_NIGHTS:
        raise AnswerError("TrailMate plans trips of up to 4 nights for now.")
    trip_nights = [arrive + timedelta(days=i) for i in range(span)]
    errors, warnings = _season_problems(ctx, trip_nights)
    if errors:
        raise AnswerError(errors[0])
    # Stay limits (park-wide). Intake can only check THIS trip (QUESTIONS.md, "Stay limits").
    for cid in chosen_campgrounds(ctx):
        cg = campgrounds()[cid]
        peak = [cg.in_peak(n) for n in trip_nights]
        # None = the data doesn't cover that year: treat it as peak, the stricter limit.
        in_peak = any(p is not False for p in peak)
        limit = cg.peak_nights if in_peak else cg.year_nights
        if span > limit:
            raise AnswerError(f"{cg.name} allows at most {limit} nights then.")
        if in_peak:
            where = (
                "all your stays in Yosemite Valley and Wawona"
                if cg.peak_scope == "valley_and_wawona"
                else f"all your stays at {PARK_NAMES[cg.park_code].replace(' National Park', '')} campgrounds"
            )
            warnings.append(
                f"The park allows {cg.peak_nights} nights in peak season, counting {where}."
            )
    return " ".join(sorted(set(warnings))) or None


def _v_min_nights(value: Any, ctx: Ctx) -> None:
    n = nights(ctx)
    if n is not None and not 1 <= int(value) <= n:
        raise AnswerError(f"Please pick between 1 and {n} nights.")


def _v_people(value: Any, ctx: Ctx) -> None:
    cap = max((campgrounds()[i].max_people for i in chosen_campgrounds(ctx)), default=6)
    if not 1 <= int(value) <= cap:
        raise AnswerError(
            f"Most sites hold {cap} people. Larger groups need a group site or more than one site."
        )


def _v_vehicle_length(value: Any, ctx: Ctx) -> str | None:
    if value == "not_sure":
        return (
            "Some sites may be too short for your vehicle. Check the site's length before "
            "you book."
        )
    if value == "over_35":
        return "Only a few sites fit vehicles this long, so openings may be rare."
    return None


def _v_self_phone(value: Any, ctx: Ctx) -> None:
    phone_e164(value)


def _v_email(value: Any, ctx: Ctx) -> None:
    check_email(value)


def _v_contact_phone(n: int) -> Callable[[Any, Ctx], None]:
    def check(value: Any, ctx: Ctx) -> None:
        phone = phone_e164(value)
        if ctx.get("self_phone") and phone == phone_e164(ctx.get("self_phone")):
            raise AnswerError(
                "That's your own number. Please give your contact's number."
            )
        if (
            n == 2
            and ctx.get("ec1_phone")
            and phone == phone_e164(ctx.get("ec1_phone"))
        ):
            raise AnswerError("That's the same number as your first contact.")

    return check


def _v_contact_email(n: int) -> Callable[[Any, Ctx], None]:
    """An emergency contact's email: where the late-hiker alert goes (email is the live
    channel, #84), so it can't be the hiker's own address or the first contact's."""

    def check(value: Any, ctx: Ctx) -> None:
        email = check_email(value).lower()
        if ctx.get("self_email") and email == str(ctx.get("self_email")).lower():
            raise AnswerError(
                "That's your own email. Please give your contact's email, so the alert "
                "reaches someone who isn't on the hike."
            )
        if (
            n == 2
            and ctx.get("ec1_email")
            and email == str(ctx.get("ec1_email")).lower()
        ):
            raise AnswerError("That's the same email as your first contact.")

    return check


def _v_nickname(value: Any, ctx: Ctx) -> None:
    text = str(value).strip()
    if not 1 <= len(text) <= MAX_NICKNAME:
        raise AnswerError(
            f"Please keep the trip name between 1 and {MAX_NICKNAME} characters."
        )
    names = [ctx.get("name"), ctx.get("ec1_name"), ctx.get("ec2_name")]
    if (
        "@" in text
        or re.search(r"\d{7,}", re.sub(r"[\s().-]", "", text))
        or any(n and str(n).strip().lower() in text.lower() for n in names)
    ):
        # The nickname is the only Watch detail the Notifier's LLM sees (CLAUDE.md).
        raise AnswerError(
            "Please leave names, phone numbers and emails out of the trip name."
        )


# ---- the questions, in the order they are asked ------------------------------------------
def _campground_choices(ctx: Ctx) -> list[Choice]:
    found = campgrounds_in(ctx.get("park")) if ctx.get("park") else []
    return [Choice(value=str(c.campground_id), label=c.name) for c in found] + [
        Choice(value="either", label="Either one is fine")
    ]


def _min_night_choices(ctx: Ctx) -> list[Choice]:
    n = nights(ctx) or 1
    out = [
        Choice(value=str(i), label=f"{i} night" + ("s" if i > 1 else ""))
        for i in range(1, n)
    ]
    return out + [Choice(value=str(n), label="All of them")]


def _people_choices(ctx: Ctx) -> list[Choice]:
    cap = max((campgrounds()[i].max_people for i in chosen_campgrounds(ctx)), default=6)
    return [Choice(value=str(i), label=str(i)) for i in range(1, cap + 1)]


RELATIONSHIPS = _c(
    ("parent", "Parent"),
    ("partner", "Spouse or partner"),
    ("sibling", "Brother or sister"),
    ("other_family", "Other family"),
    ("friend", "Friend"),
    ("other", "Other"),
)


def _contact_questions(n: int) -> list[Spec]:
    second = n == 2

    def applies(ctx: Ctx) -> bool:
        return not second or ctx.get("add_second") == "yes"

    return [
        Spec(
            f"ec{n}_name",
            "contacts",
            (
                "Who should we contact if you don't check in after a hike? What's their name?"
                if not second
                else "What's your second contact's name?"
            ),
            "text",
            applies=applies,
            validate=_v_name,
            note="They'll only get this hike's plan, and we delete it after your trip.",
        ),
        Spec(
            f"ec{n}_relationship",
            "contacts",
            "How do you know them?",
            "choice",
            RELATIONSHIPS,
            applies=applies,
        ),
        Spec(
            f"ec{n}_phone",
            "contacts",
            "What's their mobile number?",
            "phone",
            applies=applies,
            validate=_v_contact_phone(n),
            depends_on=("self_phone",) + (("ec1_phone",) if second else ()),
        ),
        # Email is the channel that reaches people now (a Twilio trial can't send our
        # alerts, #84), so every emergency contact needs one.
        Spec(
            f"ec{n}_email",
            "contacts",
            "What's their email address? If you're late back from a hike, this is where we'll "
            "send the alert.",
            "email",
            applies=applies,
            validate=_v_contact_email(n),
            depends_on=("self_email",) + (("ec1_email",) if second else ()),
        ),
        Spec(
            f"ec{n}_informed",
            "contacts",
            "Have you told them they're your emergency contact?",
            "choice",
            _c(
                ("yes", "Yes, they know"),
                ("not_yet", "Not yet, I'll tell them before the trip"),
            ),
            applies=applies,
        ),
    ]


QUESTIONS: list[Spec] = [
    # 1. Your trip
    Spec("name", "trip", "What should we call you?", "text", validate=_v_name),
    Spec(
        "park",
        "trip",
        "Which park are you visiting?",
        "choice",
        _c(("yose", "Yosemite National Park"), ("acad", "Acadia National Park")),
    ),
    Spec(
        "has_booking",
        "trip",
        "Do you already have a campsite booked?",
        "choice",
        _c(
            ("yes", "Yes, I have a booking."),
            ("no", "No, I want TrailMate to watch for an opening."),
        ),
    ),
    Spec(
        "campgrounds",
        "trip",
        "Which campground would you like? You can pick more than one.",
        "multi",
        _campground_choices,
        applies=watching,
        validate=_v_campgrounds,
        note="Picking both gives you a better chance of getting a site.",
        depends_on=("park",),
    ),
    Spec(
        "arrive",
        "trip",
        "What day would you like to arrive?",
        "date",
        applies=watching,
        validate=_v_arrive,
        depends_on=("campgrounds",),
    ),
    Spec(
        "leave",
        "trip",
        "What day would you like to leave?",
        "date",
        applies=watching,
        validate=_v_leave,
        depends_on=("arrive", "campgrounds"),
    ),
    Spec(
        "min_nights",
        "trip",
        "If we can't find a site for the whole trip, what's the fewest nights you'd take?",
        "choice",
        _min_night_choices,
        applies=lambda c: watching(c) and (nights(c) or 0) > 1,
        validate=_v_min_nights,
        depends_on=("arrive", "leave"),
    ),
    Spec(
        "people",
        "trip",
        "How many people are staying at the campsite, including you?",
        "choice",
        _people_choices,
        applies=watching,
        validate=_v_people,
        depends_on=("campgrounds",),
    ),
    Spec(
        "sleeping",
        "trip",
        "What will you be sleeping in?",
        "choice",
        _c(
            ("tent", "A tent"),
            ("van", "A camper van or pickup camper"),
            ("rv", "An RV or motorhome"),
            ("trailer", "A trailer or pop-up"),
            ("fifth_wheel", "A fifth wheel"),
        ),
        applies=watching,
        checkbox="I need a wheelchair-accessible site.",
    ),
    Spec(
        "vehicle_length",
        "trip",
        "About how long is your vehicle or trailer?",
        "choice",
        _c(
            ("under_20", "Under 20 ft"),
            ("20_24", "20–24 ft"),
            ("25_30", "25–30 ft"),
            ("31_35", "31–35 ft"),
            ("over_35", "Over 35 ft"),
            ("not_sure", "I'm not sure"),
        ),
        applies=lambda c: (
            watching(c) and (c.get("sleeping") or {}).get("sleep") not in (None, "tent")
        ),
        validate=_v_vehicle_length,
    ),
    Spec(
        "self_phone",
        "trip",
        # Asked of everyone, for texts on a paid SMS account (Supriya, #29). Email is the only
        # live channel for now (#84), so the question never promises a text (Francesca, #97).
        lambda c: (
            "What's your mobile number? Alerts come by email for now. We keep your number so "
            "we can also text you about a campsite opening and remind you to check in after "
            "each hike once texts are turned on."
            if watching(c)
            else "What's your mobile number? Alerts come by email for now. We keep your "
            "number so we can also text you a reminder to check in after each hike once "
            "texts are turned on."
        ),
        "phone",
        validate=_v_self_phone,
        depends_on=("has_booking",),
    ),
    # Asked of everyone: email is the channel that reaches people now (a Twilio trial can't
    # send our alerts, #84), so people with a booking need it for check-in reminders too.
    Spec(
        "self_email",
        "trip",
        lambda c: (
            "What's your email address? We'll email you when we find a campsite opening, "
            "and remind you to check in after each hike."
            if watching(c)
            else "What's your email address? We'll email you a reminder to check in after "
            "each hike."
        ),
        "email",
        validate=_v_email,
        depends_on=("has_booking",),
    ),
    # 2. Your hiking
    Spec(
        "experience",
        "hiking",
        "How often do you go hiking?",
        "choice",
        _c(
            ("rarely", "Rarely or never"),
            ("few_per_year", "A few times a year"),
            ("monthly", "Once or twice a month"),
            ("weekly", "Every week or more"),
        ),
    ),
    Spec(
        "fitness",
        "hiking",
        "How would you describe your fitness right now?",
        "choice",
        _c(
            ("beginner", "I prefer short, easy walks."),
            ("moderate", "I can walk a few miles comfortably."),
            ("good", "I can handle longer walks and some hills."),
            ("very_good", "I'm comfortable on long, hard hikes."),
        ),
    ),
    Spec(
        "recent_miles",
        "hiking",
        "What's the longest hike you've done in the last 6 months?",
        "choice",
        _c(
            ("under_2", "Under 2 miles"),
            ("2_5", "2–5 miles"),
            ("5_8", "5–8 miles"),
            ("8_12", "8–12 miles"),
            ("over_12", "More than 12 miles"),
            ("none", "I haven't hiked in the last 6 months"),
        ),
    ),
    Spec(
        "recent_climb",
        "hiking",
        "About how much uphill did that hike have?",
        "choice",
        _c(
            ("flat", "Mostly flat"),
            ("small", "Some small hills"),
            ("long", "A long climb (about 1,000–2,000 ft)"),
            ("big", "A big climb (more than 2,000 ft)"),
            ("not_sure", "I'm not sure"),
        ),
        applies=lambda c: c.get("recent_miles") not in (None, "none"),
    ),
    # 3. Emergency contacts (one required, two at most)
    *_contact_questions(1),
    Spec(
        "add_second",
        "contacts",
        "Would you like to add a second emergency contact?",
        "choice",
        _c(("yes", "Yes"), ("no", "No")),
    ),
    *_contact_questions(2),
    # Settings with defaults: only asked if the user taps Change on the review screen.
    Spec(
        "night_alerts",
        "settings",
        # Quiet hours hold back texts only: a campsite email goes out right away at any hour
        # (notifier/policy.py), so the question says so (Francesca, #97).
        "Emails about campsite openings arrive right away, day or night. Once texts are "
        "turned on, can we text you about openings at night too?",
        "choice",
        _c(
            ("anytime", "Yes, text me anytime. Openings go fast."),
            ("quiet", "No texts between 10 pm and 7 am, just the email."),
        ),
        applies=watching,
        optional=True,
        note=(
            "This is only for campsite alerts. If you miss a hike check-in, we alert your "
            "emergency contacts right away, at any hour."
        ),
    ),
    Spec(
        "nickname",
        "settings",
        "Give this trip a short name so you can spot it in alerts.",
        "text",
        applies=watching,
        validate=_v_nickname,
        optional=True,
        depends_on=("name", "ec1_name", "ec2_name"),
    ),
]

BY_ID: dict[str, Spec] = {q.id: q for q in QUESTIONS}

# Numbers the planner and safety rules use (UserProfile). Each range uses its MIDDLE, not its
# top: the top overrates fitness (2 flat miles picked as "2-5 miles" would count as 5) and could
# move someone up to harder hikes (Supriya, #29). Open-ended answers use their lower bound, the
# cautious side. These only decide whether Safety's fitness band steps up one place.
RECENT_MILES = {
    "under_2": 1.0,  # middle of 0-2
    "2_5": 3.5,
    "5_8": 6.5,
    "8_12": 10.0,
    "over_12": 12.0,  # open-ended: lower bound
    "none": None,
}
RECENT_CLIMB = {
    "flat": 300,  # "mostly flat": a little up and down
    "small": 800,  # "some small hills": below a 1,000-2,000 ft long climb
    "long": 1500,  # middle of 1,000-2,000 ft
    "big": 2000,  # open-ended "more than 2,000 ft": lower bound
    "not_sure": None,
}
VEHICLE_LENGTH = {
    "under_20": 20,
    "20_24": 24,
    "25_30": 30,
    "31_35": 35,
    "over_35": 40,
    "not_sure": None,
}

# QUESTIONS.md "Site type mapping": (site types, equipment, any of).
TENT_EQUIPMENT = ("Tent", "SMALL TENT", "LARGE TENT OVER 9X12`")
SITE_MAPPING: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "tent": (
        ("STANDARD NONELECTRIC", "TENT ONLY NONELECTRIC", "WALK TO"),
        TENT_EQUIPMENT,
    ),
    "van": (
        ("STANDARD NONELECTRIC", "RV NONELECTRIC"),
        ("CARAVAN/CAMPER VAN", "PICKUP CAMPER"),
    ),
    "rv": (("STANDARD NONELECTRIC", "RV NONELECTRIC"), ("RV",)),
    "trailer": (("STANDARD NONELECTRIC", "RV NONELECTRIC"), ("Trailer", "POP UP")),
    "fifth_wheel": (("STANDARD NONELECTRIC", "RV NONELECTRIC"), ("FIFTH WHEEL",)),
}
