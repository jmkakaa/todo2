import os
import re
import sqlite3
from calendar import monthrange
from datetime import datetime, timedelta
from functools import wraps
from typing import Callable, Iterable, Optional

from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config.update(
    SECRET_KEY="tracker-secret-key",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=24),
)


def login_required(view: Callable) -> Callable:
    """Ensure that a user is authenticated before accessing the view."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def _normalize_days(days: Optional[str]) -> Optional[str]:
    """Sanitise and normalise comma separated list of days."""

    if not days:
        return None
    parts: Iterable[str] = (part.strip() for part in days.split(","))
    cleaned = [
        p.title()
        for p in parts
        if re.fullmatch(r"[A-Za-z]{2,3}", p)
    ]
    return ",".join(dict.fromkeys(cleaned)) or None


# ---------- DB ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.before_request
def make_session_permanent():
    if session.get("user_id"):
        session.permanent = True


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE,
            password_hash TEXT
        );
        CREATE TABLE IF NOT EXISTS habits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            name TEXT,
            create_date TEXT,
            frequency TEXT,  -- 'daily', 'weekly'
            days TEXT,  -- e.g. 'Mon,Tue,Wed' for weekly
            quantity INTEGER,
            reminder_time TEXT,  -- 'HH:MM'
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS habit_completions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            habit_id INTEGER,
            date TEXT,
            done INTEGER DEFAULT 0,
            FOREIGN KEY (habit_id) REFERENCES habits(id)
        );
        CREATE TABLE IF NOT EXISTS weight (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            value REAL,
            date TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
    """)
    db.commit()
    db.close()


# ---------- AUTH ----------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Неверный email или пароль", "error")
            return redirect(url_for("login"))
        session["user_id"] = user["id"]
        session["user_email"] = user["email"]
        session.permanent = True
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/register", methods=["POST"])
def register():
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    if not email or not password:
        flash("Введите email и пароль", "error")
        return redirect(url_for("login"))
    if len(password) < 6:
        flash("Пароль должен содержать минимум 6 символов", "error")
        return redirect(url_for("login"))
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            (email, generate_password_hash(password))
        )
        db.commit()
        flash("Регистрация успешна! Теперь войдите.", "success")
    except sqlite3.IntegrityError:
        flash("Этот email уже зарегистрирован", "error")
    return redirect(url_for("login"))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Вы вышли из аккаунта", "success")
    return redirect(url_for("login"))


# ---------- DASHBOARD ----------
@app.route("/")
@login_required
def dashboard():
    user_id = session["user_id"]
    today = datetime.utcnow().date().isoformat()
    db = get_db()

    # Habits
    habits = db.execute(
        "SELECT * FROM habits WHERE user_id=?", (user_id,)
    ).fetchall()
    habits_list = []
    for h in habits:
        completion = db.execute(
            "SELECT done FROM habit_completions WHERE habit_id=? AND date=?",
            (h["id"], today)
        ).fetchone()
        done = completion["done"] if completion else 0
        habits_list.append(dict(h) | {"done": done})

    # Weights
    weights = db.execute(
        "SELECT date, value FROM weight WHERE user_id=? ORDER BY date ASC", (user_id,)
    ).fetchall()
    weight_entries = [dict(w) for w in weights]

    return render_template(
        "index.html",
        habits=habits_list,
        weights=weight_entries,
        user_email=session["user_email"]
    )


# ---------- SETTINGS ----------
@app.route("/settings")
@login_required
def settings():
    return render_template("settings.html", user_email=session["user_email"])


