"""UC-01: login, logout, sessions and access control.

- Passwords are checked against the hashes stored in the users table.
- A session ends after 15 minutes without activity (IDLE_TIMEOUT_SECONDS).
- Pages are protected on the server: a user who is not logged in, or whose
  role may not open a page, is redirected before the page is sent.
- API routes use @login_required / @role_required and answer with JSON 401/403.
"""

import time
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, redirect, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db

bp = Blueprint("auth", __name__)

IDLE_TIMEOUT_SECONDS = 15 * 60

# Page each role lands on after logging in.
ROLE_HOME = {
    "Admin": "admission.html",
    "Nurse": "vitals.html",
    "Doctor": "doctor.html",
}

# Which roles may open each page. Pages not listed here (e.g. login.html) are public.
PAGE_ROLES = {
    "admin.html": {"Admin"},
    "beds.html": {"Admin"},
    "admission.html": {"Admin"},
    "vitals.html": {"Nurse"},
    "doctor.html": {"Doctor"},
    "soap.html": {"Doctor"},
    "review.html": {"Doctor"},
    "handover.html": {"Nurse", "Doctor"},
}

BACKGROUND_HEADER = "X-CareConnect-Background"

# Used so a login attempt with an unknown username takes as long as a real one.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def public_user(row):
    """The user fields that are safe to send to the browser."""
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
        "department": row["department"],
        "home": ROLE_HOME[row["role"]],
    }


def allowed_pages(role):
    return sorted(page for page, roles in PAGE_ROLES.items() if role in roles)


@bp.before_app_request
def load_session_user():
    """Load the logged-in user and end the session after 15 idle minutes."""
    g.user = None
    g.session_expired = False

    if request.endpoint == "static" and not request.path.endswith(".html"):
        return  # CSS, scripts and images are public: no database query for them

    user_id = session.get("user_id")
    if user_id is None:
        return

    now = time.time()
    idle_limit = current_app.config.get("IDLE_TIMEOUT_SECONDS", IDLE_TIMEOUT_SECONDS)
    if now - session.get("last_activity", 0) > idle_limit:
        session.clear()
        g.session_expired = True
        return

    row = get_db().execute(
        "SELECT * FROM users WHERE id = %s AND is_active = 1", (user_id,)
    ).fetchone()
    if row is None:
        # Account was deactivated or removed while logged in.
        session.clear()
        g.session_expired = True
        return

    g.user = row
    # Background requests (the session check and automatic page refreshes, which send
    # X-CareConnect-Background: 1) must not count as activity, otherwise an open tab
    # would keep the session alive forever.
    background = (request.endpoint == "auth.session_status"
                  or request.headers.get(BACKGROUND_HEADER) == "1")
    if not background:
        session["last_activity"] = now


@bp.before_app_request
def protect_pages():
    path = request.path
    if path == "/":
        page = "login.html"
    elif path.endswith(".html"):
        page = path.lstrip("/")
    else:
        return None

    if page == "login.html":
        if g.user is not None:
            return redirect("/" + ROLE_HOME[g.user["role"]])
        return None

    if page not in PAGE_ROLES:
        return None
    if g.user is None:
        return redirect("/?expired=1" if g.session_expired else "/")
    if g.user["role"] not in PAGE_ROLES[page]:
        return redirect("/" + ROLE_HOME[g.user["role"]])
    return None


@bp.after_app_request
def no_cache_for_pages(response):
    # Stops the browser's Back button showing a protected page after logout.
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store"
    return response


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            message = ("Your session expired. Please log in again."
                       if g.session_expired else "Please log in.")
            return jsonify(error=message, expired=g.session_expired), 401
        return view(*args, **kwargs)
    return wrapped


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                return jsonify(error="You do not have permission to do this."), 403
            return view(*args, **kwargs)
        return wrapped
    return decorator


@bp.post("/api/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))

    if not username or not password:
        return jsonify(error="Please enter your username and password."), 400

    row = get_db().execute(
        "SELECT * FROM users WHERE username = %s", (username,)
    ).fetchone()

    password_ok = check_password_hash(row["password_hash"] if row else _DUMMY_HASH, password)
    if row is None or not password_ok:
        return jsonify(error="Invalid username or password."), 401
    if not row["is_active"]:
        return jsonify(error="This account is deactivated or waiting for administrator approval. Please contact the administrator."), 403

    session.clear()
    session.permanent = True
    session["user_id"] = row["id"]
    session["last_activity"] = time.time()

    user = public_user(row)
    return jsonify(user=user, redirect="/" + user["home"])


@bp.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@bp.get("/api/me")
@login_required
def me():
    return jsonify(user=public_user(g.user), pages=allowed_pages(g.user["role"]))


@bp.get("/api/session")
def session_status():
    """Polled by auth.js to notice an expired session. Does not extend the session."""
    if g.user is None:
        return jsonify(active=False, expired=g.session_expired), 401
    idle_limit = current_app.config.get("IDLE_TIMEOUT_SECONDS", IDLE_TIMEOUT_SECONDS)
    remaining = idle_limit - (time.time() - session.get("last_activity", 0))
    return jsonify(active=True, seconds_remaining=max(0, int(remaining)))
