from datetime import datetime, date, timedelta, timezone
from dateutil.relativedelta import relativedelta    # pip install python-dateutil
from flask import Flask, jsonify, redirect, render_template, request, session, g
# from flask_migrate import Migrate
# from flask_session import Session
# from flask_sqlalchemy import SQLAlchemy
# import os
from sqlalchemy import select, case, delete
# import uuid # for generating series_id strings
# from werkzeug.security import check_password_hash, generate_password_hash
from functools import wraps

from models import db, User, Task


# =============================
# Timezone-safe helper utils
# =============================
def to_utc_from_local(local_val: str | date | datetime) -> datetime:
    """
    Convert local date or datetime + timezone offset (minutes)
    to a UTC-aware datetime (midnight local → UTC equivalent).
    Accepts either a string ('YYYY-MM-DD'), date, or datetime.
    """

    tz_offset = session.get("tz_offset", 0)
    
    # --- normalize input ---
    if not local_val:
        return datetime.utcnow().replace(tzinfo=timezone.utc)

    if isinstance(local_val, str):
        # prefer YYYY-MM-DD (date-only) input
        try:
            local_val = datetime.strptime(local_val, "%Y-%m-%d")
        except ValueError:
            # try ISO full datetime
            local_val = datetime.fromisoformat(local_val)

    if isinstance(local_val, date) and not isinstance(local_val, datetime):
        local_val = datetime.combine(local_val, datetime.min.time())

    # If no timezone offset, assume input is UTC.
    if tz_offset is None:
        if local_val.tzinfo is None:
            return local_val.replace(tzinfo=timezone.utc)
        return local_val.astimezone(timezone.utc)

    offset = timedelta(minutes=tz_offset)
    local_tz = timezone(offset)

    # Attach local timezone and convert to UTC
    if local_val.tzinfo is None:
        local_val = local_val.replace(tzinfo=local_tz)
    else:
        local_val = local_val.astimezone(local_tz)

    return local_val.astimezone(timezone.utc)


def from_utc_to_local(utc_dt: datetime | None) -> datetime:
    """
    Convert UTC datetime to a timezone-adjusted local datetime.
    Always returns a datetime (never a string).
    """

    tz_offset = session.get("tz_offset", 0)

    if not utc_dt:
        return None

    # normalize to datetime
    if isinstance(utc_dt, date) and not isinstance(utc_dt, datetime):
        utc_dt = datetime.combine(utc_dt, datetime.min.time())

    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=timezone.utc)

    if tz_offset is None:
        return utc_dt

    offset = timedelta(minutes=tz_offset)
    local_tz = timezone(offset)
    return utc_dt.astimezone(local_tz)


def get_local_today() -> datetime.date:
    """Return the user's 'today' based on tz_offset."""

    tz_offset = session.get("tz_offset", 0)

    now_utc = datetime.utcnow().replace(tzinfo=timezone.utc)
    if tz_offset is None:
        return now_utc.date()
    offset = timedelta(minutes=tz_offset)
    local_dt = now_utc + offset
    return local_dt.date()


# -------------------------
# Helpers for repeat logic
# -------------------------
def add_interval_to_datetime(dt: datetime, repeat: str) -> datetime:
    """Return d + interval according to repeat: daily, weekly, monthly."""
    if repeat == "daily":
        return dt + timedelta(days=1)
    elif repeat == "weekly":
        return dt + timedelta(weeks=1)
    elif repeat == "monthly":
        return dt + relativedelta(months=1)
    else:
        return dt


