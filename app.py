from datetime import datetime, date, timedelta, timezone
from dateutil.relativedelta import relativedelta    # pip install python-dateutil
from flask import Flask, jsonify, redirect, render_template, request, session
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate
from flask_session import Session
from flask_sqlalchemy import SQLAlchemy
from livereload import Server   # temp testing
import os
import signal   # for livereload
import sys  # for livereload
from tornado.ioloop import IOLoop   # for livereload
from redis import Redis
from sqlalchemy import select, case, delete, update
from sqlalchemy.exc import IntegrityError
import uuid # for generating series_id strings
from werkzeug.security import check_password_hash, generate_password_hash

from helpers import apology, login_required, generate_missing_occurrences_for_series, rebuild_series_from_task, to_utc_from_local, from_utc_to_local, get_local_today, ensure_repeats
from models import db, User, Task

app = Flask(__name__)

# Get the base directory of the project
basedir = os.path.abspath(os.path.dirname(__file__))

# Set the database URI with an absolute path
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{os.path.join(basedir, 'task_habit_tracker.db')}"

# app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///tasktracker.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
# Configure session to use filesystem (instead of signed cookies)
app.config["SESSION_PERMANENT"] = False
app.config["SESSION_TYPE"] = "filesystem" 
Session(app)

db.init_app(app)

migrate = Migrate(app, db)

# to use flask-migrate:
# =====================
# from flask_migrate import Migrate
# pip install flask-migrate
# migrate = Migrate(app, db)

# terminal commands:
# ------------------
# for powershell type:
# $env:FLASK_APP="app.py" #(Replace app.py with Python file name containing Flask)

# (first time):
# flask db init
# flask db migrate
# flask db upgrade

# (afterwards normal DB upgrade):
# flask db migrate
# flask db upgrade

# (if error afterwards before migrate):
# flask db stamp head


with app.app_context():
    db.create_all()
    # db.drop_all()


@app.after_request
def after_request(response):
    """Ensure responses aren't cached"""
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Expires"] = 0
    response.headers["Pragma"] = "no-cache"
    return response


# -------------------------
# Before Request
# -------------------------
@app.before_request
def ensure_session_user_exists():
    # if no session user, nothing to do
    user_id = session.get("user_id")
    if not user_id:
        return None

    # check whether that user exists in DB
    exists = db.session.execute(select(User.id).where(User.id == user_id)).scalar_one_or_none()
    if exists:
        return None  # all good
    # user_id in session but not in DB -> clear session and redirect to login
    session.clear()
    # if request is AJAX (fetch), return JSON; otherwise redirect.
    if request.headers.get("Accept", "").startswith("application/json") or request.is_json:
        # AJAX client expects JSON; return a 401-like JSON so client can handle it
        return jsonify({"error": "session_invalid"}), 401
    return redirect("/login")


@app.before_request
def ensure_tz_offset():
    if "user_id" in session and "tz_offset" not in session:
        session["tz_offset"] = 0


# =============================
# Redis + Flask-Limiter setup (2s cooldown)
# =============================
# Redis client
redis_client = Redis(host="localhost", port=6379, db=0, decode_responses=True)

# Flask-Limiter setup with Redis storage
def limit_key_func():
    # Use user_id if logged in, else fallback to IP address
    return str(session.get("user_id") or get_remote_address())

# (Optional) Redis health check (to fail gracefully)
try:
    redis_client.ping()
    limiter = Limiter(
        key_func=limit_key_func,
        storage_uri="redis://localhost:6379",   # Redis backend
        app=app,
        default_limits=[]   # Disable global limits; only per-route
    )
except Exception as e:
    print("⚠️ Redis not available, falling back to in-memory limiter.")
    limiter = Limiter(
        key_func=limit_key_func,
        app=app,
        default_limits=[]
    )


#  Custom JSON response for cooldown (429 Too Many Requests)
@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({
        "success": False,
        "error": "Please wait a few seconds before adding another task."
    }), 429


# -------------------------
# Store timezone in session
# -------------------------
@app.route("/set-tz", methods=["POST"])
@login_required
def set_tz():
    data = request.get_json() or {}
    try:
        session["tz_offset"] = int(data.get("tz_offset", 0))
    except Exception:
        session["tz_offset"] = 0
    return "", 204


