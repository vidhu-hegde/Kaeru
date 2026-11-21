"""One user's Intake conversation: what to ask next, taking answers, and changing them.

**Changing one answer never loses the others.** When an answer changes:
  - every other answer is checked again with the new one;
  - only answers that are no longer valid are cleared and asked again (e.g. a new park clears
    the campground; shorter dates clear "fewest nights" if it no longer fits);
  - answers to questions that stop applying are KEPT, just not used. Switching from an RV to
    a tent hides the length question; switching back brings the old answer back.

The whole state is plain JSON (`SessionState`), so it can be saved and a restart resumes at
the next unanswered question (the memory task stores it).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from .data import PARK_TIMEZONES, campgrounds, campgrounds_in
from .models import (
    Choice,
    Contact,
    IntakeResult,
    Provenance,
    Question,
    QuietHours,
    UserProfile,
    Watch,
    WatchFilters,
)
from .questions import (
    BY_ID,
    QUESTIONS,
    RECENT_CLIMB,
    RECENT_MILES,
    SITE_MAPPING,
    VEHICLE_LENGTH,
    AnswerError,
    Ctx,
    Spec,
    check_email,
    nights,
    parse_date,
    phone_e164,
    watching,
)

REVIEW = "review"
SOURCE = "intake (user answers)"
QUIET_START, QUIET_END = time(22, 0), time(7, 0)


@dataclass
class SessionState:
    """Everything Intake remembers about one trip's conversation. JSON-friendly."""

    trip_id: str
    user_id: str
    answers: dict[str, Any] = field(default_factory=dict)
    # Question id -> the latest warning for that answer.
    warnings: dict[str, str] = field(default_factory=dict)
    reopened: str | None = None  # a question the user asked to change
    confirmed: bool = False  # the user said "Looks good, save it" after the last change
    started: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "trip_id": self.trip_id,
            "user_id": self.user_id,
            "answers": dict(self.answers),
            "warnings": dict(self.warnings),
            "reopened": self.reopened,
            "confirmed": self.confirmed,
            "started": self.started,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionState:
        return cls(**data)


@dataclass(frozen=True)
class Step:
    """What happened to one message."""

    accepted: bool
    error: str | None = None
    warning: str | None = None
    # Answers that must be asked again because of this change.
    cleared: tuple[str, ...] = ()


