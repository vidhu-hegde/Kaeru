"""Errors the availability source can raise. The Orchestrator turns `AvailabilityBlocked` into
a paused watch and a message to the user (CLAUDE.md escalation rule)."""

from __future__ import annotations


class SourceError(Exception):
    """Something went wrong talking to the availability source."""


class NetworkError(SourceError):
    """The request never got an answer (connection reset, timeout, DNS)."""


class SourceUnavailable(SourceError):
    """The source keeps failing (5xx or no connection) even after retries. Data may be stale."""


class AvailabilityBlocked(SourceError):
    """We are rate limited or blocked. Stop polling, pause the watches and tell the user."""

    def __init__(self, message: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
