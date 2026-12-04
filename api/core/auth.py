"""
Authentication and authorization for LightShowPi Neo API.

Provides secure password hashing, JWT token generation, and
IP-based access control.
"""

import os
import secrets
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional
import json

import bcrypt
import jwt
from jwt.exceptions import InvalidTokenError, ExpiredSignatureError
from fastapi import HTTPException, Request, Security, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

log = logging.getLogger(__name__)

# JWT configuration. SECRET_KEY is replaced by configure_secret_key() when the
# API starts; the import-time value only keeps imports (and tests) working.
SECRET_KEY = os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(32)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours
MIN_SECRET_LENGTH = 32
MIN_PASSWORD_LENGTH = 8
# Passwords that were published as defaults and must never be accepted
FORBIDDEN_PASSWORDS = {"admin123"}

# Roles. Every existing route is admin-only (get_current_user/require_admin);
# routes that operators may use depend on require_operator instead.
ROLE_ADMIN = "admin"
ROLE_OPERATOR = "operator"
VALID_ROLES = (ROLE_ADMIN, ROLE_OPERATOR)

# auto_error=False so a missing token is a 401 (not FastAPI's version-dependent
# 403); the frontend and the button manager both treat 401 as "log in again".
security = HTTPBearer(auto_error=False)


def dev_mode() -> bool:
    """True when LSP_DEV=1: development conveniences (reload, Vite CORS, throwaway JWT key)."""
    return os.getenv("LSP_DEV", "").strip().lower() in ("1", "true", "yes")


def configure_secret_key() -> str:
    """
    Load the JWT signing key from $JWT_SECRET_KEY, called once at API startup.

    The key must be set (at least 32 characters) so that tokens survive a
    restart and can't be forged. Ansible writes it to /etc/lightshowpi/api.env.
    With LSP_DEV=1 a missing key is replaced by a random one, with a warning.

    Raises:
        RuntimeError: If the key is missing or too short outside dev mode
    """
    global SECRET_KEY
    key = os.getenv("JWT_SECRET_KEY", "").strip()
    if len(key) >= MIN_SECRET_LENGTH:
        SECRET_KEY = key
        return SECRET_KEY
    if dev_mode():
        log.warning("JWT_SECRET_KEY is not set (or shorter than %d characters); "
                    "LSP_DEV=1, so using a random key. Logins end when the API restarts.",
                    MIN_SECRET_LENGTH)
        SECRET_KEY = secrets.token_urlsafe(48)
        return SECRET_KEY
    raise RuntimeError(
        f"JWT_SECRET_KEY must be set to at least {MIN_SECRET_LENGTH} characters "
        "(e.g. in /etc/lightshowpi/api.env; generate one with "
        "`python -c 'import secrets; print(secrets.token_urlsafe(48))'`). "
        "For local development set LSP_DEV=1 instead.")


def password_problem(password: str) -> Optional[str]:
    """Return why ``password`` is unacceptable, or None if it is fine."""
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
    if password.lower() in FORBIDDEN_PASSWORDS:
        return "That password is a published default; choose another"
    return None


