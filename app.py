"""CareConnect Flask application.

Run:
    python seed.py      (first time only - creates the database)
    python app.py       then open http://localhost:5000
"""

import os
from datetime import timedelta

from flask import Flask, jsonify

import auth
import patients
import users
from db import DATABASE_PATH, close_db, get_db


def create_app(config=None):
    app = Flask(__name__, static_folder="static", static_url_path="")
    app.config.update(
        DATABASE=DATABASE_PATH,
        # Set CARECONNECT_SECRET_KEY in the environment for any shared deployment.
        SECRET_KEY=os.environ.get("CARECONNECT_SECRET_KEY", "dev-only-change-me"),
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        IDLE_TIMEOUT_SECONDS=auth.IDLE_TIMEOUT_SECONDS,
    )
    if config:
        app.config.update(config)

    app.teardown_appcontext(close_db)
    app.register_blueprint(auth.bp)
    app.register_blueprint(users.bp)
    app.register_blueprint(patients.bp)

    @app.route("/")
    def index():
        return app.send_static_file("login.html")

    @app.route("/api/health")
    def health():
        """Quick check that the server can reach the database."""
        db = get_db()
        counts = {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("users", "beds", "patients", "vitals", "soap_notes")
        }
        return jsonify(status="ok", counts=counts)

    return app


app = create_app()


if __name__ == "__main__":
    if not DATABASE_PATH.exists():
        raise SystemExit("Database not found. Run 'python seed.py' first.")
    app.run(debug=True)
