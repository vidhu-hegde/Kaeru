"""Shared data formats (the API between workstreams). See docs/contracts.md and CHANGELOG.md."""

from .alert import Alert
from .base import CAMPGROUND_NAMES, SCHEMA_VERSION, ContractModel, Provenance
from .check_in import CheckIn
from .conditions import Conditions
from .contact import Contact
from .event import Event
from .hike_plan import Hike, HikeDay, HikePlan
from .opening import Opening
from .reservation import Reservation
from .review_result import MAX_SEND_BACKS, ReviewResult
from .safety_result import RuleResult, SafetyResult
from .user_profile import UserProfile
from .watch import QuietHours, Watch, WatchFilters

# The 12 formats, by class name. The export script and the tests loop over this.
ALL_MODELS: dict[str, type[ContractModel]] = {
    cls.__name__: cls
    for cls in (
        Watch,
        Opening,
        Reservation,
        Conditions,
        HikePlan,
        SafetyResult,
        ReviewResult,
        UserProfile,
        Contact,
        CheckIn,
        Alert,
        Event,
    )
}

__all__ = [
    "ALL_MODELS",
    "CAMPGROUND_NAMES",
    "MAX_SEND_BACKS",
    "SCHEMA_VERSION",
    "Alert",
    "CheckIn",
    "Conditions",
    "Contact",
    "ContractModel",
    "Event",
    "Hike",
    "HikeDay",
    "HikePlan",
    "Opening",
    "Provenance",
    "QuietHours",
    "Reservation",
    "ReviewResult",
    "RuleResult",
    "SafetyResult",
    "UserProfile",
    "Watch",
    "WatchFilters",
]