# -------------------------
# Routes
# -------------------------
@app.route("/")
@login_required
def index():

    user_id = session["user_id"]

    username = db.session.execute(select(User.username).where(User.id == user_id)).scalar()

    # TZ-safe patch
    ensure_repeats(user_id)

    # get user's local today and build proper local midnight range
    local_today = get_local_today()
    start_local = datetime.combine(local_today, datetime.min.time())
    end_local = start_local + timedelta(days=1)

    # convert local window to UTC range for queries
    start_utc = to_utc_from_local(start_local)
    end_utc = to_utc_from_local(end_local)

    # ensure tz-aware datetimes
    if start_utc.tzinfo is None:
        start_utc = start_utc.replace(tzinfo=timezone.utc)
    if end_utc.tzinfo is None:
        end_utc = end_utc.replace(tzinfo=timezone.utc)

    priority_order = case(
        (Task.priority == "high", 1),
        (Task.priority == "medium", 2),
        (Task.priority == "low", 3),
        else_= 4
    )

    # Tasks (one-time) due today and NOT completed
    tasks_today = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.repeat == "none",
        Task.is_completed == False,
        Task.due_date >= start_utc,   # use UTC 1 day range
        Task.due_date < end_utc
    ).order_by(priority_order, Task.due_date)).scalars().all()

    # Habits (repeat != "none") due today and NOT completed (active habits)
    habits_today = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.repeat != "none",
        Task.is_completed == False,
        Task.due_date >= start_utc,   # same UTC 1 day range
        Task.due_date < end_utc
    ).order_by(priority_order, Task.due_date)).scalars().all()

    # Completed items TODAY (both tasks & habits)
    completed_all = db.session.execute(
        select(Task)
        .where(
            Task.user_id == user_id,
            Task.is_completed == True,
            Task.completed_at != None,
            Task.completed_at >= start_utc,
            Task.completed_at < end_utc
        )
        .order_by(Task.completed_at.desc())
    ).scalars().all()

    # Double-check completion by converting back to local
    completed_today = []
    for t in completed_all:
        local_completed = from_utc_to_local(t.completed_at)
        if local_completed.date() == local_today:
            completed_today.append(t)

    return render_template("index.html", username=username, tasks_today=tasks_today, habits_today=habits_today, completed_today=completed_today)


@app.route("/upcoming")
@login_required
def upcoming():

    user_id = session["user_id"]

    username = db.session.execute(select(User.username).where(User.id == user_id)).scalar()

    # TZ-safe patch
    ensure_repeats(user_id)
    
    # Local reference points
    today_local = get_local_today()

    tomorrow_local = today_local + timedelta(days=1)

    # Convert to UTC boundaries
    today_utc = to_utc_from_local(today_local.isoformat())
    tomorrow_utc = to_utc_from_local(tomorrow_local.isoformat())
    end_utc = today_utc + timedelta(days=30)
    
    if today_utc.tzinfo is None:
        today_utc = today_utc.replace(tzinfo=timezone.utc)
    if tomorrow_utc.tzinfo is None:
        tomorrow_utc = tomorrow_utc.replace(tzinfo=timezone.utc)
    if end_utc.tzinfo is None:
        end_utc = end_utc.replace(tzinfo=timezone.utc)

    # upcoming tasks
    upcoming_tasks = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.is_completed == False,
        Task.repeat == "none",
        Task.due_date != None,
        Task.due_date >= tomorrow_utc,
        Task.due_date <= end_utc
    ).order_by(Task.due_date)).scalars().all()

    # upcoming habits (weekly, monthly)
    upcoming_habits = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.is_completed == False,
        # Task.repeat.in_(("weekly", "monthly")),
        Task.repeat != "none",
        Task.due_date != None,
        Task.due_date >= tomorrow_utc,
        Task.due_date <= end_utc
    ).order_by(Task.due_date)).scalars().all()

    for task in upcoming_tasks:
        task.due_date_local = from_utc_to_local(task.due_date)
    
    for habit in upcoming_habits:
        habit.due_date_local = from_utc_to_local(habit.due_date)

    return render_template("upcoming.html", username=username, upcoming_tasks=upcoming_tasks, upcoming_habits=upcoming_habits)


