"""CareConnect Flask application.

Run:
    set the DATABASE_URL environment variable to your Supabase connection string
    python seed.py      (first time only - creates the tables, or run supabase/setup.sql)
    python app.py       then open http://localhost:5000
"""

import os
from datetime import timedelta

import psycopg
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

import auth
import dashboard
import departments
import handovers
import notes
import notifications
import patients
import users
import vitals
from db import close_db, database_url, get_db


def create_app(config=None):
    app = Flask(__name__, static_folder="static", static_url_path="")
    app.config.update(
        DB_SCHEMA=None,  # None = the default (public) schema
        SECRET_KEY=os.environ.get("CARECONNECT_SECRET_KEY"),  # from .env or the environment
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=15),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        IDLE_TIMEOUT_SECONDS=auth.IDLE_TIMEOUT_SECONDS,
    )
    if config:
        app.config.update(config)
    if app.config.get("SECRET_KEY") in (None, "", "replace-with-a-long-random-text"):
        raise RuntimeError("CARECONNECT_SECRET_KEY is not set. Put a long random text in .env (see .env.example).")
    if not app.config.get("DATABASE_URL"):
        app.config["DATABASE_URL"] = database_url()  # stops with a clear message if unset

    app.teardown_appcontext(close_db)
    app.register_blueprint(auth.bp)
    app.register_blueprint(users.bp)
    app.register_blueprint(patients.bp)
    app.register_blueprint(vitals.bp)
    app.register_blueprint(dashboard.bp)
    app.register_blueprint(notes.bp)
    app.register_blueprint(handovers.bp)
    app.register_blueprint(departments.bp)
    app.register_blueprint(notifications.bp)

    # API errors are always JSON, so pages can show the message (CareConnect.api reads `error`).
    @app.errorhandler(HTTPException)
    def http_error(error):
        if not request.path.startswith("/api/"):
            return error
        return jsonify(error=error.description), error.code

    @app.errorhandler(psycopg.DataError)
    def bad_data(error):
        message = "Some of the text or numbers sent cannot be saved. Please check them."
        if request.path.startswith("/api/"):
            return jsonify(error=message), 400
        return message, 400

    @app.errorhandler(Exception)
    def unexpected_error(error):
        # Undo any half-finished change, log the details, and show a safe message.
        db = g.get("db")
        if db is not None and not db.closed:
            db.rollback()
        app.logger.exception("Unexpected error on %s %s", request.method, request.path)
        if request.path.startswith("/api/"):
            return jsonify(error="Something went wrong on the server. Please refresh the page and check before trying again."), 500
        return "Something went wrong on the server.", 500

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
    app.run(debug=True)