class AuthManager:
    """Manages authentication and authorization."""

    def __init__(self, db):
        """
        Initialize auth manager.

        Args:
            db: Database instance
        """
        self.db = db

    @staticmethod
    def hash_password(password: str) -> str:
        """
        Hash a password using bcrypt.

        Args:
            password: Plain text password

        Returns:
            str: Hashed password
        """
        salt = bcrypt.gensalt()
        hashed = bcrypt.hashpw(password.encode('utf-8'), salt)
        return hashed.decode('utf-8')

    @staticmethod
    def verify_password(plain_password: str, hashed_password: str) -> bool:
        """
        Verify a password against its hash.

        Args:
            plain_password: Plain text password
            hashed_password: Hashed password from database

        Returns:
            bool: True if password matches
        """
        return bcrypt.checkpw(
            plain_password.encode('utf-8'),
            hashed_password.encode('utf-8')
        )

    def create_user(self, username: str, password: str, allowed_ips: Optional[List[str]] = None,
                    role: str = ROLE_ADMIN) -> int:
        """
        Create a new user.

        Args:
            username: Unique username
            password: Plain text password (will be hashed)
            allowed_ips: Optional list of allowed IP addresses
            role: ``admin`` (default) or ``operator``

        Returns:
            int: User ID

        Raises:
            ValueError: If username already exists or the role is unknown
        """
        check_role(role)
        password_hash = self.hash_password(password)
        allowed_ips_json = json.dumps(allowed_ips) if allowed_ips else None

        with self.db.get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("""
                    INSERT INTO users (username, password_hash, allowed_ips, role)
                    VALUES (?, ?, ?, ?)
                """, (username, password_hash, allowed_ips_json, role))
                user_id = cursor.lastrowid
                log.info(f"Created user: {username} (ID: {user_id}, role: {role})")
                return user_id
            except sqlite3.IntegrityError:
                raise ValueError(f"Username '{username}' already exists")

    def set_password(self, username: str, new_password: str) -> bool:
        """
        Replace a user's password (no check of the old one: callers do that).

        Args:
            username: Existing username
            new_password: New plain text password (will be hashed)

        Returns:
            bool: True if the user existed and was updated

        Raises:
            ValueError: If the new password fails password_problem()
        """
        problem = password_problem(new_password)
        if problem:
            raise ValueError(problem)
        with self.db.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET password_hash = ? WHERE username = ?",
                           (self.hash_password(new_password), username))
            updated = cursor.rowcount > 0
        if updated:
            log.info(f"Password changed for user: {username}")
        return updated

    def set_role(self, username: str, role: str) -> bool:
        """
        Change a user's role. Takes effect on the user's next request.

        Returns:
            bool: True if the user existed and was updated

        Raises:
            ValueError: If the role is unknown
        """
        check_role(role)
        with self.db.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET role = ? WHERE username = ?", (role, username))
            updated = cursor.rowcount > 0
        if updated:
            log.info(f"Role set to {role} for user: {username}")
        return updated

    def get_user(self, username: str) -> Optional[dict]:
        """Return ``{id, username, role}`` for ``username``, or None if there is no such user."""
        with self.db.get_connection() as conn:
            row = conn.execute("SELECT id, username, role FROM users WHERE username = ?",
                               (username,)).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "username": row["username"], "role": row["role"]}

    def list_users(self) -> List[dict]:
        """Every user as ``{id, username, role, created_at}``, by username."""
        with self.db.get_connection() as conn:
            rows = conn.execute("SELECT id, username, role, created_at FROM users "
                                "ORDER BY username").fetchall()
        return [{"id": r["id"], "username": r["username"], "role": r["role"],
                 "created_at": r["created_at"]} for r in rows]

    def authenticate_user(self, username: str, password: str, client_ip: Optional[str] = None) -> Optional[dict]:
        """
        Authenticate a user.

        Args:
            username: Username
            password: Plain text password
            client_ip: Optional client IP for IP whitelist check

        Returns:
            dict: User data if authenticated, None otherwise
        """
        with self.db.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, username, password_hash, allowed_ips, role
                FROM users
                WHERE username = ?
            """, (username,))
            user = cursor.fetchone()

        if not user:
            log.warning(f"Authentication failed: user not found: {username}")
            return None

        if not self.verify_password(password, user['password_hash']):
            log.warning(f"Authentication failed: invalid password for user: {username}")
            return None

        # Check IP whitelist if configured
        if user['allowed_ips']:
            allowed_ips = json.loads(user['allowed_ips'])
            if client_ip and client_ip not in allowed_ips:
                log.warning(f"Authentication failed: IP {client_ip} not in whitelist for user: {username}")
                return None

        log.info(f"User authenticated: {username}")
        return {
            'id': user['id'],
            'username': user['username'],
            'role': user['role'],
            'allowed_ips': json.loads(user['allowed_ips']) if user['allowed_ips'] else None
        }

    @staticmethod
    def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
        """
        Create a JWT access token.

        Args:
            data: Data to encode in token
            expires_delta: Optional expiration time

        Returns:
            str: JWT token
        """
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.now(timezone.utc) + expires_delta
        else:
            expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
        return encoded_jwt

    @staticmethod
    def decode_token(token: str) -> dict:
        """
        Decode and validate a JWT token.

        Args:
            token: JWT token

        Returns:
            dict: Token payload

        Raises:
            HTTPException: If token is invalid or expired
        """
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            return payload
        except ExpiredSignatureError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        except InvalidTokenError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )
        except Exception as e:
            log.error(f"Unexpected error decoding token: {e}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @staticmethod
    def generate_client_key() -> str:
        """
        Generate a secure random key for client authentication.

        Returns:
            str: Random key
        """
        return secrets.token_urlsafe(32)


def check_role(role: str) -> str:
    """Return ``role`` if it is valid, else raise ValueError."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unknown role '{role}' (choose from: {', '.join(VALID_ROLES)})")
    return role


def ensure_admin_user(auth_manager: "AuthManager", db) -> Optional[str]:
    """
    Create the first user (``admin``) on a fresh database.

    The password comes from $ADMIN_PASSWORD and is never logged. There is no
    built-in fallback: with no (or an unacceptable) ADMIN_PASSWORD no user is
    created and an error explains how to set one, so the API never runs with a
    published default password.

    Returns:
        str: "created", "exists" or "missing" (no user could be created)
    """
    with db.get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users")
        if cursor.fetchone()[0] > 0:
            return "exists"

    password = os.getenv("ADMIN_PASSWORD", "")
    problem = password_problem(password) if password else "ADMIN_PASSWORD is not set"
    if problem:
        log.error("No API users exist and no admin was created: %s. Set ADMIN_PASSWORD "
                  "(e.g. in /etc/lightshowpi/api.env) and restart, or run "
                  "`python -m api.manage set-password admin`.", problem)
        return "missing"

    auth_manager.create_user("admin", password, role=ROLE_ADMIN)
    log.warning("Created the admin user from ADMIN_PASSWORD "
                "(it is only read when the database has no users)")
    return "created"