def generate_missing_occurrences_for_series(user_id: int, series_id: str, repeat: str, title_template: str = None, current_task_id: int = None):
    """
    Ensure that for a given repeating series (identified by series_id) we have occurrences
    forward until at least today. Fast-forward (create missing occurrences) up to a 30-day
    lookback to avoid creating huge historic sets.
    For weekly/monthly series we also create one future occurrence (the "next upcoming")
    after the last generated due_date passes so that users see the upcoming event.
    """

    tz_offset = session.get("tz_offset", 0)

    # fetch all tasks in that series for the user, order by due_date ascending
    series_tasks = db.session.execute(select(Task).where(
        Task.user_id == user_id,
        Task.series_id == series_id,
        Task.repeat == repeat
    ).order_by(Task.due_date)).scalars().all()

    if not series_tasks:
        return
    
    # skip generation if this series was retired
    if any(t.is_series_retired for t in series_tasks):
        return

    # last (max) due_date present in DB for that series
    max_due = max((t.due_date for t in series_tasks if t.due_date is not None))

    # Ensure max_due is tz-aware UTC
    if isinstance(max_due, date) and not isinstance(max_due, datetime):
        max_due = datetime.combine(max_due, datetime.min.time(), tzinfo=timezone.utc)
    elif max_due.tzinfo is None:
        max_due = max_due.replace(tzinfo=timezone.utc)
    else:
        max_due = max_due.astimezone(timezone.utc)

    utc_now = datetime.now(timezone.utc)

    # compute user's local "today" once
    today_local = get_local_today()

    try:
        days_diff = (utc_now - max_due).days
    except Exception:
        # If something weird remains, force max_due to utc_now - lookback_days (safest fallback)
        days_diff = 0

    # --- Determine dynamic lookback depending on reccurence type ---
    lookback_days = {
        "daily": 30,
        "weekly": 90,
        "monthly": 365
    }.get(repeat, 30)

    # Cap how far back we fast-forward (avoid flooding huge historic sets)
    if days_diff > lookback_days:
        max_due = utc_now - timedelta(days=lookback_days)
    
    # load the user's recently deleted list from session (if any)
    recently_deleted = session.get("recently_deleted", [])
    # normalize to expected structure (defensive)
    if not isinstance(recently_deleted, list):
        recently_deleted = []

    # helper to check whether a (series_id, due_date) was recently deleted
    def was_recently_deleted(sid, d: datetime) -> bool:
        if not sid or not d:
            return False
        d_iso = d.isoformat()
        return any(r.get("series_id") == sid and r.get("due_date") == d_iso for r in recently_deleted)


    # DAILY uses local-date comparison, others stay UTC-instant based
    # Generate missing occurrences up to today (fast-forward)
    while (
        (repeat == "daily" and max_due
                .astimezone(timezone(timedelta(minutes=tz_offset))).date()
            < today_local)
        or
        (repeat != "daily" and max_due < utc_now)
    ):
        next_due = add_interval_to_datetime(max_due, repeat)

        # safety guard: avoid infinite or runaway generation if add_interval_to_datetime misbehaves
        if next_due <= max_due:
            break

        # if next already exists, move max_due forward
        exists = db.session.execute(select(Task).where(
            Task.user_id == user_id,
            Task.series_id == series_id,
            Task.repeat == repeat,
            Task.due_date == next_due
        ).limit(1)).scalar_one_or_none()

        if exists:
            max_due = exists.due_date
            # continue loop in case still < today
            continue

        # If user recently deleted this exact occurrence (hard-delete), skip recreating it.
        if was_recently_deleted(series_id, next_due):
            # advance the cursor and continue without creating a record
            max_due = next_due
            continue

        # create missing occurrence for next_due
        # use the latest title found or provided template
        base_task = series_tasks[-1]
        new_task = Task(
            user_id=user_id,
            title=title_template or base_task.title,
            priority=base_task.priority,
            repeat=repeat,
            due_date=next_due,
            notes=base_task.notes,
            is_completed=False,
            created_at=datetime.now(timezone.utc),
            series_id=series_id,
            is_series_retired=False # ensure new generated task is active
        )
        db.session.add(new_task)
        db.session.commit()
        max_due = next_due

    # For weekly/monthly, after ensuring up-to-today instances exist,
    # create one future occurrence (upcoming) so users can see the next scheduled date.
    # We only do this if the immediate next future doesn't already exist.
    # For daily we don't create extra upcoming (daily tasks show up the next day automatically).
    if repeat in ("weekly", "monthly") and utc_now > max_due:
        # compute candidate upcoming date from the latest max_due
        upcoming_candidate = add_interval_to_datetime(max_due, repeat)
        # if upcoming candidate is strictly > today and not already present, create it
        if upcoming_candidate > utc_now:
            # new guard: skip if any future task already exists
            future_exists = db.session.execute(select(Task.id).where(
                Task.user_id == user_id,
                Task.series_id == series_id,
                Task.repeat == repeat,
                Task.due_date > utc_now
            ).limit(1)).scalar_one_or_none()

            exists_upcoming = db.session.execute(select(Task).where(
                Task.user_id == user_id,
                Task.series_id == series_id,
                Task.repeat == repeat,
                Task.due_date == upcoming_candidate
            ).limit(1)).scalar_one_or_none()

            if (
                not future_exists
                and not exists_upcoming
                and not was_recently_deleted(series_id, upcoming_candidate)
            ):
                base_task = series_tasks[-1]
                new_up = Task(
                    user_id=user_id,
                    title=title_template or base_task.title,
                    priority=base_task.priority,
                    repeat=repeat,
                    due_date=upcoming_candidate,
                    notes=base_task.notes,
                    is_completed=False,
                    created_at=datetime.now(timezone.utc),
                    series_id=series_id,
                    is_series_retired=False # ensure new generated task is active
                )
                db.session.add(new_up)
                db.session.commit()
    # Cleanup: delete any occurrences before the allowed lookback limit
    cutoff_dt = utc_now - timedelta(days=lookback_days)
    result = db.session.execute(
        delete(Task).where(
            Task.user_id == user_id,
            Task.series_id == series_id,
            Task.repeat == repeat,
            Task.due_date < cutoff_dt,
            Task.id != current_task_id
        )
    )
    db.session.commit()

    # for debugging
    deleted_count = result.rowcount or 0
    if deleted_count > 0:
        print(f"🧹 Cleaned up {deleted_count} old task(s) for series {series_id} (before {cutoff_dt.date()})")


