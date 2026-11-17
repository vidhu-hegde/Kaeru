"""Building blocks shared by every data format.

Rules that apply to ALL formats live here, so no format can forget them:
  - frozen: once created, a message cannot be changed (make a new one instead);
  - extra="forbid": a misspelled or unexpected field is an error, not silently ignored;
  - schema_version: must equal SCHEMA_VERSION (bump it, and write CHANGELOG.md, on any change);
  - provenance: where the data came from and when (CLAUDE.md: every value carries it);
  - datetimes must carry a timezone (a "naive" time is ambiguous, so it is rejected).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

SCHEMA_VERSION = "2.2.0"

# The four campgrounds we cover (Recreation.gov facility IDs, from data/clean/campgrounds.csv).
CAMPGROUND_NAMES = {
    232447: "Upper Pines",
    232449: "North Pines",
    232508: "Blackwoods",
    234674: "Seawall",
}
CampgroundId = Literal[232447, 232449, 232508, 234674]

NonEmptyStr = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]

# Curated trail IDs look like "yose-mist-vernal" or "acad-precipice" (data/clean/trails.csv).
TrailId = Annotated[str, StringConstraints(pattern=r"^(yose|acad)-[a-z0-9-]+$")]


class Part(BaseModel):
    """A small piece nested inside a format (not sent on its own): frozen, no extra fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Provenance(Part):
    """Where a piece of data came from and when it was fetched."""

    source: NonEmptyStr
    fetched_at: AwareDatetime


class ContractModel(Part):
    """Base class for the shared formats: adds schema_version and required provenance."""

    schema_version: Literal["2.2.0"] = SCHEMA_VERSION
    provenance: Provenance