@app.route("/tasks")
@login_required
def tasks_missed_completed():

    user_id = session["user_id"]

    username = db.session.execute(select(User.username).where(User.id == user_id)).scalar()

    # TZ-safe patch
    ensure_repeats(user_id)
    
    today_local = get_local_today()

    tomorrow_local = today_local + timedelta(days=1)

    # Convert local midnight to UTC
    today_utc = to_utc_from_local(today_local.isoformat())
    start_utc = to_utc_from_local((today_local - timedelta(days=7)).isoformat())
    tomorrow_utc = to_utc_from_local(tomorrow_local.isoformat())

    # Ensure tz-aware datetimes
    if today_utc.tzinfo is None:
        today_utc = today_utc.replace(tzinfo=timezone.utc)
    if start_utc.tzinfo is None:
        start_utc = start_utc.replace(tzinfo=timezone.utc)

    missed_tasks = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.is_completed == False,
        Task.repeat == "none",
        Task.due_date != None,
        Task.due_date < today_utc,
        Task.due_date >= start_utc
    ).order_by(Task.due_date.desc())).scalars().all()

    completed_tasks = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.is_completed == True,
        Task.repeat == "none",
        Task.completed_at != None,
        Task.completed_at < tomorrow_utc,
        Task.completed_at >= start_utc
    ).order_by(Task.completed_at.desc())).scalars().all()

    for task in missed_tasks:
        task.due_date_local = from_utc_to_local(task.due_date)
    
    for task in completed_tasks:
        task.completed_at_local = from_utc_to_local(task.completed_at)

    return render_template("tasks.html", username=username, completed_tasks=completed_tasks, missed_tasks=missed_tasks)


@app.route("/habits")
@login_required
def habits_page():

    user_id = session["user_id"]

    username = db.session.execute(select(User.username).where(User.id == user_id)).scalar()

    # TZ-safe patch
    ensure_repeats(user_id)

    # local 'today' for the user (date)
    today_local = get_local_today()

    # number of days to show
    DAYS = 30

    # Build last N local dates in ascending order (oldest -> newest) for template
    days_local = [today_local - timedelta(days=i) for i in reversed(range(DAYS))]

    # Convert endpoints of the local window to UTC datetimes for DB query:
    # lower bound = start (midnight) of oldest local day (inclusive)
    lower_local = datetime.combine(days_local[0], datetime.min.time())
    # upper bound = start (midnight) of (today_local + 1 day) (exclusive)
    upper_local = datetime.combine(today_local + timedelta(days=1), datetime.min.time())

    lower_bound_utc = to_utc_from_local(lower_local)
    upper_bound_utc = to_utc_from_local(upper_local)

    # make sure tz-aware UTC
    if lower_bound_utc.tzinfo is None:
        lower_bound_utc = lower_bound_utc.replace(tzinfo=timezone.utc)
    if upper_bound_utc.tzinfo is None:
        upper_bound_utc = upper_bound_utc.replace(tzinfo=timezone.utc)

    # Active series (non-retired and started already)
    active_series_ids = db.session.execute(
        select(Task.series_id).where(
            Task.user_id == user_id,
            Task.repeat != "none",
            Task.series_id != None,
            Task.is_series_retired == False
        ).distinct()
    ).scalars().all()

    # Filter out series whose first occurrence starts in the future (after user's today)
    filtered_active = []
    # compute today's start in UTC for comparison once
    today_start_utc = to_utc_from_local(datetime.combine(today_local, datetime.min.time()))
    if today_start_utc.tzinfo is None:
        today_start_utc = today_start_utc.replace(tzinfo=timezone.utc)

    for sid in active_series_ids:
        first_due = db.session.execute(
            select(Task.due_date).where(
                Task.series_id == sid,
                Task.user_id == user_id
            ).order_by(Task.due_date.asc()).limit(1)
        ).scalar_one_or_none()

        if not first_due:
            continue

        # normalize to tz-aware UTC for comparison
        if isinstance(first_due, date) and not isinstance(first_due, datetime):
            first_due = datetime.combine(first_due, datetime.min.time(), tzinfo=timezone.utc)
        elif first_due.tzinfo is None:
            first_due = first_due.replace(tzinfo=timezone.utc)

        if first_due <= today_start_utc:
            filtered_active.append(sid)
    active_series_ids = filtered_active

    # Retired series IDs
    retired_series_ids = db.session.execute(
        select(Task.series_id).where(
            Task.user_id == user_id,
            Task.repeat != "none",
            Task.series_id != None,
            Task.is_series_retired == True
        ).distinct()
    ).scalars().all()

    # Fetch all relevant tasks once between lower_bound_utc (inclusive) and upper_bound_utc (exclusive).
    # This includes both completed and uncompleted occurrences so the template can show habits status.
    recent_tasks = db.session.execute(
        select(Task).where(
            Task.user_id == user_id,
            Task.due_date >= lower_bound_utc,
            Task.due_date < upper_bound_utc
        )
    ).scalars().all()

    # Helper: convert stored UTC datetime to user's local calendar date (date object)
    def normalize_to_local_date(value):
        if not value:
            return None

        # from_utc_to_local should return a datetime (or None). Be defensive.
        local_dt = from_utc_to_local(value)

        # If it's a datetime, return date()
        if isinstance(local_dt, datetime):
            return local_dt.date()

        # If it's a string, try a couple of parses
        if isinstance(local_dt, str):
            try:
                return datetime.fromisoformat(local_dt).date()
            except Exception:
                # fallback if it's a date-only string like 'YYYY-MM-DD'
                return date.fromisoformat(local_dt)

        # If already a date-like
        if isinstance(local_dt, date):
            return local_dt

        # Unexpected type: return None
        return None

    def same_local_day(a, b):
        """Compare two values (date or datetime) as calendar dates."""
        if a is None or b is None:
            return False
        if isinstance(a, datetime):
            a = a.date()
        if isinstance(b, datetime):
            b = b.date()
        return a == b

    def build_occurrences(series_ids):
        occurrences = {}
        for sid in series_ids:
            # representative (latest) metadata for this habit
            rep = db.session.execute(
                select(Task).where(
                    Task.user_id == user_id,
                    Task.series_id == sid
                ).order_by(Task.due_date.desc()).limit(1)
            ).scalar_one_or_none()

            row = []
            for local_day in days_local:
                matched = next(
                    (
                        t for t in recent_tasks
                        if t.series_id == sid
                        and same_local_day(normalize_to_local_date(t.due_date), local_day)
                    ),
                    None
                )
                row.append({"date": local_day, "task": matched})
            occurrences[sid] = {"habit": rep, "row": row}
        return occurrences

    active_occurrences = build_occurrences(active_series_ids)
    retired_occurrences = build_occurrences(retired_series_ids)

    # Render template with days as local date objects (template uses d.strftime)
    return render_template("habits.html", username=username, days=days_local, active_occurrences=active_occurrences, retired_occurrences=retired_occurrences)