# ---------- API ----------
@app.route("/api/habit/add", methods=["POST"])
def add_habit():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Название обязательно"}), 400

    frequency = data.get("frequency") or "daily"
    if frequency not in {"daily", "weekly"}:
        return jsonify({"error": "Недопустимая частота"}), 400

    days = _normalize_days(data.get("days")) if frequency == "weekly" else None
    quantity = data.get("quantity")
    quantity_val = None
    if quantity not in (None, ""):
        try:
            quantity_val = int(quantity)
            if quantity_val < 1:
                raise ValueError
        except (TypeError, ValueError):
            return jsonify({"error": "Количество должно быть положительным целым"}), 400

    reminder_time = data.get("reminder_time") or None
    if reminder_time and not re.fullmatch(r"\d{2}:\d{2}", reminder_time):
        return jsonify({"error": "Неверный формат времени"}), 400

    create_date = datetime.utcnow().date().isoformat()
    db = get_db()
    cur = db.cursor()
    cur.execute(
        """
        INSERT INTO habits (user_id, name, create_date, frequency, days, quantity, reminder_time)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session["user_id"],
            name,
            create_date,
            frequency,
            days,
            quantity_val,
            reminder_time,
        ),
    )
    habit_id = cur.lastrowid
    db.commit()
    return jsonify({"ok": True, "id": habit_id})


@app.route("/api/habit/toggle/<int:habit_id>", methods=["POST"])
def toggle_habit(habit_id):
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    today = datetime.utcnow().date().isoformat()
    db = get_db()
    habit = db.execute(
        "SELECT id FROM habits WHERE id=? AND user_id=?",
        (habit_id, session["user_id"]),
    ).fetchone()
    if not habit:
        return jsonify({"error": "not_found"}), 404
    completion = db.execute(
        "SELECT id, done FROM habit_completions WHERE habit_id=? AND date=?",
        (habit_id, today)
    ).fetchone()

    if completion:
        new_done = 1 - completion["done"]
        db.execute(
            "UPDATE habit_completions SET done=? WHERE id=?",
            (new_done, completion["id"])
        )
    else:
        db.execute(
            "INSERT INTO habit_completions (habit_id, date, done) VALUES (?, ?, 1)",
            (habit_id, today)
        )
        new_done = 1
    db.commit()
    return jsonify({"ok": True, "done": new_done})


@app.route("/api/weight/add", methods=["POST"])
def add_weight():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(silent=True) or {}
    try:
        value = float(data["value"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "Некорректное значение веса"}), 400
    if value <= 0:
        return jsonify({"error": "Вес должен быть положительным"}), 400
    today = datetime.utcnow().date().isoformat()
    db = get_db()
    existing = db.execute(
        "SELECT id FROM weight WHERE user_id=? AND date=?",
        (session["user_id"], today)
    ).fetchone()
    if existing:
        db.execute(
            "UPDATE weight SET value=? WHERE id=?",
            (value, existing["id"])
        )
    else:
        db.execute(
            "INSERT INTO weight (user_id, value, date) VALUES (?, ?, ?)",
            (session["user_id"], value, today)
        )
    db.commit()
    return jsonify({"ok": True, "value": value, "date": today})


@app.route("/api/calendar", methods=["GET"])
def get_calendar_data():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    db = get_db()
    today = datetime.utcnow()
    first_day = today.replace(day=1).date()
    days_in_month = monthrange(today.year, today.month)[1]
    last_day = today.replace(day=days_in_month).date()

    # Fetch completions
    completions = db.execute("""
        SELECT date, SUM(done) as completed
        FROM habit_completions hc
        JOIN habits h ON hc.habit_id = h.id
        WHERE h.user_id = ? AND date BETWEEN ? AND ?
        GROUP BY date
    """, (session["user_id"], first_day.isoformat(), last_day.isoformat())).fetchall()

    data = {c["date"]: {"completed": c["completed"]} for c in completions}

    # Fetch all habits with create_date, frequency, days
    habits = db.execute(
        "SELECT id, create_date, frequency, days FROM habits WHERE user_id=?", (session["user_id"],)
    ).fetchall()

    # For each day, calculate total applicable habits
    current_day = first_day
    while current_day <= last_day:
        date_str = current_day.isoformat()
        weekday = current_day.strftime('%a')
        total = sum(
            1
            for h in habits
            if h["create_date"] <= date_str
            and (
                h["frequency"] == "daily"
                or (
                    h["frequency"] == "weekly"
                    and weekday in (h["days"].split(",") if h["days"] else [])
                )
            )
        )
        if date_str in data:
            data[date_str]["total"] = total
        else:
            data[date_str] = {"completed": 0, "total": total}
        current_day += timedelta(days=1)

    return jsonify(data)


if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=8080)
