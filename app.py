"""Helpdesk: people raise IT tickets, and support staff answer and close them."""
import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

HERE = Path(__file__).parent
PRIORITIES = ("Low", "Normal", "High")
STATUSES = ("Open", "In progress", "Closed")
MIN_PASSWORD = 10

# Checked when an email isn't registered, so a login takes about as long either way.
DUMMY_HASH = generate_password_hash(secrets.token_hex())


def create_app(database=None, secret_key=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE=str(database or HERE / "helpdesk.db"),
        # Without SECRET_KEY set, everyone is logged out when the app restarts.
        SECRET_KEY=secret_key or os.environ.get("SECRET_KEY") or secrets.token_hex(),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1",
        MAX_CONTENT_LENGTH=100_000,
    )

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_db(_error):
        if "db" in g:
            g.pop("db").close()

    with app.app_context():
        db().executescript((HERE / "schema.sql").read_text())

    @app.before_request
    def load_user_and_check_form():
        g.user = None
        if "user_id" in session:
            g.user = db().execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        # Every form carries a token from the session, so other sites can't submit forms for a user.
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            if not secrets.compare_digest(sent.encode(), session.get("csrf", "").encode()) or not sent:
                abort(400, "This form has expired. Go back, refresh the page and try again.")

    def csrf_token():
        return session.setdefault("csrf", secrets.token_hex())

    app.jinja_env.globals.update(csrf_token=csrf_token, PRIORITIES=PRIORITIES, STATUSES=STATUSES)

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            return view(*args, **kwargs) if g.user else redirect(url_for("login"))
        return wrapped

    def start_session(user_id):
        session.clear()
        session["user_id"] = user_id

    def find_ticket(ticket_id):
        """Staff can open any ticket. Everyone else can only open their own."""
        ticket = db().execute(
            "SELECT t.*, u.email FROM tickets t JOIN users u ON u.id = t.user_id WHERE t.id = ?",
            (ticket_id,),
        ).fetchone()
        if ticket is None or (ticket["user_id"] != g.user["id"] and not g.user["is_staff"]):
            abort(404)
        return ticket

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            email = request.form.get("email", "").strip()
            password = request.form.get("password", "")
            if "@" not in email:
                flash("Enter a valid email address.")
            elif len(password) < MIN_PASSWORD:
                flash(f"Use a password of at least {MIN_PASSWORD} characters.")
            else:
                try:
                    with db() as connection:
                        user_id = connection.execute(
                            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                            (email, generate_password_hash(password)),
                        ).lastrowid
                    start_session(user_id)
                    return redirect(url_for("home"))
                except sqlite3.IntegrityError:
                    flash("That email already has an account.")
        return render_template("login.html", heading="Create an account")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip()
            user = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            stored = user["password_hash"] if user else DUMMY_HASH
            if check_password_hash(stored, request.form.get("password", "")) and user:
                start_session(user["id"])
                return redirect(url_for("home"))
            flash("Wrong email or password.")
        return render_template("login.html", heading="Log in")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @login_required
    def home():
        status = request.args.get("status", "")
        query = "SELECT t.*, u.email FROM tickets t JOIN users u ON u.id = t.user_id WHERE 1 = 1"
        values = []
        if not g.user["is_staff"]:
            query += " AND t.user_id = ?"
            values.append(g.user["id"])
        if status in STATUSES:
            query += " AND t.status = ?"
            values.append(status)
        query += """ ORDER BY t.status = 'Closed',
            CASE t.priority WHEN 'High' THEN 0 WHEN 'Normal' THEN 1 ELSE 2 END, t.id"""
        return render_template("home.html", tickets=db().execute(query, values).fetchall(), status=status)

    @app.post("/tickets")
    @login_required
    def create_ticket():
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        priority = request.form.get("priority")
        if not title or not body or priority not in PRIORITIES:
            flash("Fill in the title, details and priority.")
            return redirect(url_for("home"))
        with db() as connection:
            ticket_id = connection.execute(
                "INSERT INTO tickets (user_id, title, priority) VALUES (?, ?, ?)",
                (g.user["id"], title[:200], priority),
            ).lastrowid
            connection.execute(
                "INSERT INTO messages (ticket_id, user_id, body) VALUES (?, ?, ?)",
                (ticket_id, g.user["id"], body),
            )
        return redirect(url_for("view_ticket", ticket_id=ticket_id))

    @app.get("/tickets/<int:ticket_id>")
    @login_required
    def view_ticket(ticket_id):
        ticket = find_ticket(ticket_id)
        messages = db().execute(
            """SELECT m.*, u.email, u.is_staff FROM messages m JOIN users u ON u.id = m.user_id
               WHERE m.ticket_id = ? ORDER BY m.id""",
            (ticket_id,),
        ).fetchall()
        return render_template("ticket.html", ticket=ticket, messages=messages)

    @app.post("/tickets/<int:ticket_id>/messages")
    @login_required
    def reply(ticket_id):
        find_ticket(ticket_id)
        body = request.form.get("body", "").strip()
        if body:
            with db() as connection:
                connection.execute(
                    "INSERT INTO messages (ticket_id, user_id, body) VALUES (?, ?, ?)",
                    (ticket_id, g.user["id"], body),
                )
        return redirect(url_for("view_ticket", ticket_id=ticket_id))

    @app.post("/tickets/<int:ticket_id>/status")
    @login_required
    def set_status(ticket_id):
        find_ticket(ticket_id)
        if not g.user["is_staff"]:
            abort(403)
        status = request.form.get("status")
        if status not in STATUSES:
            abort(400)
        with db() as connection:
            connection.execute("UPDATE tickets SET status = ? WHERE id = ?", (status, ticket_id))
        return redirect(url_for("view_ticket", ticket_id=ticket_id))

    @app.cli.command("make-staff")
    @click.argument("email")
    def make_staff(email):
        """Give a registered user staff access."""
        with db() as connection:
            changed = connection.execute("UPDATE users SET is_staff = 1 WHERE email = ?", (email,)).rowcount
        click.echo(f"{email} is now staff." if changed else "No account has that email.")

    return app


if __name__ == "__main__":
    create_app().run()