# -------------------------
# CRUD endpoints (AJAX)
# -------------------------
@app.route("/add", methods=["POST"])
@login_required
@limiter.limit("1 per 2 seconds")   # ⏱ 2-second cooldown per user
def add_task():

    user_id = session["user_id"]

    data = request.get_json() or {}

    title = (data.get("title") or "").strip()
    if not title:
        return jsonify({"success": False, "error": "Title cannot be empty"}), 400
    
    # TZ-safe patch
    ensure_repeats(user_id)

    due_raw = data.get("due_date")

    try:
        if due_raw:
            # convert client-local date → UTC datetime (local midnight → UTC)
            due_date = to_utc_from_local(due_raw)
        else:
            # default to “today” in user's timezone → convert to UTC
            local_today = get_local_today()
            due_date = to_utc_from_local(local_today.isoformat())
    except Exception:
        return jsonify({"success": False, "error": "Date conversion failed"}), 400

    # ensure tz-aware UTC
    if due_date.tzinfo is None:
        due_date = due_date.replace(tzinfo=timezone.utc)
    else:
        due_date = due_date.astimezone(timezone.utc)
    
    # # Block adding tasks/habits in the past
    # # CHECK FOR TIMEZONE CONSISTENCY
    # if due_date < date.today():
    #     return jsonify({"success": False, "error": "Cannot add tasks or habits in the past"}), 400

    repeat_val = data.get("repeat") or "none"

    # generate a series_id only for repeating items - use uuid4 string
    series_id_val = None
    if repeat_val != "none":
        # If client sends a series_id (editing an existing series), keep it; otherwise create new
        series_id_val = data.get("series_id") or f"{session['user_id']}-{uuid.uuid4()}"

    # CHECK FOR: id and user_id
    # CHECK FOR: id and user_id
    new_task = Task(
        # id=data.get("id"),
        user_id=user_id,
        title=title,
        notes=data.get("notes") or "",
        priority=data.get("priority") or "medium",
        repeat=repeat_val,
        due_date=due_date,
        created_at=datetime.now(timezone.utc),
        is_completed=False,
        series_id=series_id_val
    )

    try:
        db.session.add(new_task)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 500

    # CHECK FOR: id and user_id
    # CHECK FOR: id and user_id
    return (jsonify({
        "success": True,
        "task": {
            "id": new_task.id,
            "title": new_task.title,
            "notes": new_task.notes or "",
            "priority": new_task.priority,
            "repeat": new_task.repeat,
            "due_date": from_utc_to_local(new_task.due_date).isoformat(),
            "is_completed": new_task.is_completed,
            "series_id": new_task.series_id
        }
    }), 201)