def rebuild_series_from_task(task: Task):
    """
    Controlled regeneration when a base occurrence (task) was edited.
    - Deletes future uncompleted occurrences in the same series (due_date > task.due_date).
    - Then regenerates occurrences forward from the stored chain using the task as base.
    This keeps past history intact while cleaning up duplicates.
    """
    
    # If there's no series, nothing to rebuild
    if not task.series_id:
        return
    
    user_id = task.user_id
    series_id = task.series_id
    base_due = task.due_date
    repeat = task.repeat

    # Safety: only run for repeating series
    if repeat == "none":
        return
    
    # Delete all future, uncompleted occurrences for this series
    # (keep past occurrences and any already completed ones to preserve history)
    try:
        db.session.execute(delete(Task).where(
            Task.user_id == user_id,
            Task.series_id == series_id,
            Task.due_date > base_due,
            Task.is_completed == False,
            Task.id != task.id  # don't delete the edited record itself
        ))
        db.session.commit()
    except Exception:
        db.session.rollback()
        # If deletion fails, don't abort generation - continue cautiously.
    
    # Re-generate missing occurrences forward using existing generator.
    # Pass a title_template so generated items match the edited title.
    try:
        generate_missing_occurrences_for_series(user_id, series_id, repeat, title_template=task.title)
    except Exception:
        db.session.rollback()


def auto_generate_repeats_for_user(user_id: int):
    """
    For all repeating task series of the user, ensure occurrences are generated forward
    until the latest due_date >= today (fast-forward). Uses series_id to group chains.
    """

    # fetch distinct series_ids for user where repeat != "none" and series_id is not null
    repeating = db.session.execute(select(Task.series_id, Task.repeat).where(
        Task.user_id == user_id,
        Task.repeat != "none",
        Task.series_id != None
    )).all()

    # the select returns list of tuples; deduplicate
    seen = set()
    for series_id, repeat in repeating:
        if not series_id:
            continue
        key = (series_id, repeat)
        if key in seen:
            continue
        seen.add(key)
        try:
            # We do not pass a title_template here; generate_missing_occurrences will use latest title
            generate_missing_occurrences_for_series(user_id, series_id, repeat)
        except Exception:
            db.session.rollback()


def ensure_repeats(user_id):
    if getattr(g, "_repeats_generated", False):
        return

    auto_generate_repeats_for_user(user_id)

    g._repeats_generated = True


def apology(message, code=400):
    """Render message as an apology to user."""

    def escape(s):
        """
        Escape special characters.

        https://github.com/jacebrowning/memegen#special-characters
        """
        for old, new in [
            ("-", "--"),
            (" ", "-"),
            ("_", "__"),
            ("?", "~q"),
            ("%", "~p"),
            ("#", "~h"),
            ("/", "~s"),
            ('"', "''"),
        ]:
            s = s.replace(old, new)
        return s

    return render_template("apology.html", top=code, bottom=escape(message)), code


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get("user_id") is None:
            return redirect("/login")
        return f(*args, **kwargs)
    
    return decorated_function