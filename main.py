import os
import sqlite3
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, session, g, jsonify, flash
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config.update(
    SECRET_KEY="tracker-secret-key",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=24),
)


# ---------- DB ----------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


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
        email = request.form.get("email")
        password = request.form.get("password")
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
    email = request.form.get("email")
    password = request.form.get("password")
    if not email or not password:
        flash("Введите email и пароль", "error")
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
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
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

    return render_template(
        "index.html",
        habits=habits_list,
        weights=weights,
        user_email=session["user_email"]
    )


# ---------- SETTINGS ----------
@app.route("/settings")
def settings():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("settings.html", user_email=session["user_email"])


# ---------- API ----------
@app.route("/api/habit/add", methods=["POST"])
def add_habit():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json()
    create_date = datetime.utcnow().date().isoformat()
    db = get_db()
    cur = db.cursor()
    cur.execute(
        "INSERT INTO habits (user_id, name, create_date, frequency, days, quantity, reminder_time) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (session["user_id"], data["name"], create_date, data.get("frequency"), data.get("days"), data.get("quantity"),
         data.get("reminder_time")),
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
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/weight/add", methods=["POST"])
def add_weight():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json()
    today = datetime.utcnow().date().isoformat()
    db = get_db()
    existing = db.execute(
        "SELECT id FROM weight WHERE user_id=? AND date=?",
        (session["user_id"], today)
    ).fetchone()
    if existing:
        db.execute(
            "UPDATE weight SET value=? WHERE id=?",
            (data["value"], existing["id"])
        )
    else:
        db.execute(
            "INSERT INTO weight (user_id, value, date) VALUES (?, ?, ?)",
            (session["user_id"], data["value"], today)
        )
    db.commit()
    return jsonify({"ok": True})


@app.route("/api/calendar", methods=["GET"])
def get_calendar_data():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401
    db = get_db()
    today = datetime.utcnow()
    first_day = today.replace(day=1).date()
    last_day = (today.replace(month=today.month % 12 + 1, day=1) - timedelta(days=1)).date()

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
        total = sum(1 for h in habits if h["create_date"] <= date_str and
                    (h["frequency"] == 'daily' or (
                                h["frequency"] == 'weekly' and weekday in (h["days"].split(',') if h["days"] else []))))
        if date_str in data:
            data[date_str]["total"] = total
        else:
            data[date_str] = {"completed": 0, "total": total}
        current_day += timedelta(days=1)

    return jsonify(data)


if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=8080)