# convert id to int becuase dataset.id returns string
@app.route("/delete/<int:task_id>", methods=["DELETE"])
@login_required
def delete_task(task_id):

    user_id = session["user_id"]

    task = db.session.execute(select(Task).where(
        Task.id == task_id,
        Task.user_id == user_id
    )).scalar_one_or_none()

    if not task:
        return jsonify({"error": "not found"}), 404

    sid = task.series_id
    is_repeating = (task.repeat != "none")
    due_iso = task.due_date.isoformat() if task.due_date else None

    # TZ-safe patch
    ensure_repeats(user_id)
    
    today_local = get_local_today()
    
    # Retire entire series before deleting this task
    if sid:
        # Mark series retired
        db.session.execute(
            update(Task)
            .where(
                Task.user_id == user_id,
                Task.series_id == sid
            )
            .values(is_series_retired=True)
        )
        db.session.flush()

        # Delete future occurrences (due_date > deleted task)
        if task.due_date:
            db.session.execute(
                delete(Task)
                .where(
                    Task.user_id == user_id,
                    Task.series_id == sid,
                    Task.due_date > task.due_date
                )
            )
            db.session.flush()
    
    # Now safely delete this specific task
    db.session.delete(task)
    db.session.commit()

    # If this was a repeating occurrence, record it in session so generator won't recreate it.
    # We store a small list of dicts: {'series_id': str, 'due_date': 'YYYY-MM-DD', 'ts': 'YYYY-MM-DD'}
    if is_repeating and sid and due_iso:
        recent = session.get("recently_deleted", [])
        if not isinstance(recent, list):
            recent = []
        
        # append new prune older entries (keep up to 30 days)
        # recent.append({"series_id": sid, "due_date": due_iso, "ts": today_local.isoformat()})
        recent.append({"series_id": sid, "due_date": due_iso, "ts": today_local.isoformat()})
        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).date()
        recent = [r for r in recent if datetime.strptime(r["ts"], "%Y-%m-%d").date() >= cutoff]
        session["recently_deleted"] = recent

    return jsonify({"success": True}), 204


# delete all retired (bulk delete)
@app.route("/delete_retired", methods=["DELETE"])
@login_required
def delete_retired_series():

    user_id = session["user_id"]

    # Find all retired series for this user
    retired_tasks = db.session.execute(
        select(Task).where(
            Task.user_id == user_id,
            Task.is_series_retired == True
        )
    ).scalars().all()

    if not retired_tasks:
        return jsonify({"message": "No retired habits to delete."}), 404

    for task in retired_tasks:
        db.session.delete(task)

    db.session.commit()
    return jsonify({"success": True}), 204


@app.route("/task/<int:task_id>", methods=["GET"])
@login_required
def get_task(task_id):

    user_id = session["user_id"]

    task = db.session.execute(select(Task).where(
        Task.id == task_id,
        Task.user_id == user_id
    )).scalar_one_or_none()
    # CHECK FOR: 404
    if not task:
        return jsonify({"error": "not found"}), 404
        # return "no task to update", 404
    
    # TZ-safe patch
    ensure_repeats(user_id)

    # "" or None for due_date
    # "" or None for due_date
    return jsonify({
        "id": task.id,
        "title": task.title,
        "priority": task.priority,
        "due_date": from_utc_to_local(task.due_date) if task.due_date else None,
        "repeat": task.repeat,
        "notes": task.notes or "",
        "is_completed": task.is_completed,
        "series_id": task.series_id
    })