# Where the request dependencies find the users table. api/main.py registers
# a callable returning its current Database (read per request, so tests that
# swap main.db are honoured).
_user_db_provider: Optional[Callable[[], object]] = None


def set_user_db_provider(provider: Optional[Callable[[], object]]) -> None:
    """Register the callable that returns the Database holding the users table."""
    global _user_db_provider
    _user_db_provider = provider


def _unauthorized(detail: str = "Could not validate credentials") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail,
                         headers={"WWW-Authenticate": "Bearer"})


def _forbidden() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                         detail="Your account's role doesn't allow this")


def get_authenticated_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security)
) -> dict:
    """
    Dependency: a valid token for a user that still exists, any role.

    The role is read from the database on every request (not from the token),
    so a demotion or deletion takes effect on the user's next request. Use it
    directly only for routes every role may use (own password, /me); other
    routes want get_current_user/require_admin (admin only) or require_operator.

    Returns:
        dict: ``{"username", "id", "role"}``

    Raises:
        HTTPException: 401 if the token is missing, invalid or expired, or the
            user no longer exists; 503 if the database isn't available
    """
    if credentials is None or not credentials.credentials:
        raise _unauthorized("Not authenticated")
    payload = AuthManager.decode_token(credentials.credentials)
    username = payload.get("sub")
    if username is None:
        raise _unauthorized()

    database = _user_db_provider() if _user_db_provider else None
    if database is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Database not initialized")
    user = AuthManager(database).get_user(username)
    if user is None:
        log.warning(f"Token for a user that no longer exists: {username}")
        raise _unauthorized()
    return user


def get_current_user(user: dict = Depends(get_authenticated_user)) -> dict:
    """
    Dependency: the current user, who must be an admin (403 otherwise).

    Every route that uses this (or require_admin) is admin-only, so any new
    role is denied by default. Routes operators may use depend on
    require_operator instead.

    Returns:
        dict: ``{"username", "id", "role"}``
    """
    if user.get("role") != ROLE_ADMIN:
        raise _forbidden()
    return user


def require_operator(request: Request, user: dict = Depends(get_authenticated_user)) -> dict:
    """
    Dependency: the current user, who must be an admin or an operator (403 otherwise).

    Like require_admin, changes (POST/PUT/PATCH/DELETE) are recorded in the
    event log as ``api_action``.

    Returns:
        dict: ``{"username", "id", "role"}``
    """
    if user.get("role") not in (ROLE_ADMIN, ROLE_OPERATOR):
        raise _forbidden()
    record_api_action(request, user)
    return user


AUDITED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Per-command test mode routes fire many times a minute; test mode enter/exit
# are recorded as test_mode events instead
AUDIT_SKIP_PATHS = ("/api/test/channel", "/api/test/all", "/api/test/pattern")


def record_api_action(request: Optional[Request], user: Optional[dict]) -> None:
    """Write an ``api_action`` event (user, method, route) for an admin change.

    Reads are not recorded. Never raises: the event log drops failed writes.
    """
    try:
        if request is None or request.method not in AUDITED_METHODS:
            return
        if request.url.path.rstrip("/") in AUDIT_SKIP_PATHS:
            return
        import event_log  # py/ is on sys.path (api/core/config.py, pytest pythonpath)
        route = request.scope.get("route")
        event_log.record("api_action", source="api",
                         user=(user or {}).get("username"),
                         method=request.method,
                         route=getattr(route, "path", None) or request.url.path,
                         path=request.url.path)
    except Exception as e:
        log.debug(f"api_action not recorded: {e}")


def require_admin(request: Request, current_user: dict = Depends(get_current_user)) -> dict:
    """
    Dependency for requiring admin access (403 for other roles). The role
    check is in get_current_user, so tests that override it still work.

    Admin changes (POST/PUT/PATCH/DELETE) are recorded in the event log as
    ``api_action`` (user, method, route).

    Args:
        request: The current request (for the audit record)
        current_user: Current authenticated user

    Returns:
        dict: Current user data
    """
    record_api_action(request, current_user)
    return current_user


if __name__ == "__main__":
    # Test password hashing
    password = "test_password_123"
    hashed = AuthManager.hash_password(password)
    print(f"Hashed: {hashed}")
    print(f"Verified: {AuthManager.verify_password(password, hashed)}")
    print(f"Wrong password: {AuthManager.verify_password('wrong', hashed)}")

    # Test key generation
    key = AuthManager.generate_client_key()
    print(f"Client key: {key}")
