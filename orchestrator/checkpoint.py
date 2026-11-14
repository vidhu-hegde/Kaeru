"""Checkpointing: the graph's state is saved after every step so a trip can pause (waiting for
the user to confirm, say) and resume later, even after a restart.

LangGraph saves state with msgpack. It warns that unregistered types "will be blocked in a
future version", so every class we put into the state is listed here and the strict mode is
used. Add a class here whenever you put a new one into `PlanningState`.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from schemas import ALL_MODELS

from . import models
from .guard import Step
from .status import TripStatus


def _allowed() -> list[tuple[str, str]]:
    allowed = [(cls.__module__, cls.__name__) for cls in ALL_MODELS.values()]
    allowed += [
        (cls.__module__, cls.__name__)
        for cls in (
            models.Contact,
            models.Profile,
            models.IntakeResult,
            models.PendingConfirmation,
            models.Escalation,
            Step,
            TripStatus,
        )
    ]
    # Parts nested inside the shared formats are plain pydantic models too.
    from schemas import (
        ConfirmedFields,
        Hike,
        HikeDay,
        Provenance,
        QuietHours,
        RuleResult,
        WatchFilters,
    )
    from schemas.conditions import Closure

    allowed += [
        (cls.__module__, cls.__name__)
        for cls in (
            ConfirmedFields,
            Hike,
            HikeDay,
            Provenance,
            QuietHours,
            RuleResult,
            WatchFilters,
            Closure,
        )
    ]
    return allowed


def make_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=_allowed())


def in_memory_saver() -> InMemorySaver:
    return InMemorySaver(serde=make_serde())


def postgres_saver(database_url: str) -> Any:
    """A Postgres-backed checkpointer using the same serializer, so paused trips survive a
    restart. Creates its tables on first use. The caller owns the connection (close it on
    shutdown). Needs a running database, so it is only exercised by tests marked `live`."""
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row

    conn = psycopg.connect(database_url, autocommit=True, row_factory=dict_row)
    saver = PostgresSaver(conn, serde=make_serde())
    saver.setup()
    return saver
