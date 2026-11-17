"""Accounts and sessions for the web API (docs/api.md, Conventions > Auth).

Email and password, with a session cookie. The API takes `user_id` from the session only.

- Passwords are hashed with scrypt (standard library) and a random salt per account. They are
  never stored, logged or returned.
- The cookie holds a random token. The server stores only the SHA-256 of it, so a copy of the
  database cannot be used to sign in.
- Every session has its own CSRF token. POST, PUT and DELETE must send it in `X-CSRF-Token`.
- Repeated wrong passwords lock the account for a while (`MAX_FAILURES`, `LOCK_SECONDS`), and the
  answer to a wrong email or a wrong password is the same, so nobody can find out who has an account
  by trying the log-in form.

Two stores with the same behaviour: memory (tests, local demo) and Postgres (`PostgresAuthStore`,
tables `app_accounts` and `app_sessions`, created on first use; `db/init/` is not edited).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

SESSION_DAYS = 7
MIN_PASSWORD_LENGTH = 10
MAX_FAILURES = 5
LOCK_SECONDS = 300
# scrypt cost: n=2**14, r=8, p=1 is the usual interactive setting (about 16 MiB, tens of ms).
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


class AuthError(Exception):
    """Wrong email or password, or too many tries. The message is safe to show."""

    def __init__(self, code: str, message: str, status: int = 401) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class Account:
    user_id: str
    email: str
    password_hash: str  # "scrypt$<salt hex>$<hash hex>"
    display_name: str
    created_at: datetime


@dataclass(frozen=True)
class Session:
    token_hash: str
    user_id: str
    csrf_token: str
    expires_at: datetime


# ---- passwords -------------------------------------------------------------------------------
def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), **_SCRYPT
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalise_email(email: str) -> str:
    return email.strip().lower()


# ---- stores ----------------------------------------------------------------------------------
class AuthStore(Protocol):
    def add_account(self, account: Account) -> bool:
        """False when the email is already taken."""
        ...

    def account_by_email(self, email: str) -> Account | None: ...

    def account(self, user_id: str) -> Account | None: ...

    def delete_account(self, user_id: str) -> None:
        """Deletes the account and every session it has."""
        ...

    def add_session(self, session: Session) -> None: ...

    def session(self, token_hash: str) -> Session | None: ...

    def delete_session(self, token_hash: str) -> None: ...

    def delete_expired(self, now: datetime) -> int: ...


class MemoryAuthStore:
    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._by_email: dict[str, str] = {}
        self._sessions: dict[str, Session] = {}

    def add_account(self, account: Account) -> bool:
        if account.email in self._by_email:
            return False
        self._accounts[account.user_id] = account
        self._by_email[account.email] = account.user_id
        return True

    def account_by_email(self, email: str) -> Account | None:
        user_id = self._by_email.get(email)
        return self._accounts.get(user_id) if user_id else None

    def account(self, user_id: str) -> Account | None:
        return self._accounts.get(user_id)

    def delete_account(self, user_id: str) -> None:
        account = self._accounts.pop(user_id, None)
        if account:
            self._by_email.pop(account.email, None)
        self._sessions = {
            k: s for k, s in self._sessions.items() if s.user_id != user_id
        }

    def add_session(self, session: Session) -> None:
        self._sessions[session.token_hash] = session

    def session(self, token_hash: str) -> Session | None:
        return self._sessions.get(token_hash)

    def delete_session(self, token_hash: str) -> None:
        self._sessions.pop(token_hash, None)

    def delete_expired(self, now: datetime) -> int:
        old = [k for k, s in self._sessions.items() if s.expires_at <= now]
        for k in old:
            del self._sessions[k]
        return len(old)


SCHEMA = """
CREATE TABLE IF NOT EXISTS app_accounts (
    user_id       text PRIMARY KEY,
    email         text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    display_name  text NOT NULL,
    created_at    timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS app_sessions (
    token_hash text PRIMARY KEY,
    user_id    text NOT NULL REFERENCES app_accounts (user_id) ON DELETE CASCADE,
    csrf_token text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS app_sessions_user ON app_sessions (user_id);
"""


class PostgresAuthStore:
    """Same behaviour as `MemoryAuthStore`. One autocommit connection, used by one thread at a
    time (the web app serialises calls with a lock, as the Orchestrator's stores do)."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn
        conn.execute(SCHEMA)

    def add_account(self, a: Account) -> bool:
        cur = self.conn.execute(
            "INSERT INTO app_accounts (user_id, email, password_hash, display_name, created_at) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (email) DO NOTHING",
            (a.user_id, a.email, a.password_hash, a.display_name, a.created_at),
        )
        return cur.rowcount == 1

    @staticmethod
    def _account(row: Any) -> Account | None:
        return Account(*row) if row else None

    def account_by_email(self, email: str) -> Account | None:
        return self._account(
            self.conn.execute(
                "SELECT user_id, email, password_hash, display_name, created_at "
                "FROM app_accounts WHERE email = %s",
                (email,),
            ).fetchone()
        )

    def account(self, user_id: str) -> Account | None:
        return self._account(
            self.conn.execute(
                "SELECT user_id, email, password_hash, display_name, created_at "
                "FROM app_accounts WHERE user_id = %s",
                (user_id,),
            ).fetchone()
        )

    def delete_account(self, user_id: str) -> None:
        self.conn.execute("DELETE FROM app_accounts WHERE user_id = %s", (user_id,))

    def add_session(self, s: Session) -> None:
        self.conn.execute(
            "INSERT INTO app_sessions (token_hash, user_id, csrf_token, expires_at) "
            "VALUES (%s, %s, %s, %s)",
            (s.token_hash, s.user_id, s.csrf_token, s.expires_at),
        )

    def session(self, token_hash: str) -> Session | None:
        row = self.conn.execute(
            "SELECT token_hash, user_id, csrf_token, expires_at FROM app_sessions "
            "WHERE token_hash = %s",
            (token_hash,),
        ).fetchone()
        return Session(*row) if row else None

    def delete_session(self, token_hash: str) -> None:
        self.conn.execute(
            "DELETE FROM app_sessions WHERE token_hash = %s", (token_hash,)
        )

    def delete_expired(self, now: datetime) -> int:
        return self.conn.execute(
            "DELETE FROM app_sessions WHERE expires_at <= %s", (now,)
        ).rowcount


# ---- the service -----------------------------------------------------------------------------
def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Auth:
    """Sign up, log in, log out and look up a session."""

    store: AuthStore
    clock: Callable[[], datetime] = _utcnow
    _failures: dict[str, list[datetime]] = field(default_factory=dict)

    def sign_up(self, email: str, password: str, display_name: str) -> Account:
        email = normalise_email(email)
        if "@" not in email or len(email) > 254:
            raise AuthError("invalid_input", "Enter a valid email address.", 422)
        if len(password) < MIN_PASSWORD_LENGTH:
            raise AuthError(
                "invalid_input",
                f"Use a password of at least {MIN_PASSWORD_LENGTH} characters.",
                422,
            )
        account = Account(
            user_id=f"u-{secrets.token_hex(6)}",
            email=email,
            password_hash=hash_password(password),
            display_name=display_name.strip() or email.split("@")[0],
            created_at=self.clock(),
        )
        if not self.store.add_account(account):
            raise AuthError(
                "email_taken", "An account with this email already exists.", 409
            )
        return account

    def log_in(self, email: str, password: str) -> tuple[str, Session]:
        """Returns the cookie token and the stored session."""
        email = normalise_email(email)
        now = self.clock()
        self._check_not_locked(email, now)
        account = self.store.account_by_email(email)
        # Always run a hash, so a missing account takes as long as a wrong password.
        ok = verify_password(
            password,
            account.password_hash if account else hash_password("not-a-real-password"),
        )
        if not (account and ok):
            self._failures.setdefault(email, []).append(now)
            raise AuthError("bad_login", "Wrong email or password.")
        self._failures.pop(email, None)
        return self._new_session(account.user_id, now)

    def _check_not_locked(self, email: str, now: datetime) -> None:
        window = now - timedelta(seconds=LOCK_SECONDS)
        recent = [t for t in self._failures.get(email, []) if t > window]
        self._failures[email] = recent
        if len(recent) >= MAX_FAILURES:
            raise AuthError(
                "too_many_attempts",
                "Too many wrong passwords. Try again in a few minutes.",
                429,
            )

    def _new_session(self, user_id: str, now: datetime) -> tuple[str, Session]:
        token = secrets.token_urlsafe(32)
        session = Session(
            token_hash=_token_hash(token),
            user_id=user_id,
            csrf_token=secrets.token_urlsafe(24),
            expires_at=now + timedelta(days=SESSION_DAYS),
        )
        self.store.add_session(session)
        return token, session

    def session_for(self, token: str | None) -> Session | None:
        if not token:
            return None
        session = self.store.session(_token_hash(token))
        if session is None:
            return None
        if session.expires_at <= self.clock():
            self.store.delete_session(session.token_hash)
            return None
        return session

    def log_out(self, token: str | None) -> None:
        if token:
            self.store.delete_session(_token_hash(token))

    def check_password(self, user_id: str, password: str) -> bool:
        account = self.store.account(user_id)
        return bool(account and verify_password(password, account.password_hash))

    def delete_account(self, user_id: str) -> None:
        self.store.delete_account(user_id)
