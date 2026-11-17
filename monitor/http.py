"""A small HTTP interface (port) with a real adapter (httpx) and, in tests, a fake one."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .errors import NetworkError


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]  # keys in lower case
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.body)


class HttpClient(Protocol):
    def get(
        self,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """Raises NetworkError when no answer arrives."""
        ...


class HttpxClient:
    """The real adapter. No redirects are followed and nothing is retried here: the polite
    client above it decides what to do with every answer."""

    def __init__(self, timeout_seconds: float = 20.0) -> None:
        self._client = httpx.Client(timeout=timeout_seconds, follow_redirects=False)

    def get(self, url, params=None, headers=None) -> HttpResponse:
        try:
            r = self._client.get(url, params=params, headers=headers)
        except httpx.TransportError as err:  # timeouts, resets, DNS
            raise NetworkError(f"{type(err).__name__}: {err}") from err
        return HttpResponse(
            status=r.status_code,
            headers={k.lower(): v for k, v in r.headers.items()},
            body=r.content,
        )

    def close(self) -> None:
        self._client.close()