@app.route("/task/<int:task_id>", methods=["PUT"])
@login_required
def update_task(task_id):

    user_id = session["user_id"]

    task = db.session.execute(select(Task).where(
        Task.id == task_id,
        Task.user_id == user_id
    )).scalar_one_or_none()

    if not task:
        return jsonify({"error": "not found"}), 404

    data = request.get_json() or {}
    if not data.get("title") or not data.get("title").strip():
        return jsonify({"error": "empty title"}), 400

    old_repeat = task.repeat
    old_due = task.due_date
    old_series = task.series_id
    old_title = task.title

    # --- normalize and validate new values ---
    new_repeat = (data.get("repeat") or task.repeat or "none").strip().lower()
    if new_repeat not in ["none", "daily", "weekly", "monthly"]:
        new_repeat = "none"
    
    # TZ-safe patch
    ensure_repeats(user_id)

    today = get_local_today()
    today_utc = to_utc_from_local(today.isoformat())

    if today_utc.tzinfo is None:
        today_utc = today_utc.replace(tzinfo=timezone.utc)
    else:
        today_utc = today_utc.astimezone(timezone.utc)

    if data.get("due_date"):
        try:
            new_due = to_utc_from_local(data["due_date"])
        except ValueError:
            return jsonify({"error": "invalid date format"}), 400
        except Exception:
            # covers any unexpected edge cases (bad tz_offset, etc.)
            return jsonify({"error": "date conversion failed"}), 400
        # # Block adding tasks/habits in the past
        # # CHECK FOR TIMEZONE CONSISTENCY
        # if new_due < date.today():
        #     return jsonify({"error": "Cannot set due_date in the past"}), 400
    else:
        new_due = task.due_date

    # ensure tz-aware UTC
    if new_due is not None:
        if new_due.tzinfo is None:
            new_due = new_due.replace(tzinfo=timezone.utc)
        else:
            new_due = new_due.astimezone(timezone.utc)
    
    # prevent setting ancient dates for recurring habits
    if new_due and new_due < (today_utc - timedelta(days=365)) and new_repeat in ("weekly", "monthly"):
        new_due = today_utc - timedelta(days=365)

    new_title = data.get("title", task.title).strip()
    new_priority = data.get("priority", task.priority)
    new_notes = data.get("notes", task.notes)

    def _ensure_utc(dt):
        if dt is None:
            return None
        if isinstance(dt, date) and not isinstance(dt, datetime):
            dt = datetime.combine(dt, datetime.min.time())
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    
    old_due_norm = _ensure_utc(old_due)
    new_due_norm = _ensure_utc(new_due)

    recurrence_changed = (new_repeat != old_repeat) or (old_due_norm != new_due_norm)

    try:
        if recurrence_changed:
            # --- Handle old series cleanup ---
            if old_series:
                # --- Step 1: delete all uncompleted future tasks in old series except the task being edited ---
                db.session.execute(
                    delete(Task).where(
                        Task.user_id == task.user_id,
                        Task.series_id == old_series,
                        Task.id != task.id,
                        Task.due_date > today_utc,
                        Task.is_completed == False
                    )
                )

                # --- Step 2: delete today's task from any series that is NOT the task being edited ---
                db.session.execute(
                    delete(Task).where(
                        Task.user_id == task.user_id,
                        Task.due_date == today_utc,
                        Task.id != task.id,
                        Task.title == old_title,
                        Task.is_completed == False
                    )
                )

                # --- Step 3: Retire the old series completely ---
                db.session.execute(
                    update(Task)
                    .where(
                        Task.user_id == task.user_id,
                        Task.series_id == old_series
                    )
                    .values(is_series_retired=True)
                )
                
                db.session.flush()

            # Apply updates
            task.title = new_title
            task.priority = new_priority
            task.notes = new_notes
            task.due_date = new_due
            task.repeat = new_repeat

            if new_repeat == "none":
                task.series_id = None
                db.session.commit()
            else:
                task.series_id = f"{task.user_id}-{uuid.uuid4()}"
                task.is_series_retired = False  # ensure the new series is active
                db.session.commit()
                try:
                    generate_missing_occurrences_for_series(
                        task.user_id, task.series_id, task.repeat, title_template=task.title, current_task_id=task.id
                    )
                except Exception as e:
                    print("⚠️ generation error:", e)
                    db.session.rollback()

        else:
            task.title = new_title
            task.priority = new_priority
            task.notes = new_notes
            task.due_date = new_due
            task.repeat = new_repeat
            db.session.commit()

            if task.repeat != "none" and old_title != new_title:
                try:
                    rebuild_series_from_task(task)
                except Exception:
                    db.session.rollback()

        return jsonify({
            "success": True,
            "data": {
                "id": task.id,
                "title": task.title,
                "priority": task.priority,
                "due_date": task.due_date.isoformat(),
                # "due_date": from_utc_to_local(task.due_date, tz_offset) if task.due_date else None,
                "repeat": task.repeat,
                "notes": task.notes or "",
                "series_id": task.series_id
            }
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        db.session.rollback()
        return jsonify({"error": "update failed", "details": str(e)}), 500
    

@app.route("/complete/<int:task_id>", methods=["PUT"])
@login_required
def toggle_complete(task_id):

    user_id = session["user_id"]

    task = db.session.execute(select(Task).where(
        Task.id == task_id,
        Task.user_id == user_id
    )).scalar_one_or_none()
    if not task:
        return jsonify({"error": "not found"}), 404
        # return "not found", 404
    
    if not task.is_completed:
        task.is_completed = True
        task.completed_at = datetime.now(timezone.utc)
    else:
        task.is_completed = False
        task.completed_at = None

    db.session.commit()
    
    return jsonify({"success": True, "is_completed": task.is_completed, "completed_at": task.completed_at.isoformat() if task.completed_at else None})


@app.route("/refresh", methods=["GET"])
@login_required
def refresh_today_json():

    user_id = session["user_id"]

    # TZ-safe patch
    ensure_repeats(user_id)

    local_today = get_local_today()
    start_local = datetime.combine(local_today, datetime.min.time())
    end_local = start_local + timedelta(days=1)

    start_utc = to_utc_from_local(start_local)
    end_utc = to_utc_from_local(end_local)

    # ensure tz-aware datetimes
    if start_utc.tzinfo is None:
        start_utc = start_utc.replace(tzinfo=timezone.utc)
    if end_utc.tzinfo is None:
        end_utc = end_utc.replace(tzinfo=timezone.utc)

    priority_order = case(
        (Task.priority == "high", 1),
        (Task.priority == "medium", 2),
        (Task.priority == "low", 3),
        else_= 4
    )

    # Tasks (one-time) due today and NOT completed
    tasks_today = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.repeat == "none",
        Task.is_completed == False,
        Task.due_date >= start_utc,
        Task.due_date < end_utc
    ).order_by(priority_order, Task.due_date)).scalars().all()

    # Habits (repeat != "none") due today and NOT completed (active habits)
    habits_today = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.repeat != "none",
        Task.is_completed == False,
        Task.due_date >= start_utc,
        Task.due_date < end_utc
    ).order_by(priority_order, Task.due_date)).scalars().all()

    # Completed items TODAY (both tasks & habits)
    completed_all = db.session.execute(
        select(Task)
        .where(
            Task.user_id == user_id,
            Task.is_completed == True,
            Task.completed_at != None,
            Task.completed_at >= start_utc,
            Task.completed_at < end_utc
        )
        .order_by(Task.completed_at.desc())
    ).scalars().all()

    completed_today = []
    for t in completed_all:
        local_completed = from_utc_to_local(t.completed_at)
        if local_completed.date() == local_today:
            completed_today.append(t)

    def serialize(t):
        return {
            "id": t.id,
            "title": t.title,
            "priority": t.priority,
            "due_date": from_utc_to_local(t.due_date).isoformat(),
            "repeat": t.repeat,
            "notes": t.notes or "",
            "is_completed": t.is_completed,
            "series_id": t.series_id
        }
    
    return jsonify({
        "tasks_today": [serialize(t) for t in tasks_today],
        "habits_today": [serialize(h) for h in habits_today],
        "completed_today": [{"id": c.id, "title": c.title, "completed_at": from_utc_to_local(c.completed_at).isoformat() if c.completed_at else None} for c in completed_today]
    })