class IntakeSession:
    def __init__(self, state: SessionState, now: datetime) -> None:
        self.state = state
        self.now = now

    # ---- reading the state -------------------------------------------------------------
    @property
    def ctx(self) -> Ctx:
        return Ctx(self.state.answers, self.now.date())

    def applies(self, spec: Spec) -> bool:
        if (
            spec.optional
            and spec.id != self.state.reopened
            and spec.id not in self.state.answers
        ):
            return False
        return spec.applies(self.ctx)

    def current(self) -> str:
        """The id of the question to ask now, or REVIEW when everything is answered."""
        if self.state.reopened:
            return self.state.reopened
        for spec in QUESTIONS:
            if (
                not spec.optional
                and spec.id not in self.state.answers
                and spec.applies(self.ctx)
            ):
                return spec.id
        return REVIEW

    def is_complete(self) -> bool:
        return self.state.confirmed and self.current() == REVIEW

    # ---- changing the state ------------------------------------------------------------
    def answer(self, qid: str, raw: Any) -> Step:
        """Answer the question being asked now."""
        if qid != self.current():
            return Step(False, error="Please answer the question on screen first.")
        if qid == REVIEW:
            return self._review(raw)
        spec = BY_ID[qid]
        try:
            value = self._parse(spec, raw)
            warning = spec.validate(value, self.ctx) if spec.validate else None
        except AnswerError as err:
            return Step(False, error=str(err))
        self.state.answers[qid] = value
        self._set_warning(qid, warning)
        self.state.reopened = None
        self.state.confirmed = False
        return Step(True, warning=warning, cleared=self._recheck(changed=qid))

    def change(self, qid: str) -> Step:
        """The user tapped Change next to an answer: ask that question again."""
        spec = BY_ID.get(qid)
        if spec is None or not spec.applies(self.ctx):
            return Step(False, error="That answer can't be changed right now.")
        self.state.reopened = qid
        self.state.confirmed = False
        return Step(True)

    def _review(self, raw: Any) -> Step:
        text = str(raw).strip().lower()
        if text in ("save", "looks good, save it", "yes", "looks good"):
            self.state.confirmed = True
            return Step(True)
        if text.startswith("change"):
            return self.change(text.removeprefix("change").strip(" :"))
        return Step(
            False, error="Tap 'Looks good, save it', or Change next to an answer."
        )

    def _recheck(self, changed: str) -> tuple[str, ...]:
        """Check every other answer again; clear only the ones that are no longer valid."""
        cleared: list[str] = []
        again = True
        while again:  # clearing one answer can make another one invalid
            again = False
            for spec in QUESTIONS:
                if spec.id == changed or spec.id not in self.state.answers:
                    continue
                if not spec.applies(self.ctx) or spec.validate is None:
                    continue  # hidden answers are kept, untouched
                try:
                    warning = spec.validate(self.state.answers[spec.id], self.ctx)
                except AnswerError:
                    del self.state.answers[spec.id]
                    self.state.warnings.pop(spec.id, None)
                    cleared.append(spec.id)
                    again = True
                else:
                    self._set_warning(spec.id, warning)
        return tuple(cleared)

    def _set_warning(self, qid: str, warning: str | None) -> None:
        if warning:
            self.state.warnings[qid] = warning
        else:
            self.state.warnings.pop(qid, None)

    # ---- reading an answer -------------------------------------------------------------
    def _parse(self, spec: Spec, raw: Any) -> Any:
        kind = spec.kind
        if kind == "text":
            return str(raw).strip()
        if kind == "phone":
            return phone_e164(raw)
        if kind == "email":
            return check_email(raw)
        if kind == "date":
            return parse_date(raw)
        if kind == "multi":
            return self._parse_multi(spec, raw)
        if spec.id == "sleeping":
            return self._parse_sleeping(spec, raw)
        value = self._match_choice(spec, raw)
        return int(value) if spec.id in ("min_nights", "people") else value

    def _match_choice(self, spec: Spec, raw: Any) -> str:
        text = str(raw).strip()
        choices = spec.choice_list(self.ctx)
        for i, c in enumerate(choices, start=1):
            if text.casefold() in (c.value.casefold(), c.label.casefold(), str(i)):
                return c.value
        raise AnswerError("Please pick one of the choices.")

    def _parse_multi(self, spec: Spec, raw: Any) -> list[int]:
        items = raw if isinstance(raw, list | tuple) else str(raw).split(",")
        picked: set[int] = set()
        for item in items:
            if not str(item).strip():
                continue
            value = self._match_choice(spec, item)
            if value == "either":
                picked |= {
                    c.campground_id for c in campgrounds_in(self.state.answers["park"])
                }
            else:
                picked.add(int(value))
        if not picked:
            raise AnswerError("Please pick at least one campground.")
        return sorted(picked)

    def _parse_sleeping(self, spec: Spec, raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            sleep = self._match_choice(spec, raw.get("sleep", ""))
            return {"sleep": sleep, "accessible": bool(raw.get("accessible"))}
        parts = [p.strip() for p in str(raw).replace("+", ",").split(",")]
        accessible = any("accessible" in p.lower() for p in parts[1:])
        return {"sleep": self._match_choice(spec, parts[0]), "accessible": accessible}

    # ---- what the app shows ------------------------------------------------------------
    def question(self) -> Question:
        qid = self.current()
        if qid == REVIEW:
            return self._review_question()
        spec = BY_ID[qid]
        return Question(
            id=spec.id,
            text=spec.question_text(self.ctx),
            kind=spec.kind,  # type: ignore[arg-type]
            choices=tuple(spec.choice_list(self.ctx)),
            checkbox=spec.checkbox,
            note=spec.note,
        )

    def _review_question(self) -> Question:
        lines = [f"- {label}: {shown}" for _, label, shown in self.summary()]
        text = "Here's everything you told us. Does it look right?\n" + "\n".join(lines)
        choices = [Choice(value="save", label="Looks good, save it")] + [
            Choice(value=f"change {qid}", label=f"Change: {label}")
            for qid, label, _ in self.summary()
            if qid
        ]
        return Question(id=REVIEW, text=text, kind="review", choices=tuple(choices))

    def summary(self) -> list[tuple[str, str, str]]:
        """(question id, short label, answer as shown) for the review screen."""
        rows: list[tuple[str, str, str]] = []
        for spec in QUESTIONS:
            if spec.optional:
                continue
            if spec.id in self.state.answers and spec.applies(self.ctx):
                rows.append((spec.id, _LABELS.get(spec.id, spec.id), self._shown(spec)))
        if watching(self.ctx) and "self_email" in self.state.answers:
            quiet = self.state.answers.get("night_alerts", "quiet") == "quiet"
            rows.append(
                (
                    "night_alerts",
                    "Night alerts",
                    "No campsite texts 10 pm to 7 am (emails still arrive)"
                    if quiet
                    else "Texts anytime",
                )
            )
            rows.append(("nickname", "Trip name", self.nickname()))
        band = self.fitness_band_text()
        if band:
            # Worked out from the answers, so it has no Change button of its own.
            rows.append(("", "Hikes we'll plan", band))
        return rows

    def _shown(self, spec: Spec) -> str:
        value = self.state.answers[spec.id]
        if spec.id == "campgrounds":
            return " and ".join(campgrounds()[i].name for i in value)
        if spec.id in ("arrive", "leave"):
            d = date.fromisoformat(value)
            return f"{d:%a} {d:%b} {d.day}, {d.year}"
        if spec.id == "sleeping":
            label = self._label(spec, value["sleep"])
            return label + (
                " (wheelchair-accessible site)" if value["accessible"] else ""
            )
        if spec.kind in ("text", "phone", "email"):
            return str(value)
        return self._label(spec, str(value))

    def _label(self, spec: Spec, value: str) -> str:
        for c in spec.choice_list(self.ctx):
            if c.value == value:
                return c.label
        return value

    def nickname(self) -> str:
        if self.state.answers.get("nickname"):
            return str(self.state.answers["nickname"])
        ids = self.state.answers.get("campgrounds") or []
        names = [campgrounds()[i].name for i in ids]
        place = " or ".join(names) if names else "My trip"
        a, d = self.state.answers.get("arrive"), self.state.answers.get("leave")
        if not (a and d):
            return place
        start, end = date.fromisoformat(a), date.fromisoformat(d)
        days = (
            f"{start:%b} {start.day}–{end.day}"
            if start.month == end.month
            else f"{start:%b} {start.day}–{end:%b} {end.day}"
        )
        return f"{place}, {days}"

    def fitness_band_text(self) -> str | None:
        """The band in plain words (QUESTIONS.md, Fitness mapping). Safety's rule decides it;
        this only shows it, so the user knows what to expect."""
        a = self.state.answers
        if "fitness" not in a or "experience" not in a:
            return None
        ladder = [50, 100, 150, 200, None]
        start = {"beginner": 0, "moderate": 1, "good": 2, "very_good": 4}[a["fitness"]]
        step = start
        if a["experience"] == "rarely" and step > 0:
            step -= 1  # one step down; beginners stay at 50, very_good goes to 200
        miles = RECENT_MILES.get(a.get("recent_miles", "none"))
        climb = RECENT_CLIMB.get(a.get("recent_climb", "not_sure"))
        if step != 4 and miles and climb:
            score = (2 * climb * miles) ** 0.5
            band = ladder[step]
            if band is not None and score > band:
                # One step up at most; only very_good has no limit.
                step = min(step + 1, 3)
        return {
            0: "We'll plan easy hikes.",
            1: "We'll plan hikes up to moderate.",
            2: "We'll plan hikes up to moderately hard.",
            3: "We'll plan hikes up to hard.",
            4: "We'll plan hikes of any difficulty.",
        }[step]

    # ---- the outputs -------------------------------------------------------------------
    def result(self, reply: str) -> IntakeResult:
        complete = self.is_complete()
        return IntakeResult(
            reply=reply,
            question=None if complete else self.question(),
            complete=complete,
            has_booking=self.state.answers.get("has_booking") == "yes",
            profile=self.profile(),
            contacts=self.contacts(),
            watch=self.watch(),
            warnings=tuple(dict.fromkeys(self.state.warnings.values())),
        )

    def _prov(self) -> Provenance:
        return Provenance(source=SOURCE, fetched_at=self.now)

    def profile(self) -> UserProfile | None:
        a = self.state.answers
        if not all(k in a for k in ("name", "experience", "fitness", "recent_miles")):
            return None
        climb = a.get("recent_climb") if a["recent_miles"] != "none" else None
        return UserProfile(
            user_id=self.state.user_id,
            display_name=a["name"],
            experience=a["experience"],
            fitness_level=a["fitness"],
            recent_longest_miles=RECENT_MILES[a["recent_miles"]],
            recent_climb_ft=RECENT_CLIMB.get(climb) if climb else None,
            provenance=self._prov(),
        )

    def contacts(self) -> tuple[Contact, ...]:
        a, uid = self.state.answers, self.state.user_id
        out: list[Contact] = []
        # The user's own contact: everyone is asked for a phone and an email. Email is the
        # channel that reaches people now (a Twilio trial can't send our alerts, #84), so the
        # check-in reminder needs it even without a campsite watch. A conversation saved before
        # #84 may have no email: the contact is kept with none (never dropped), and the
        # Orchestrator warns at Start when a contact has no email (Vidhatri, #84).
        if "self_phone" in a:
            out.append(
                Contact(
                    contact_id=f"{uid}-self",
                    user_id=uid,
                    role="self",
                    name=a.get("name", "me"),
                    phone=a["self_phone"],
                    email=a.get("self_email"),
                    provenance=self._prov(),
                )
            )
        for n in (1, 2):
            keys = [f"ec{n}_{k}" for k in ("name", "relationship", "phone", "informed")]
            if n == 2 and a.get("add_second") != "yes":
                continue
            if all(k in a for k in keys):
                name, relationship, phone, informed = (a[k] for k in keys)
                out.append(
                    Contact(
                        contact_id=f"{uid}-ec{n}",
                        user_id=uid,
                        role="emergency",
                        name=name,
                        relationship=relationship,
                        phone=phone,
                        # Where the late-hiker alert goes (#84). Always asked now; a contact
                        # saved before #84 is kept with none, never dropped (see above).
                        email=a.get(f"ec{n}_email"),
                        informed=informed == "yes",
                        provenance=self._prov(),
                    )
                )
        return tuple(out)

    def watch(self) -> Watch | None:
        a = self.state.answers
        if not watching(self.ctx):
            return None
        needed = (
            "park",
            "campgrounds",
            "arrive",
            "leave",
            "people",
            "sleeping",
            "self_phone",
        )
        if not all(k in a for k in needed) or (
            "min_nights" not in a and (nights(self.ctx) or 0) > 1
        ):
            return None
        sleep = a["sleeping"]["sleep"]
        site_types, equipment = SITE_MAPPING[sleep]
        length = None
        if sleep != "tent":
            if "vehicle_length" not in a:
                return None
            length = VEHICLE_LENGTH[a["vehicle_length"]]
        quiet = a.get("night_alerts", "quiet") == "quiet"
        return Watch(
            watch_id=f"w-{self.state.trip_id}",
            trip_id=self.state.trip_id,
            nickname=self.nickname(),
            campground_ids=tuple(a["campgrounds"]),
            start_date=date.fromisoformat(a["arrive"]),
            end_date=date.fromisoformat(a["leave"]),
            min_nights=int(a.get("min_nights", 1))
            if (nights(self.ctx) or 0) > 1
            else 1,
            filters=WatchFilters(
                site_types=site_types,
                min_people=int(a["people"]),
                accessible=True if a["sleeping"]["accessible"] else None,
                equipment=equipment,
                vehicle_length_ft=length,
            ),
            contact_ref=f"{self.state.user_id}-self",
            quiet_hours=(
                QuietHours(
                    start=QUIET_START, end=QUIET_END, timezone=PARK_TIMEZONES[a["park"]]
                )
                if quiet
                else None
            ),
            active=True,
            provenance=self._prov(),
        )


_LABELS = {
    "name": "Name",
    "park": "Park",
    "has_booking": "Campsite",
    "campgrounds": "Campground",
    "arrive": "Arrive",
    "leave": "Leave",
    "min_nights": "Fewest nights",
    "people": "People",
    "sleeping": "Sleeping in",
    "vehicle_length": "Vehicle length",
    "self_phone": "Your mobile",
    "self_email": "Your email",
    "experience": "How often you hike",
    "fitness": "Fitness",
    "recent_miles": "Longest recent hike",
    "recent_climb": "Its uphill",
    "ec1_name": "Emergency contact",
    "ec1_relationship": "Relationship",
    "ec1_phone": "Their mobile",
    "ec1_email": "Their email",
    "ec1_informed": "Told them",
    "add_second": "Second contact",
    "ec2_name": "Second contact",
    "ec2_relationship": "Relationship",
    "ec2_phone": "Their mobile",
    "ec2_email": "Their email",
    "ec2_informed": "Told them",
}
