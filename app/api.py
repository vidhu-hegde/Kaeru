"""The web API (docs/api.md): a thin layer over `orchestrator.service.Orchestrator`.

One endpoint per Orchestrator method and no logic of its own. What this file does add:

- **Who is asking.** `user_id` comes from the session cookie only, never from the body or the URL.
  Another user's trip is a 404, so nobody can tell whether a trip exists.
- **CSRF.** The login is a cookie, so every POST, PUT and DELETE needs the session's token in
  `X-CSRF-Token`.
- **Plain errors.** `{"error": {"code": ..., "message": ...}}`, no stack traces, nothing from inside.
- **What leaves the server.** Contacts appear as an ID, a name and a masked number. The event trail
  has no payloads. Responses are marked `Cache-Control: no-store`.

The API never books, pays or contacts rescue services: there is no endpoint for any of it.

(No `from __future__ import annotations` here: FastAPI reads the annotations of the route
functions, and `Me` is defined inside `create_app`.)
"""

import hmac
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from orchestrator import TripStatus
from orchestrator.agents import DataUnavailable
from orchestrator.api_view import trip_view
from orchestrator.service import (
    Orchestrator,
    OrchestratorError,
    UnknownTrip,
    WrongStatus,
)
from schemas import Contact, Event, UserProfile
from schemas.base import Provenance

from .auth import SESSION_DAYS, Auth, AuthError, Session

log = logging.getLogger("trailmate.api")

COOKIE = "trailmate_session"
CSRF_HEADER = "X-CSRF-Token"
INTERNAL_HEADER = "X-Internal-Key"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


# ---- errors ----------------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


# ---- request bodies (extra fields are refused, so a typo is an error, not silently ignored) ---
class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignUpBody(_Body):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    display_name: str = Field(default="", max_length=80)


class LogInBody(_Body):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class MessageBody(_Body):
    message: str = Field(min_length=1, max_length=4000)


class BookingEmailBody(_Body):
    email_text: str = Field(min_length=1, max_length=50_000)


class ConfirmBody(_Body):
    confirmed_fields: list[str] = Field(default_factory=list, max_length=20)
    corrections: dict[str, Any] = Field(default_factory=dict)
    cancel: bool = False


class ReplanBody(_Body):
    reason: str = Field(default="", max_length=500)


class ResolveBody(_Body):
    choice: TripStatus
    reason: str = Field(default="", max_length=500)


class ExtendBody(_Body):
    new_return: AwareDatetime


class ContactBody(_Body):
    contact_id: str | None = Field(default=None, max_length=80)
    role: str
    name: str = Field(max_length=120)
    relationship: str | None = None
    phone: str | None = None
    email: str | None = None
    informed: bool = False


class ProfileBody(_Body):
    display_name: str = Field(max_length=80)
    experience: str
    fitness_level: str
    recent_longest_miles: float | None = None
    recent_climb_ft: float | None = None
    contacts: list[ContactBody] = Field(default_factory=list, max_length=6)


class DeleteMeBody(_Body):
    password: str = Field(max_length=200)


# ---- what leaves the server ------------------------------------------------------------------
def mask_phone(phone: str | None) -> str | None:
    """'+14155550142' -> '***-**42'."""
    return f"***-**{phone[-2:]}" if phone else None


def mask_email(email: str | None) -> str | None:
    """'sam@example.com' -> 's***@example.com'."""
    if not email or "@" not in email:
        return None
    name, domain = email.split("@", 1)
    return f"{name[:1]}***@{domain}"


def contact_view(c: Contact) -> dict[str, Any]:
    return {
        "contact_id": c.contact_id,
        "role": c.role,
        "name": c.name,
        "relationship": c.relationship,
        "phone": mask_phone(c.phone),
        "email": mask_email(c.email),
        "informed": c.informed,
    }


def trip_summary(trip: Any) -> dict[str, Any]:
    return {
        "trip_id": trip.trip_id,
        "status": trip.status.value,
        "updated_at": trip.updated_at.isoformat() if trip.updated_at else None,
        "title": trip.watch.nickname if trip.watch else None,
    }


