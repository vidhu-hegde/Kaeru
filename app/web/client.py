"""A small client for the TrailMate web API (docs/api.md), used by the Streamlit pages.

The Streamlit server talks to the API server to server, so the browser never sees the API, its
session cookie or its CSRF token (no CORS). The session token is kept in this object and sent
by hand on every call, because httpx would not send a `Secure` cookie over the plain-http link
inside Docker.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

COOKIE = "trailmate_session"
CSRF_HEADER = "X-CSRF-Token"


class ApiProblem(Exception):
    """The API said no. `message` is plain words from the API, safe to show to the user."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class ApiClient:
    """One per browser session. Holds that user's session token and CSRF token."""

    def __init__(self, base_url: str = "", http: httpx.Client | None = None) -> None:
        self.http = http or httpx.Client(base_url=base_url, timeout=60.0)
        self.token: str | None = None
        self.csrf: str | None = None
        self.user_id: str | None = None
        self.display_name: str = ""

    # ---- plumbing -----------------------------------------------------------------------
    @property
    def signed_in(self) -> bool:
        return self.token is not None

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        headers: dict[str, str] = {}
        if self.token:
            headers["Cookie"] = f"{COOKIE}={self.token}"
        if method != "GET" and self.csrf:
            headers[CSRF_HEADER] = self.csrf
        try:
            r = self.http.request(method, path, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise ApiProblem(
                503,
                "api_unreachable",
                "The app's server is not answering. Try again soon.",
            ) from e
        finally:
            self.http.cookies.clear()  # the token above is the only session we send
        if r.status_code >= 400:
            if r.status_code == 401 and path != "/api/v1/auth/login":
                self._forget()  # the session ended: the page shows the sign-in form again
            try:
                err = r.json()["error"]
                code, message = err["code"], err["message"]
            except (ValueError, KeyError, TypeError):
                code, message = "error", "Something went wrong."
            raise ApiProblem(r.status_code, code, message)
        token = r.cookies.get(COOKIE)
        if token:
            self.token = token
        return r.json() if r.content else None

    def _forget(self) -> None:
        self.token = self.csrf = self.user_id = None
        self.display_name = ""

    def _signed_in_as(self, data: dict[str, Any]) -> dict[str, Any]:
        self.user_id = data["user_id"]
        self.csrf = data["csrf_token"]
        self.display_name = data.get("display_name", "")
        return data

    # ---- accounts -----------------------------------------------------------------------
    def sign_up(self, email: str, password: str, display_name: str) -> dict[str, Any]:
        body = {"email": email, "password": password, "display_name": display_name}
        return self._signed_in_as(self._call("POST", "/api/v1/auth/signup", body))

    def log_in(self, email: str, password: str) -> dict[str, Any]:
        body = {"email": email, "password": password}
        return self._signed_in_as(self._call("POST", "/api/v1/auth/login", body))

    def log_out(self) -> None:
        try:
            self._call("POST", "/api/v1/auth/logout")
        finally:
            self._forget()

    def status(self) -> dict[str, Any]:
        return self._call("GET", "/api/v1/status")

    # ---- profile ------------------------------------------------------------------------
    def profile(self) -> dict[str, Any]:
        return self._call("GET", "/api/v1/me/profile")

    def save_profile(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._call("PUT", "/api/v1/me/profile", body)

    def delete_account(self, password: str) -> None:
        self._call("DELETE", "/api/v1/me", {"password": password})
        self._forget()

    # ---- trips --------------------------------------------------------------------------
    def trips(self) -> list[dict[str, Any]]:
        return self._call("GET", "/api/v1/trips")["trips"]

    def new_trip(self) -> dict[str, Any]:
        return self._call("POST", "/api/v1/trips")

    def trip(self, trip_id: str) -> dict[str, Any]:
        return self._call("GET", f"/api/v1/trips/{_p(trip_id)}")

    def events(self, trip_id: str) -> list[dict[str, Any]]:
        return self._call("GET", f"/api/v1/trips/{_p(trip_id)}/events")["events"]

    def send_message(self, trip_id: str, message: str) -> dict[str, Any]:
        return self._post(trip_id, "messages", {"message": message})

    def booking_email(self, trip_id: str, email_text: str) -> dict[str, Any]:
        return self._post(trip_id, "booking-email", {"email_text": email_text})

    def confirm(
        self,
        trip_id: str,
        confirmed_fields: list[str],
        corrections: dict[str, Any] | None = None,
        cancel: bool = False,
    ) -> dict[str, Any]:
        body = {
            "confirmed_fields": confirmed_fields,
            "corrections": corrections or {},
            "cancel": cancel,
        }
        return self._post(trip_id, "confirm", body)

    def replan(self, trip_id: str, reason: str = "") -> dict[str, Any]:
        return self._post(trip_id, "replan", {"reason": reason})

    def resolve(self, trip_id: str, choice: str, reason: str = "") -> dict[str, Any]:
        return self._post(
            trip_id, "escalation/resolve", {"choice": choice, "reason": reason}
        )

    def start_hike(self, trip_id: str, hike_ref: str) -> dict[str, Any]:
        return self._post(trip_id, f"hikes/{_p(hike_ref)}/start")

    def check_in(self, trip_id: str, hike_ref: str) -> dict[str, Any]:
        return self._post(trip_id, f"hikes/{_p(hike_ref)}/check-in")

    def extend(
        self, trip_id: str, hike_ref: str, new_return_iso: str
    ) -> dict[str, Any]:
        return self._post(
            trip_id, f"hikes/{_p(hike_ref)}/extend", {"new_return": new_return_iso}
        )

    def finish(self, trip_id: str) -> dict[str, Any]:
        return self._post(trip_id, "finish")

    def cancel(self, trip_id: str) -> dict[str, Any]:
        return self._post(trip_id, "cancel")

    def _post(self, trip_id: str, action: str, body: Any = None) -> dict[str, Any]:
        return self._call("POST", f"/api/v1/trips/{_p(trip_id)}/{action}", body)


def _p(part: str) -> str:
    """One path segment, escaped (hike refs contain '|')."""
    return quote(part, safe="")