# sync offline
@app.route("/sync_offline", methods=["POST"])
@login_required
def sync_offline():
    """
    Accepts offline-created tasks with local timestamps,
    converts to UTC, and stores them safely.
    """

    user_id = session["user_id"]

    data = request.get_json() or {}
    tasks = data.get("tasks", [])

    # TZ-safe patch
    ensure_repeats(user_id)

    results = []
    for t in tasks:
        try:
            title = (t.get("title") or "").strip()
            if not title:
                continue

            due_raw = t.get("due_date")
            if not due_raw:
                continue

            due_utc = to_utc_from_local(due_raw)
            repeat_val = t.get("repeat") or "none"

            existing = db.session.scalar(
                select(Task).where(
                    Task.user_id == user_id,
                    Task.title == title,
                    Task.due_date == due_utc,
                    Task.repeat == repeat_val
                )
            )
            if existing:
                results.append({"title": title, "status": "exists"})
                continue

            task = Task(
                user_id=user_id,
                title=title,
                notes=t.get("notes") or "",
                priority=t.get("priority") or "medium",
                repeat=repeat_val,
                due_date=due_utc,
                created_at=datetime.now(timezone.utc),
                is_completed=False,
                series_id=t.get("series_id") or (
                    f"{session['user_id']}-{uuid.uuid4()}" if repeat_val != "none" else None
                )
            )
            db.session.add(task)
            results.append({"title": title, "status": "added"})
        except Exception as e:
            db.session.rollback()
            results.append({"title": t.get("title"), "error": str(e)})

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 500

    return jsonify({"success": True, "results": results})