# ---- settings and the app --------------------------------------------------------------------
@dataclass(frozen=True)
class Settings:
    cookie_secure: bool = True
    internal_key: str | None = None  # None: the /internal endpoints are switched off


@dataclass
class Principal:
    user_id: str
    session: Session


def create_app(
    orch: Orchestrator,
    auth: Auth,
    settings: Settings | None = None,
    *,
    clock: Callable[[], datetime] | None = None,
    lifespan: Any = None,
    health: Callable[[], dict[str, Any]] | None = None,
    status: Callable[[], dict[str, Any]] | None = None,
) -> FastAPI:
    settings = settings or Settings()
    now = clock or (lambda: datetime.now(UTC))
    app = FastAPI(title="TrailMate", lifespan=lifespan)
    app.state.orchestrator, app.state.auth = orch, auth

    def view(trip: Any) -> dict[str, Any]:
        """The TripView at the Orchestrator's own clock (whether a hike can start depends on it)."""
        return trip_view(
            trip,
            orch.clock(),
            contact_warnings=orch.contact_warnings(trip),
            start_blocked=orch.email_blocks_start(trip),
        )

    # ---- errors -------------------------------------------------------------------------
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, e: ApiError) -> JSONResponse:
        return _error(e.status, e.code, e.message)

    @app.exception_handler(AuthError)
    async def _auth_error(_: Request, e: AuthError) -> JSONResponse:
        return _error(e.status, e.code, e.message)

    @app.exception_handler(UnknownTrip)
    async def _unknown_trip(_: Request, e: UnknownTrip) -> JSONResponse:
        return _error(404, "unknown_trip", "We could not find that trip.")

    @app.exception_handler(WrongStatus)
    async def _wrong_status(_: Request, e: WrongStatus) -> JSONResponse:
        return _error(409, "wrong_status", str(e))

    @app.exception_handler(OrchestratorError)
    async def _bad_request(_: Request, e: OrchestratorError) -> JSONResponse:
        return _error(422, "invalid_input", str(e))

    @app.exception_handler(DataUnavailable)
    async def _source_down(_: Request, e: DataUnavailable) -> JSONResponse:
        return _error(
            503, "source_down", "Some data may be out of date. Please try again later."
        )

    @app.exception_handler(RequestValidationError)
    async def _invalid_body(_: Request, e: RequestValidationError) -> JSONResponse:
        fields = sorted({str(err["loc"][-1]) for err in e.errors() if err.get("loc")})
        return _error(
            422, "invalid_input", "Please check: " + (", ".join(fields) or "your input")
        )

    @app.exception_handler(ValidationError)
    async def _invalid_format(_: Request, e: ValidationError) -> JSONResponse:
        fields = sorted({str(err["loc"][-1]) for err in e.errors() if err.get("loc")})
        return _error(
            422, "invalid_input", "Please check: " + (", ".join(fields) or "your input")
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "error")
        return _error(e.status_code, code, "That did not work.")

    @app.exception_handler(Exception)
    async def _crash(_: Request, e: Exception) -> JSONResponse:
        log.exception("unhandled error in the API")  # the user sees nothing from inside
        return _error(500, "internal_error", "Something went wrong on our side.")

    @app.middleware("http")
    async def _no_store(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # ---- who is asking ------------------------------------------------------------------
    def principal(request: Request) -> Principal:
        session = auth.session_for(request.cookies.get(COOKIE))
        if session is None:
            raise ApiError(401, "not_signed_in", "Please sign in.")
        if request.method in UNSAFE:
            sent = request.headers.get(CSRF_HEADER, "")
            if not hmac.compare_digest(sent, session.csrf_token):
                raise ApiError(403, "bad_csrf", "Please reload the page and try again.")
        return Principal(session.user_id, session)

    Me = Annotated[Principal, Depends(principal)]

    def internal(request: Request) -> None:
        if not settings.internal_key:
            raise ApiError(503, "internal_off", "Internal endpoints are switched off.")
        sent = request.headers.get(INTERNAL_HEADER, "")
        if not hmac.compare_digest(sent.encode(), settings.internal_key.encode()):
            raise ApiError(401, "bad_key", "Wrong key.")

    # ---- health -------------------------------------------------------------------------
    @app.get("/health")
    def get_health() -> dict[str, Any]:
        return {"ok": True, **(health() if health else {})}

    api = APIRouter(prefix="/api/v1")

    @api.get("/status")
    def get_status() -> dict[str, Any]:
        """Which parts are real and which are stubs (no user data)."""
        return status() if status else {}

    # ---- accounts (Rodrigo's part of the contract: sign up, log in, log out) ------------
    def start_session(response: Response, user_id: str, token: str, s: Session) -> dict:
        response.set_cookie(
            COOKIE,
            token,
            max_age=SESSION_DAYS * 86400,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
        account = auth.store.account(user_id)
        return {
            "user_id": user_id,
            "display_name": account.display_name if account else "",
            "csrf_token": s.csrf_token,
        }

    @api.post("/auth/signup", status_code=201)
    def sign_up(body: SignUpBody, response: Response) -> dict[str, Any]:
        account = auth.sign_up(body.email, body.password, body.display_name)
        token, session = auth.log_in(body.email, body.password)
        return start_session(response, account.user_id, token, session)

    @api.post("/auth/login")
    def log_in(body: LogInBody, response: Response) -> dict[str, Any]:
        token, session = auth.log_in(body.email, body.password)
        return start_session(response, session.user_id, token, session)

    @api.post("/auth/logout", status_code=204)
    def log_out(request: Request, response: Response) -> Response:
        auth.log_out(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        response.status_code = 204
        return response

    @api.get("/auth/session")
    def whoami(me: Me) -> dict[str, Any]:
        account = auth.store.account(me.user_id)
        return {
            "user_id": me.user_id,
            "display_name": account.display_name if account else "",
            "csrf_token": me.session.csrf_token,
        }

    # ---- trips --------------------------------------------------------------------------
    @api.get("/trips")
    def list_trips(me: Me) -> dict[str, Any]:
        return {"trips": [trip_summary(t) for t in orch.list_trips(me.user_id)]}

    @api.post("/trips", status_code=201)
    def create_trip(me: Me) -> dict[str, Any]:
        return view(orch.create_trip(user_id=me.user_id))

    @api.get("/trips/{trip_id}")
    def get_trip(trip_id: str, me: Me) -> dict[str, Any]:
        return view(orch.owned(trip_id, me.user_id))

    @api.get("/trips/{trip_id}/events")
    def trip_events(trip_id: str, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return {  # the trail only: what happened and when, never the payloads
            "events": [
                {
                    "event_id": e.event_id,
                    "type": e.type,
                    "producer": e.producer,
                    "created_at": e.created_at.isoformat(),
                }
                for e in orch.events.for_correlation(trip_id)
            ]
        }

    @api.post("/trips/{trip_id}/messages")
    def send_message(trip_id: str, body: MessageBody, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        result = orch.handle_intake(trip_id, body.message)
        return {
            **view(orch.get(trip_id)),
            "intake": {  # the chat reply; contacts and numbers stay out
                "reply": result.reply,
                "question": result.question.model_dump(mode="json")
                if result.question
                else None,
                "complete": result.complete,
                "has_booking": result.has_booking,
                "warnings": list(result.warnings),
            },
        }

    @api.post("/trips/{trip_id}/booking-email")
    def booking_email(trip_id: str, body: BookingEmailBody, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.submit_booking_email(trip_id, body.email_text))

    @api.post("/trips/{trip_id}/confirm")
    def confirm(trip_id: str, body: ConfirmBody, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(
            orch.confirm(trip_id, body.confirmed_fields, body.corrections, body.cancel)
        )

    @api.post("/trips/{trip_id}/replan")
    def replan(trip_id: str, me: Me, body: ReplanBody | None = None) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.replan(trip_id, body.reason if body else ""))

    @api.post("/trips/{trip_id}/escalation/resolve")
    def resolve(trip_id: str, body: ResolveBody, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.resolve_escalation(trip_id, body.choice, reason=body.reason))

    @api.post("/trips/{trip_id}/hikes/{hike_ref}/start")
    def start_hike(trip_id: str, hike_ref: str, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.start_hike(trip_id, hike_ref))

    @api.post("/trips/{trip_id}/hikes/{hike_ref}/check-in")
    def check_in(trip_id: str, hike_ref: str, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.check_in(trip_id, hike_ref))

    @api.post("/trips/{trip_id}/hikes/{hike_ref}/extend")
    def extend(trip_id: str, hike_ref: str, body: ExtendBody, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.extend_return(trip_id, hike_ref, body.new_return))

    @api.post("/trips/{trip_id}/finish")
    def finish(trip_id: str, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.finish_trip(trip_id))

    @api.post("/trips/{trip_id}/cancel")
    def cancel(trip_id: str, me: Me) -> dict[str, Any]:
        orch.owned(trip_id, me.user_id)
        return view(orch.cancel(trip_id))

    # ---- the user's own account ---------------------------------------------------------
    def my_profile(user_id: str) -> dict[str, Any]:
        account = auth.store.account(user_id)
        profile = orch.users.profile(user_id)
        return {
            "user_id": user_id,
            "email": account.email if account else None,
            "display_name": account.display_name if account else "",
            "profile": profile.model_dump(mode="json") if profile else None,
            "contacts": [contact_view(c) for c in orch.users.contacts(user_id)],
        }

    @api.get("/me/profile")
    def get_profile(me: Me) -> dict[str, Any]:
        return my_profile(me.user_id)

    @api.put("/me/profile")
    def put_profile(body: ProfileBody, me: Me) -> dict[str, Any]:
        stamp = Provenance(source="web app profile form", fetched_at=now())
        known = {c.contact_id: c for c in orch.users.contacts(me.user_id)}
        contacts = []
        for c in body.contacts:
            old = known.get(c.contact_id or "")
            if c.contact_id and old is None:
                raise ApiError(422, "invalid_input", "Please check: contact_id")
            # A contact sent with its ID and no number or email keeps the stored ones: the page
            # only ever saw the masked version, so it cannot send them back.
            phone = c.phone if (c.phone or c.email or old is None) else old.phone
            email = c.email if (c.phone or c.email or old is None) else old.email
            contacts.append(
                Contact(
                    contact_id=c.contact_id or f"{me.user_id}-c{uuid4().hex[:6]}",
                    user_id=me.user_id,
                    role=c.role,  # type: ignore[arg-type]
                    name=c.name,
                    relationship=c.relationship,  # type: ignore[arg-type]
                    phone=phone,
                    email=email,
                    informed=c.informed,
                    provenance=stamp,
                )
            )
        profile = UserProfile(
            user_id=me.user_id,
            display_name=body.display_name,
            experience=body.experience,  # type: ignore[arg-type]
            fitness_level=body.fitness_level,  # type: ignore[arg-type]
            recent_longest_miles=body.recent_longest_miles,
            recent_climb_ft=body.recent_climb_ft,
            provenance=stamp,
        )
        orch.update_profile(me.user_id, profile, contacts)
        return my_profile(me.user_id)

    @api.delete("/me", status_code=204)
    def delete_me(body: DeleteMeBody, me: Me, response: Response) -> Response:
        if not auth.check_password(me.user_id, body.password):
            raise ApiError(403, "bad_password", "That password is not right.")
        orch.delete_user(me.user_id)  # 409 while a hike is running
        auth.delete_account(me.user_id)
        response.delete_cookie(COOKIE, path="/")
        response.status_code = 204
        return response

    # ---- backend only: a scheduler or a monitor, with the service key -------------------
    def applied(results: list[Any]) -> dict[str, Any]:
        return {
            "applied": sum(1 for r in results if r.applied),
            "results": [
                {"applied": r.applied, "reason": r.reason, "trip_id": r.trip_id}
                for r in results
            ],
        }

    @api.post("/internal/tick/availability", dependencies=[Depends(internal)])
    def tick_availability() -> dict[str, Any]:
        return applied(orch.poll_availability())

    @api.post("/internal/tick/checkins", dependencies=[Depends(internal)])
    def tick_checkins() -> dict[str, Any]:
        return applied(orch.tick_checkins())

    @api.post("/internal/events", dependencies=[Depends(internal)])
    def post_event(event: Event) -> dict[str, Any]:
        return applied([orch.handle_event(event)])

    app.include_router(api)
    return app
