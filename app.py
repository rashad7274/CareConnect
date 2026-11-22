"""CareConnect Flask application.

Run:
    python seed.py      (first time only - creates the database)
    python app.py       then open http://localhost:5000
"""

from flask import Flask, jsonify

from db import DATABASE_PATH, close_db, get_db

app = Flask(__name__, static_folder="static", static_url_path="")
app.config["DATABASE"] = DATABASE_PATH
app.teardown_appcontext(close_db)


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


if __name__ == "__main__":
    if not DATABASE_PATH.exists():
        raise SystemExit("Database not found. Run 'python seed.py' first.")
    app.run(debug=True)