@app.route("/login", methods=["GET", "POST"])
def login():
    # forget any user_id
    session.clear()

    if request.method == "POST":
        username = request.form.get("username")
        if not username or not username.strip():
            return apology("Please provide a username")
        
        if len(username) < 6 or len(username) > 30:
            return apology("Username must be between 6 and 30 characters long")
        
        password = request.form.get("password")
        if not password:
            return apology("Please provide a password")
        
        if len(password) < 8 or len(password) > 64:
            return apology("Password must be between 8 and 64 characters long")

        user = db.session.execute(select(User).where(User.username == username)).scalar_one_or_none()
        if user is None or not check_password_hash(user.hash, password):
            return apology("Invalid username and/or password")
        
        session["user_id"] = user.id

        return redirect("/")
    
    else:
        return render_template("login.html")


@app.route("/logout")
def logout():

    # forget any user_id
    session.clear()

    # redirect to login form
    return redirect("/")


@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":
        username = request.form.get("username")
        if not username or not username.strip():
            return apology("Please provide a username")
        
        if len(username) < 6 or len(username) > 30:
            return apology("Username must be between 6 and 30 characters long")
        
        user = db.session.execute(select(User).where(User.username == username)).scalar_one_or_none()
        if user:
            return apology("Username already exists")
        
        password = request.form.get("password")
        confirmation = request.form.get("confirmation")
        if not password or not confirmation:
            return apology("Please provide a password")
        
        if len(password) < 8 or len(password) > 64:
            return apology("Password must be between 8 and 64 characters long")
        
        if password != confirmation:
            return apology("Passwords do not match")
        
        phash = generate_password_hash(password)

        try:
            new_user = User(username=username, hash=phash)
            db.session.add(new_user)
            db.session.commit()
        except Exception:
            return apology("username already exists")
        
        return redirect("/")
    
    else:
        return render_template("register.html")


# remove or set debug=False before production deployment
# if __name__ == "__main__":
#     app.run(debug=True)


# for livereload
# Run in terminal "python app.py"
# if __name__ == "__main__":
#     app.debug = True
#     server = Server(app.wsgi_app)
#     # server.watch("**/*.*")  # Optional: auto-reload on any file change
#     server.watch("templates/**/*.html")
#     server.watch("static/**/*.css")
#     server.watch("static/**/*.js")
#     server.watch("app.py")
#     server.serve(port=5000, host="127.0.0.1")


# for livereload stop on Ctrl + C and auto restart on next run
def run_server():
    server = Server(app.wsgi_app)
    # server.watch("**/*.*")  # Optional: auto-reload on any file change
    server.watch("templates/**/*.html")
    server.watch("static/**/*.css")
    server.watch("static/**/*.js")
    server.watch("app.py")

    # Graceful shutdown on Ctrl+C
    def handle_exit(signum, frame):
        print("\nStopping livereload server...")
        try:
            server.stop()  # ensures socket release
            IOLoop.current().stop()
        except Exception as e:
            print(f"Warning: could not stop server cleanly ({e})")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_exit)
    signal.signal(signal.SIGTERM, handle_exit)

    try:
        print("Starting livereload server at http://127.0.0.1:5000")
        server.serve(port=5000, host="127.0.0.1", debug=True)
    except OSError as e:
        if "Only one usage" in str(e):
            print("⚠️ Port 5000 is already in use. Try running on another port, e.g. 5001.")
        else:
            raise

if __name__ == "__main__":
    run_server()
    