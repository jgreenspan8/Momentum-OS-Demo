#!/usr/bin/env python3
"""
Momentum OS — Kanban Board Server
Serves an interactive kanban board synced to master-todo.md.

Usage:
    python3 scripts/kanban_server.py
    # Opens http://localhost:8765 in browser
"""

import hashlib
import http.server
import json
import os
import re
import socket
import sqlite3
import webbrowser
from datetime import date, datetime, timedelta
from urllib.parse import urlparse, parse_qs
import urllib.request

PORT = 8766
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(SCRIPT_DIR)
TODO_FILE = os.path.join(SKILL_DIR, "output", "tracking", "master-todo.md")
KAIZEN_FILE = os.path.join(SKILL_DIR, "output", "tracking", "daily-kaizen-log.csv")
MOMENTUM_LOG = os.path.join(SKILL_DIR, "output", "tracking", "momentum-log.csv")
HTML_FILE = os.path.join(SCRIPT_DIR, "kanban_board.html")
DB_FILE = os.path.join(SKILL_DIR, "output", "tracking", "momentum.db")
OURA_TOKEN_FILE = os.path.join(SCRIPT_DIR, ".oura_token")
HERO_DIR = os.path.join(SKILL_DIR, "assets", "hero")


# --- Oura Ring API ---

_oura_cache = {"data": None, "fetched_at": None}

def get_oura_token():
    """Read Oura API token from file."""
    try:
        with open(OURA_TOKEN_FILE, "r") as f:
            return f.read().strip()
    except FileNotFoundError:
        return None

def fetch_oura_data():
    """Fetch today's sleep, readiness, and activity from Oura API. Cached for 5 min."""
    # Return cache if fresh (< 5 min)
    if _oura_cache["data"] and _oura_cache["fetched_at"]:
        age = (datetime.now() - _oura_cache["fetched_at"]).total_seconds()
        if age < 300:
            return _oura_cache["data"]

    token = get_oura_token()
    if not token:
        return None

    today = date.today()
    yesterday = today - timedelta(days=1)
    week_ago = today - timedelta(days=7)

    result = {
        "sleep": None,
        "readiness": None,
        "activity": None,
        "sleep_details": None,
        "sleep_week": [],
    }

    headers = {"Authorization": f"Bearer {token}"}

    def oura_get(endpoint, start, end):
        url = f"https://api.ouraring.com/v2/usercollection/{endpoint}?start_date={start}&end_date={end}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            print(f"Oura API error ({endpoint}): {e}")
            return {"data": []}

    # Daily sleep score (today)
    sleep_data = oura_get("daily_sleep", yesterday.isoformat(), today.isoformat())
    if sleep_data["data"]:
        latest = sleep_data["data"][-1]
        result["sleep"] = {
            "score": latest["score"],
            "day": latest["day"],
            "contributors": latest.get("contributors", {}),
        }

    # Sleep details (duration, HR, HRV) — from sleep sessions
    sleep_sessions = oura_get("sleep", (today - timedelta(days=2)).isoformat(), today.isoformat())
    if sleep_sessions["data"]:
        # Get the most recent long_sleep session
        long_sleeps = [s for s in sleep_sessions["data"] if s.get("type") == "long_sleep"]
        if long_sleeps:
            ls = long_sleeps[-1]
            total_sec = ls.get("total_sleep_duration", 0)
            result["sleep_details"] = {
                "total_hours": round(total_sec / 3600, 1),
                "deep_hours": round(ls.get("deep_sleep_duration", 0) / 3600, 1),
                "rem_hours": round(ls.get("rem_sleep_duration", 0) / 3600, 1),
                "light_hours": round(ls.get("light_sleep_duration", 0) / 3600, 1),
                "efficiency": ls.get("efficiency"),
                "avg_hr": ls.get("average_heart_rate"),
                "lowest_hr": ls.get("lowest_heart_rate"),
                "avg_hrv": ls.get("average_hrv"),
                "bedtime_start": ls.get("bedtime_start", ""),
                "bedtime_end": ls.get("bedtime_end", ""),
            }

    # Weekly sleep scores for sparkline
    weekly_sleep = oura_get("daily_sleep", week_ago.isoformat(), today.isoformat())
    result["sleep_week"] = [{"day": s["day"], "score": s["score"]} for s in weekly_sleep.get("data", [])]

    # Daily readiness (today)
    readiness_data = oura_get("daily_readiness", yesterday.isoformat(), today.isoformat())
    if readiness_data["data"]:
        latest = readiness_data["data"][-1]
        result["readiness"] = {
            "score": latest["score"],
            "day": latest["day"],
            "contributors": latest.get("contributors", {}),
            "temp_deviation": latest.get("temperature_deviation"),
        }

    # Daily activity (yesterday — today may not be complete)
    activity_data = oura_get("daily_activity", yesterday.isoformat(), today.isoformat())
    if activity_data["data"]:
        latest = activity_data["data"][-1]
        result["activity"] = {
            "score": latest.get("score"),
            "day": latest["day"],
            "steps": latest.get("steps", 0),
            "active_calories": latest.get("active_calories", 0),
            "total_calories": latest.get("total_calories", 0),
            "walking_distance_m": latest.get("equivalent_walking_distance", 0),
            "contributors": latest.get("contributors", {}),
        }

    _oura_cache["data"] = result
    _oura_cache["fetched_at"] = datetime.now()
    return result

# --- Hero Images ---

def get_hero_images():
    """Scan assets/hero/ directory and return list of image paths."""
    images = []
    if os.path.isdir(HERO_DIR):
        valid_ext = (".jpg", ".jpeg", ".png", ".webp")
        for f in sorted(os.listdir(HERO_DIR)):
            if f.lower().endswith(valid_ext):
                images.append(f"/assets/hero/{f}")
    return {"images": images}


# --- App Settings ---

def db_get_settings():
    """Get all app settings from SQLite."""
    conn = get_db()
    try:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        return {row["key"]: row["value"] for row in rows}
    except Exception:
        return {}
    finally:
        conn.close()

def db_set_setting(key, value):
    """Set an app setting in SQLite."""
    conn = get_db()
    conn.execute(
        "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
        (key, value)
    )
    conn.commit()
    conn.close()


# --- Domain Mapping ---

DOMAIN_MAP = {
    "career / job search": "Career",
    "career": "Career",
    "learning / skill-building": "Learning",
    "learning": "Learning",
    "health": "Health",
    "personal finance": "Finance",
    "finance": "Finance",
    "personal / life": "Personal",
    "personal": "Personal",
    "system / meta": "System",
    "system": "System",
}

DOMAIN_DISPLAY = {
    "Career": "Career / Job Search",
    "Learning": "Learning / Skill-Building",
    "Health": "Health",
    "Finance": "Personal Finance",
    "Personal": "Personal / Life",
    "System": "System / Meta",
}

DOMAIN_ORDER = ["Career", "Learning", "Health", "Finance", "Personal", "System"]

COLUMN_ORDER = ["blocked", "todo", "in_progress", "waiting", "done"]


def generate_id(task, domain, column):
    """Generate a stable ID based on task content so IDs persist across re-parses."""
    raw = f"{task}|{domain}|{column}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]


def normalize_domain(raw):
    cleaned = raw.strip().strip("*").strip()
    return DOMAIN_MAP.get(cleaned.lower(), cleaned)


def domain_display(key):
    return DOMAIN_DISPLAY.get(key, key)


_id_counter = {}

def generate_stable_id(task, domain):
    """Generate a stable ID based on task + domain (not column, so it survives moves)."""
    raw = f"{task}|{domain}"
    base = hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]
    # Handle duplicate task names in same domain
    key = (task, domain)
    count = _id_counter.get(key, 0)
    _id_counter[key] = count + 1
    if count > 0:
        return hashlib.md5(f"{raw}|{count}".encode("utf-8")).hexdigest()[:8]
    return base


def make_task(task, domain, column, notes="", blocked_by="", completed_date="", order=0):
    task_clean = task.strip()
    return {
        "id": generate_stable_id(task_clean, domain),
        "task": task_clean,
        "domain": domain,
        "column": column,
        "notes": notes.strip(),
        "blocked_by": blocked_by.strip(),
        "completed_date": completed_date.strip(),
        "order": order,
    }


# --- Markdown Parser ---

def parse_master_todo(filepath):
    """Parse master-todo.md into a list of task dicts."""
    global _id_counter
    _id_counter = {}  # Reset dedup counter for each parse

    if not os.path.exists(filepath):
        return []

    with open(filepath, "r", encoding="utf-8") as f:
        lines = f.readlines()

    tasks = []
    state = "PREAMBLE"
    current_domain = None
    order_counters = {}

    def next_order(column, domain):
        key = (column, domain)
        order_counters[key] = order_counters.get(key, 0) + 1
        return order_counters[key] - 1

    for line in lines:
        stripped = line.strip()

        # State transitions on ## headers
        if stripped.startswith("## "):
            header_text = stripped.upper()
            if "BLOCKED" in header_text and "DONE" not in header_text:
                state = "BLOCKED"
                current_domain = None
            elif "IN PROGRESS" in header_text:
                state = "IN_PROGRESS"
                current_domain = None
            elif "WAITING" in header_text:
                state = "WAITING"
                current_domain = None
            elif "TO DO" in header_text:
                state = "TODO"
                current_domain = None
            elif "DONE" in header_text:
                state = "DONE"
                current_domain = None
            continue

        # Domain subsection headers within TO DO
        if state == "TODO" and stripped.startswith("### "):
            raw_domain = stripped.lstrip("#").strip()
            current_domain = normalize_domain(raw_domain)
            continue

        # Skip non-data lines
        if not stripped or stripped.startswith("|--") or stripped == "---":
            continue
        if stripped.startswith("| Task") or stripped.startswith("| ---"):
            continue

        # Parse table rows
        if stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]

            if state == "BLOCKED" and len(cells) >= 3:
                task_text, domain_raw, blocked_by = cells[0], cells[1], cells[2]
                domain = normalize_domain(domain_raw)
                tasks.append(make_task(
                    task_text, domain, "blocked",
                    blocked_by=blocked_by,
                    order=next_order("blocked", domain)
                ))

            elif state == "IN_PROGRESS" and len(cells) >= 3:
                task_text, domain_raw, notes = cells[0], cells[1], cells[2]
                domain = normalize_domain(domain_raw)
                tasks.append(make_task(
                    task_text, domain, "in_progress",
                    notes=notes,
                    order=next_order("in_progress", domain)
                ))

            elif state == "WAITING" and len(cells) >= 3:
                task_text, domain_raw, notes = cells[0], cells[1], cells[2]
                domain = normalize_domain(domain_raw)
                tasks.append(make_task(
                    task_text, domain, "waiting",
                    notes=notes,
                    order=next_order("waiting", domain)
                ))

            elif state == "TODO" and current_domain and len(cells) >= 2:
                task_text, notes = cells[0], cells[1]
                tasks.append(make_task(
                    task_text, current_domain, "todo",
                    notes=notes,
                    order=next_order("todo", current_domain)
                ))

            elif state == "DONE" and len(cells) >= 3:
                task_text, domain_raw, completed = cells[0], cells[1], cells[2]
                domain = normalize_domain(domain_raw)
                tasks.append(make_task(
                    task_text, domain, "done",
                    completed_date=completed,
                    order=next_order("done", domain)
                ))

    return tasks


# --- Markdown Serializer ---

def serialize_to_markdown(tasks):
    """Serialize task list back to master-todo.md format."""
    by_column = {}
    for t in tasks:
        by_column.setdefault(t["column"], []).append(t)

    lines = []
    lines.append("# Master To-Do List \u2014 Kanban")
    lines.append("")
    lines.append("Persistent list. Items only get removed when completed. Updated every EOD. Referenced every /morning.")
    lines.append("")
    lines.append("---")
    lines.append("")

    # BLOCKED
    lines.append("## \U0001f534 BLOCKED")
    lines.append("")
    lines.append("| Task | Domain | Blocked By |")
    lines.append("|------|--------|------------|")
    for t in sorted(by_column.get("blocked", []), key=lambda x: (DOMAIN_ORDER.index(x["domain"]) if x["domain"] in DOMAIN_ORDER else 99, x["order"])):
        lines.append(f"| {t['task']} | {t['domain']} | {t['blocked_by']} |")
    lines.append("")
    lines.append("---")
    lines.append("")

    # IN PROGRESS
    lines.append("## \U0001f7e1 IN PROGRESS")
    lines.append("")
    lines.append("| Task | Domain | Deadline / Notes |")
    lines.append("|------|--------|-----------------|")
    for t in sorted(by_column.get("in_progress", []), key=lambda x: (DOMAIN_ORDER.index(x["domain"]) if x["domain"] in DOMAIN_ORDER else 99, x["order"])):
        lines.append(f"| {t['task']} | {t['domain']} | {t['notes']} |")
    lines.append("")
    lines.append("---")
    lines.append("")

    # WAITING ON OTHERS
    lines.append("## \U0001f7e0 WAITING ON OTHERS")
    lines.append("")
    lines.append("| Task | Domain | Waiting On |")
    lines.append("|------|--------|------------|")
    for t in sorted(by_column.get("waiting", []), key=lambda x: (DOMAIN_ORDER.index(x["domain"]) if x["domain"] in DOMAIN_ORDER else 99, x["order"])):
        lines.append(f"| {t['task']} | {t['domain']} | {t['notes']} |")
    lines.append("")
    lines.append("---")
    lines.append("")

    # TO DO (subsections per domain)
    lines.append("## \u2b1c TO DO")
    lines.append("")
    todo_tasks = by_column.get("todo", [])
    by_domain = {}
    for t in todo_tasks:
        by_domain.setdefault(t["domain"], []).append(t)

    for domain_key in DOMAIN_ORDER:
        domain_tasks = by_domain.get(domain_key, [])
        lines.append(f"### {domain_display(domain_key)}")
        lines.append("| Task | Deadline / Notes |")
        lines.append("|------|-----------------|")
        for t in sorted(domain_tasks, key=lambda x: x["order"]):
            lines.append(f"| {t['task']} | {t['notes']} |")
        lines.append("")

    lines.append("---")
    lines.append("")

    # DONE
    lines.append("## \u2705 DONE")
    lines.append("")
    lines.append("| Task | Domain | Completed |")
    lines.append("|------|--------|-----------|")
    for t in sorted(by_column.get("done", []), key=lambda x: (DOMAIN_ORDER.index(x["domain"]) if x["domain"] in DOMAIN_ORDER else 99, x["order"])):
        lines.append(f"| {t['task']} | {t['domain']} | {t['completed_date']} |")
    lines.append("")
    lines.append("---")
    lines.append("")

    return "\n".join(lines)


_undo_stack = []  # Stack of previous .md file contents
MAX_UNDO = 50


def snapshot():
    """Save current .md content to undo stack before any mutation."""
    if os.path.exists(TODO_FILE):
        with open(TODO_FILE, "r", encoding="utf-8") as f:
            _undo_stack.append(f.read())
        if len(_undo_stack) > MAX_UNDO:
            _undo_stack.pop(0)


def undo():
    """Restore the most recent snapshot. Returns True if successful."""
    if not _undo_stack:
        return False
    content = _undo_stack.pop()
    tmp_path = TODO_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp_path, TODO_FILE)
    return True


def save_tasks(tasks):
    """Atomically write tasks to master-todo.md. Snapshots before writing."""
    snapshot()
    content = serialize_to_markdown(tasks)
    tmp_path = TODO_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp_path, TODO_FILE)


# --- Kaizen CSV Parser ---

# All kaizen activities in order
KAIZEN_ACTIVITIES = [
    "Energy (AM)", "Mental Clarity (AM)", "Pain Level (AM)",
    "Energy (PM)", "Mental Clarity (PM)", "Pain Level (PM)",
    "---",
    "Wake Up", "Morning Run", "Sauna", "Cold Shower", "Meditate",
    "1 Liter Water", "Sunlight", "Supplements + Date",
    "Workout", "Core PT", "Med Skin Teeth",
    "Watch Apple", "Bed Dishwasher",
    "---",
    "Speaking Practice", "One Job App", "One Learning",
    "---",
    "Sauna (PM)", "Cold Shower (PM)", "Read 30 Min",
    "Bank Account Check", "NP", "1F", "3 Big Meals",
    "Med Skin Teeth (PM)", "Dishwasher", "Next Day Prep",
]


def parse_kaizen_csv(filepath):
    """Parse daily-kaizen-log.csv into a dict of {activity: {date: value}}."""
    if not os.path.exists(filepath):
        return {}, []

    with open(filepath, "r", encoding="utf-8") as f:
        lines = [l.rstrip("\n") for l in f.readlines()]

    if not lines:
        return {}, []

    # Header has date columns: activity,2026-02-13,2026-02-14,...
    header = lines[0].split(",")
    dates = header[1:]  # skip "activity" column

    data = {}  # {activity: {date: value}}
    row_order = []  # preserve row order

    for line in lines[1:]:
        parts = line.split(",")
        activity = parts[0]
        row_order.append(activity)
        data[activity] = {}
        for i, d in enumerate(dates):
            if i + 1 < len(parts):
                data[activity][d] = parts[i + 1]
            else:
                data[activity][d] = ""

    return data, dates


def get_today_str():
    return date.today().strftime("%Y-%m-%d")


def get_tomorrow_str():
    return (date.today() + timedelta(days=1)).strftime("%Y-%m-%d")


def get_today_label():
    return date.today().strftime("%A, %B %d, %Y")


def get_tomorrow_label():
    return (date.today() + timedelta(days=1)).strftime("%A, %B %d, %Y")


def get_kaizen_today():
    """Get today's kaizen values. Auto-adds today's column if missing."""
    data, dates = parse_kaizen_csv(KAIZEN_FILE)
    today = get_today_str()

    # Use DB habits if available, fall back to hardcoded
    habits = db_get_active_habits()
    activity_keys = [h["csv_key"] for h in habits] if habits else [a for a in KAIZEN_ACTIVITIES if a != "---"]

    values = {}
    for activity in activity_keys:
        if activity in data and today in data[activity]:
            values[activity] = data[activity][today]
        else:
            values[activity] = ""

    return values


def get_kaizen_grid():
    """Get a 7-day rolling grid of kaizen data."""
    data, existing_dates = parse_kaizen_csv(KAIZEN_FILE)
    today = date.today()
    today_str = today.strftime("%Y-%m-%d")

    # Build 7-day range (6 days ago through today)
    dates = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        dates.append(d.strftime("%Y-%m-%d"))

    # Use DB habits if available, fall back to hardcoded
    habits = db_get_active_habits()
    activity_keys = [h["csv_key"] for h in habits] if habits else [a for a in KAIZEN_ACTIVITIES if a != "---"]

    # Build grid: {activity: {date: value}}
    grid = {}
    for activity in activity_keys:
        grid[activity] = {}
        for d in dates:
            if activity in data and d in data[activity]:
                grid[activity][d] = data[activity][d]
            else:
                grid[activity][d] = ""

    return {"data": grid, "dates": dates, "today": today_str}


def save_kaizen_entry(activity, value, target_date=None):
    """Update a single activity value for a given date in the CSV."""
    today = target_date if target_date else get_today_str()

    if not os.path.exists(KAIZEN_FILE):
        # Create new file with today's column
        lines = ["activity," + today]
        for act in KAIZEN_ACTIVITIES:
            if act == "---":
                lines.append("---,---")
            else:
                v = value if act == activity else ""
                lines.append(f"{act},{v}")
        tmp = KAIZEN_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, KAIZEN_FILE)
        return

    with open(KAIZEN_FILE, "r", encoding="utf-8") as f:
        lines = [l.rstrip("\n") for l in f.readlines()]

    header = lines[0].split(",")
    dates = header[1:]

    # Add today's column if missing
    if today not in dates:
        header.append(today)
        dates.append(today)
        lines[0] = ",".join(header)
        for i in range(1, len(lines)):
            lines[i] += ","

    today_idx = dates.index(today) + 1  # +1 because col 0 is "activity"

    # Find and update the activity row
    found = False
    for i in range(1, len(lines)):
        parts = lines[i].split(",")
        if parts[0] == activity:
            # Ensure enough columns
            while len(parts) <= today_idx:
                parts.append("")
            parts[today_idx] = value
            lines[i] = ",".join(parts)
            found = True
            break

    # If activity not found, add it
    if not found:
        parts = [activity] + [""] * len(dates)
        parts[today_idx] = value
        lines.append(",".join(parts))

    tmp = KAIZEN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, KAIZEN_FILE)


# --- SQLite Database ---

def init_db():
    """Initialize SQLite database with north_stars, volumes, volume_logs tables."""
    conn = sqlite3.connect(DB_FILE)
    conn.execute("PRAGMA journal_mode=WAL")
    c = conn.cursor()

    c.execute("""CREATE TABLE IF NOT EXISTS today_tasks (
        task_id TEXT NOT NULL,
        date TEXT NOT NULL,
        position INTEGER DEFAULT 0,
        PRIMARY KEY (task_id, date)
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS today_dismissed (
        task_id TEXT NOT NULL,
        date TEXT NOT NULL,
        PRIMARY KEY (task_id, date)
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS north_stars (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        domain TEXT DEFAULT 'Personal',
        principle TEXT DEFAULT '',
        created TEXT DEFAULT (date('now')),
        archived INTEGER DEFAULT 0
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS volumes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        unit TEXT DEFAULT 'count',
        track_type TEXT DEFAULT 'count',
        domain TEXT DEFAULT 'Personal',
        north_star_id INTEGER,
        created TEXT DEFAULT (date('now')),
        archived INTEGER DEFAULT 0,
        FOREIGN KEY (north_star_id) REFERENCES north_stars(id)
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS volume_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        volume_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        value REAL NOT NULL,
        notes TEXT DEFAULT '',
        created TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (volume_id) REFERENCES volumes(id)
    )""")

    # Migrations — add columns if they don't exist yet
    try:
        c.execute("ALTER TABLE volumes ADD COLUMN weekly_goal REAL DEFAULT 0")
    except:
        pass  # column already exists
    try:
        c.execute("ALTER TABLE volumes ADD COLUMN goal_increase_per_week REAL DEFAULT 0")
    except:
        pass
    try:
        c.execute("ALTER TABLE volumes ADD COLUMN goal_start_date TEXT DEFAULT ''")
    except:
        pass

    # --- Kaizen Config Tables ---
    c.execute("""CREATE TABLE IF NOT EXISTS kaizen_sections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        sort_order INTEGER DEFAULT 0,
        color TEXT DEFAULT '',
        archived INTEGER DEFAULT 0
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS kaizen_habits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        csv_key TEXT NOT NULL,
        display_name TEXT NOT NULL,
        section_key TEXT NOT NULL,
        type TEXT DEFAULT 'toggle',
        priority INTEGER DEFAULT 0,
        sort_order INTEGER DEFAULT 0,
        archived INTEGER DEFAULT 0,
        FOREIGN KEY (section_key) REFERENCES kaizen_sections(key)
    )""")

    # --- Career Tables ---
    c.execute("""CREATE TABLE IF NOT EXISTS career_interviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT NOT NULL,
        role TEXT NOT NULL,
        stage TEXT DEFAULT 'Applied',
        status TEXT DEFAULT 'active',
        next_action TEXT DEFAULT '',
        next_action_date TEXT DEFAULT '',
        notes TEXT DEFAULT '',
        created TEXT DEFAULT (date('now'))
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS career_weekly_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        week_start TEXT NOT NULL,
        applications INTEGER DEFAULT 0,
        reach_outs INTEGER DEFAULT 0,
        follow_ups_needed INTEGER DEFAULT 0,
        skills_learned TEXT DEFAULT '',
        notes TEXT DEFAULT ''
    )""")

    conn.commit()
    conn.close()


def seed_kaizen_config():
    """Seed kaizen_sections and kaizen_habits tables from hardcoded defaults (runs once when empty)."""
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) as c FROM kaizen_sections").fetchone()["c"]
    if count > 0:
        conn.close()
        return

    sections = [
        ("ratings", "Ratings", 0, "#eef4ff"),
        ("morning_routine", "Morning Routine", 1, "#eef8ee"),
        ("morning_kaizen", "Morning Kaizen", 2, "#e8f5e8"),
        ("work", "Work Block", 3, "#f5eef9"),
        ("evening_kaizen", "Evening Kaizen", 4, "#ecf8fa"),
        ("night_routine", "Night Routine", 5, "#f0f0f5"),
    ]
    for key, name, order, color in sections:
        conn.execute(
            "INSERT INTO kaizen_sections (key, display_name, sort_order, color) VALUES (?, ?, ?, ?)",
            (key, name, order, color)
        )

    habits = [
        # Ratings
        ("Energy (AM)", "Energy (AM)", "ratings", "rating", 0, 0),
        ("Mental Clarity (AM)", "Mental Clarity (AM)", "ratings", "rating", 0, 1),
        ("Pain Level (AM)", "Pain Level (AM)", "ratings", "rating", 0, 2),
        ("Energy (PM)", "Energy (PM)", "ratings", "rating", 0, 3),
        ("Mental Clarity (PM)", "Mental Clarity (PM)", "ratings", "rating", 0, 4),
        ("Pain Level (PM)", "Pain Level (PM)", "ratings", "rating", 0, 5),
        # Morning Routine
        ("Wake Up", "Wake Up", "morning_routine", "toggle", 0, 0),
        ("Morning Run", "Morning Run", "morning_routine", "toggle", 0, 1),
        ("Sauna", "Sauna", "morning_routine", "duration", 0, 2),
        ("Cold Shower", "Cold Shower", "morning_routine", "duration", 0, 3),
        ("Meditate", "Meditate", "morning_routine", "duration", 0, 4),
        ("1 Liter Water", "1 Liter Water", "morning_routine", "toggle", 0, 5),
        ("Sunlight", "Sunlight", "morning_routine", "toggle", 0, 6),
        ("Supplements + Date", "Supplements + Date", "morning_routine", "toggle", 0, 7),
        # Morning Kaizen
        ("Workout", "Workout", "morning_kaizen", "toggle", 0, 0),
        ("Core PT", "Core PT", "morning_kaizen", "toggle", 0, 1),
        ("Med Skin Teeth", "Med, Skin, Teeth (AM)", "morning_kaizen", "toggle", 0, 2),
        ("Watch Apple", "Watch, Apple (wind-down)", "morning_kaizen", "toggle", 0, 3),
        ("Bed Dishwasher", "Bed/Dishwasher (reset)", "morning_kaizen", "toggle", 0, 4),
        # Work
        ("Speaking Practice", "Speaking Practice", "work", "toggle", 1, 0),
        ("One Job App", "One Job App", "work", "toggle", 0, 1),
        ("One Learning", "One Learning", "work", "link", 0, 2),
        # Evening Kaizen
        ("Sauna (PM)", "Sauna (PM)", "evening_kaizen", "duration", 0, 0),
        ("Cold Shower (PM)", "Cold Shower (PM)", "evening_kaizen", "duration", 0, 1),
        ("Read 30 Min", "Read 30 Min", "evening_kaizen", "toggle", 0, 2),
        ("Bank Account Check", "Bank + Chase Offers", "evening_kaizen", "toggle", 0, 3),
        ("NP", "NP", "evening_kaizen", "toggle", 0, 4),
        ("1F", "1F", "evening_kaizen", "toggle", 0, 5),
        ("3 Big Meals", "3 Big Meals", "evening_kaizen", "toggle", 0, 6),
        # Night Routine
        ("Med Skin Teeth (PM)", "Med, Skin, Teeth (PM)", "night_routine", "toggle", 0, 0),
        ("Dishwasher", "Dishwasher", "night_routine", "toggle", 0, 1),
        ("Next Day Prep", "Next Day Prep", "night_routine", "toggle", 0, 2),
    ]
    for csv_key, display, section, htype, priority, order in habits:
        conn.execute(
            "INSERT INTO kaizen_habits (csv_key, display_name, section_key, type, priority, sort_order) VALUES (?, ?, ?, ?, ?, ?)",
            (csv_key, display, section, htype, priority, order)
        )

    conn.commit()
    conn.close()


def db_get_kaizen_config(include_archived=False):
    """Get sections with their habits, ordered by sort_order."""
    conn = get_db()
    if include_archived:
        sections = conn.execute(
            "SELECT * FROM kaizen_sections ORDER BY archived, sort_order"
        ).fetchall()
    else:
        sections = conn.execute(
            "SELECT * FROM kaizen_sections WHERE archived = 0 ORDER BY sort_order"
        ).fetchall()

    result = []
    for s in sections:
        sec = dict(s)
        if include_archived:
            habits = conn.execute(
                "SELECT * FROM kaizen_habits WHERE section_key = ? ORDER BY archived, sort_order",
                (s["key"],)
            ).fetchall()
        else:
            habits = conn.execute(
                "SELECT * FROM kaizen_habits WHERE section_key = ? AND archived = 0 ORDER BY sort_order",
                (s["key"],)
            ).fetchall()
        sec["habits"] = [dict(h) for h in habits]
        result.append(sec)

    # If including archived, also gather orphaned archived habits (section archived but habit not)
    if include_archived:
        archived_habits = conn.execute(
            "SELECT * FROM kaizen_habits WHERE archived = 1 ORDER BY sort_order"
        ).fetchall()
        if archived_habits:
            # Check if we already have an archive virtual section
            archive_sec = {"key": "_archive", "display_name": "Archived", "sort_order": 9999, "color": "#f0f0f0", "archived": 1, "habits": [dict(h) for h in archived_habits]}
            result.append(archive_sec)

    conn.close()
    return result


def db_get_active_habits():
    """Get all non-archived habits as a flat list, ordered by section then sort_order."""
    conn = get_db()
    rows = conn.execute("""
        SELECT h.*, s.sort_order as section_sort
        FROM kaizen_habits h
        JOIN kaizen_sections s ON h.section_key = s.key
        WHERE h.archived = 0 AND s.archived = 0
        ORDER BY s.sort_order, h.sort_order
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


# --- Daily Kaizen Tickets ---
# Virtual tasks that auto-populate in Today lane every day, removed automatically next day.

DAILY_KAIZEN_TASKS = [
    {"id": "kaizen-morning-routine", "task": "Morning Routine", "domain": "Health", "column": "todo",
     "notes": "Daily recurring — resets each day", "blocked_by": "", "completed_date": "", "order": -5, "kaizen_section": "morning_routine"},
    {"id": "kaizen-morning-kaizen", "task": "Morning Kaizen", "domain": "Health", "column": "todo",
     "notes": "Daily recurring — resets each day", "blocked_by": "", "completed_date": "", "order": -4, "kaizen_section": "morning_kaizen"},
    {"id": "kaizen-work", "task": "Work Block", "domain": "Health", "column": "todo",
     "notes": "Daily recurring — resets each day", "blocked_by": "", "completed_date": "", "order": -3, "kaizen_section": "work"},
    {"id": "kaizen-evening-kaizen", "task": "Evening Kaizen", "domain": "Health", "column": "todo",
     "notes": "Daily recurring — resets each day", "blocked_by": "", "completed_date": "", "order": -2, "kaizen_section": "evening_kaizen"},
    {"id": "kaizen-night-routine", "task": "Night Routine", "domain": "Health", "column": "todo",
     "notes": "Daily recurring — resets each day", "blocked_by": "", "completed_date": "", "order": -1, "kaizen_section": "night_routine"},
]

DAILY_KAIZEN_IDS = {t["id"] for t in DAILY_KAIZEN_TASKS}


# --- Today Tasks API ---

TODAY_TASKS_FILE = os.path.join(SKILL_DIR, "output", "daily", "today-tasks.md")


def db_get_today_tasks():
    """Get task IDs slotted for today."""
    conn = get_db()
    today = get_today_str()
    rows = conn.execute(
        "SELECT task_id FROM today_tasks WHERE date = ? ORDER BY position",
        (today,)
    ).fetchall()
    conn.close()
    return [r["task_id"] for r in rows]


def db_add_today_task(task_id):
    conn = get_db()
    today = get_today_str()
    row = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 as next_pos FROM today_tasks WHERE date = ?",
        (today,)
    ).fetchone()
    conn.execute(
        "INSERT OR IGNORE INTO today_tasks (task_id, date, position) VALUES (?, ?, ?)",
        (task_id, today, row["next_pos"])
    )
    conn.commit()
    conn.close()
    _sync_today_to_file()


def db_remove_today_task(task_id):
    conn = get_db()
    today = get_today_str()
    conn.execute("DELETE FROM today_tasks WHERE task_id = ? AND date = ?", (task_id, today))
    # Remember this dismissal so sync_today_from_deadlines() doesn't re-add it
    conn.execute("INSERT OR IGNORE INTO today_dismissed (task_id, date) VALUES (?, ?)", (task_id, today))
    conn.commit()
    conn.close()
    _sync_today_to_file()


def sync_today_from_deadlines():
    """Auto-slot tasks into TODAY lane based on deadline keywords in master-todo.md.

    Scans task notes/deadlines for:
    - 'ASAP' → today
    - 'today' (literal) → today
    - Today's date in various formats (e.g. 'Feb 18', 'Tuesday Feb 18', '2026-02-18')
    - 'Carryover' → always today (these roll forward daily until done)
    - Overdue dates (deadlines that have passed) → today

    Only adds tasks not already in the TODAY lane. Never removes.
    """
    tasks = parse_master_todo(TODO_FILE)
    today = date.today()
    today_str = get_today_str()
    existing_today = set(db_get_today_tasks())

    # Respect manual dismissals — don't re-add tasks the user removed today
    conn = get_db()
    dismissed = set(row[0] for row in conn.execute(
        "SELECT task_id FROM today_dismissed WHERE date = ?", (today_str,)
    ).fetchall())
    conn.close()

    # Build date patterns to match against
    today_patterns = [
        today.strftime("%b %d"),          # "Feb 18"
        today.strftime("%B %d"),          # "February 18"
        today.strftime("%b %-d"),         # "Feb 8" (no leading zero)
        today.strftime("%B %-d"),         # "February 8"
        today_str,                         # "2026-02-18"
    ]
    # Also match day-of-week + date like "Tuesday Feb 18"
    today_patterns.append(today.strftime("%A %b %-d"))    # "Tuesday Feb 18"
    today_patterns.append(today.strftime("%A %B %-d"))    # "Tuesday February 18"
    today_patterns_lower = [p.lower() for p in today_patterns]

    # Common month abbreviations for parsing deadline dates
    MONTHS = {
        'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
        'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12,
        'january': 1, 'february': 2, 'march': 3, 'april': 4,
        'june': 6, 'july': 7, 'august': 8, 'september': 9,
        'october': 10, 'november': 11, 'december': 12
    }

    def parse_deadline_date(text):
        """Try to extract a date from deadline text like 'Tuesday Feb 18' or 'Wed Feb 18 EOD'."""
        text_clean = re.sub(r'[^\w\s]', ' ', text.lower())
        words = text_clean.split()
        for i, word in enumerate(words):
            if word in MONTHS and i + 1 < len(words):
                try:
                    day = int(words[i + 1])
                    month = MONTHS[word]
                    # Assume current year
                    return date(today.year, month, day)
                except (ValueError, IndexError):
                    pass
        return None

    # Only auto-slot TODO and WAITING tasks (not blocked, in_progress, or done)
    eligible_columns = {"todo", "waiting"}

    added = False
    for task in tasks:
        if task["column"] not in eligible_columns or task["id"] in existing_today or task["id"] in dismissed:
            continue

        # Only check the notes/deadline field, not the task name itself
        notes = task['notes'].lower()

        should_add = False

        # Check for ASAP in deadline notes
        if re.search(r'\basap\b', notes):
            should_add = True

        # Check for literal "today" in deadline notes
        elif re.search(r'\btoday\b', notes):
            should_add = True

        # Check for today's date patterns in deadline notes
        elif any(p in notes for p in today_patterns_lower):
            should_add = True

        # Check for carryover tasks — slot to TODAY only on or after target date
        # Parse target date from task name + notes; if no date found, add immediately
        elif re.search(r'carryover', notes):
            combined_text = task['task'] + ' ' + task['notes']
            carryover_date = parse_deadline_date(combined_text)
            if carryover_date is None or carryover_date <= today:
                should_add = True

        # Check for overdue deadlines — only when notes look like actual deadlines
        # Must contain deadline-like language or start with a date/day-of-week
        elif task['notes'].strip():
            notes_raw = task['notes'].strip()
            has_deadline_signal = bool(re.search(
                r'\b(by|due|deadline|before)\b', notes_raw, re.IGNORECASE
            )) or bool(re.match(
                r'^(mon|tue|wed|thu|fri|sat|sun|january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec)\b',
                notes_raw, re.IGNORECASE
            ))
            if has_deadline_signal:
                deadline_date = parse_deadline_date(notes_raw)
                if deadline_date and deadline_date < today:
                    should_add = True

        if should_add:
            db_add_today_task(task["id"])
            added = True

    if added:
        _sync_today_to_file()


def sync_daily_kaizen():
    """Auto-add Morning/Evening Kaizen virtual tasks to today's lane.

    These populate every day and are never carried over. If dismissed,
    the today_dismissed table prevents re-adding for that day.
    """
    today_str = get_today_str()
    existing_today = set(db_get_today_tasks())

    conn = get_db()
    dismissed = set(row[0] for row in conn.execute(
        "SELECT task_id FROM today_dismissed WHERE date = ?", (today_str,)
    ).fetchall())
    conn.close()

    added = False
    for kt in DAILY_KAIZEN_TASKS:
        kid = kt["id"]
        if kid not in existing_today and kid not in dismissed:
            db_add_today_task(kid)
            added = True

    if added:
        _sync_today_to_file()


def _sync_today_to_file():
    """Write today's task selections to today-tasks.md so Claude Code can read them."""
    task_ids = db_get_today_tasks()
    tasks = parse_master_todo(TODO_FILE)
    id_to_task = {t["id"]: t for t in tasks}

    today_label = get_today_label()
    lines = [f"# Today's Focus — {today_label}", ""]

    if not task_ids:
        lines.append("No tasks slotted for today.")
    else:
        lines.append("| Task | Domain | Status |")
        lines.append("|------|--------|--------|")
        for tid in task_ids:
            t = id_to_task.get(tid)
            if t:
                col_label = t["column"].replace("_", " ").title()
                lines.append(f"| {t['task']} | {t['domain']} | {col_label} |")

    lines.append("")
    tmp = TODAY_TASKS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.replace(tmp, TODAY_TASKS_FILE)


# --- Tomorrow Tasks API ---

TOMORROW_TASKS_FILE = os.path.join(SKILL_DIR, "output", "daily", "tomorrow-tasks.md")


def db_get_tomorrow_tasks():
    """Get task IDs slotted for tomorrow."""
    conn = get_db()
    tomorrow = get_tomorrow_str()
    rows = conn.execute(
        "SELECT task_id FROM today_tasks WHERE date = ? ORDER BY position",
        (tomorrow,)
    ).fetchall()
    conn.close()
    return [r["task_id"] for r in rows]


def db_add_tomorrow_task(task_id):
    conn = get_db()
    tomorrow = get_tomorrow_str()
    row = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 as next_pos FROM today_tasks WHERE date = ?",
        (tomorrow,)
    ).fetchone()
    conn.execute(
        "INSERT OR IGNORE INTO today_tasks (task_id, date, position) VALUES (?, ?, ?)",
        (task_id, tomorrow, row["next_pos"])
    )
    conn.commit()
    conn.close()
    _sync_tomorrow_to_file()


def db_remove_tomorrow_task(task_id):
    conn = get_db()
    tomorrow = get_tomorrow_str()
    conn.execute("DELETE FROM today_tasks WHERE task_id = ? AND date = ?", (task_id, tomorrow))
    conn.commit()
    conn.close()
    _sync_tomorrow_to_file()


def _sync_tomorrow_to_file():
    """Write tomorrow's task selections to tomorrow-tasks.md so Claude Code can read them."""
    task_ids = db_get_tomorrow_tasks()
    tasks = parse_master_todo(TODO_FILE)
    id_to_task = {t["id"]: t for t in tasks}

    tomorrow_label = get_tomorrow_label()
    lines = [f"# Tomorrow's Focus — {tomorrow_label}", ""]

    if not task_ids:
        lines.append("No tasks slotted for tomorrow.")
    else:
        lines.append("| Task | Domain | Status |")
        lines.append("|------|--------|--------|")
        for tid in task_ids:
            t = id_to_task.get(tid)
            if t:
                col_label = t["column"].replace("_", " ").title()
                lines.append(f"| {t['task']} | {t['domain']} | {col_label} |")

    lines.append("")
    tmp = TOMORROW_TASKS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    os.replace(tmp, TOMORROW_TASKS_FILE)


def seed_tomorrow_from_eod():
    """On startup, if tomorrow has no tasks slotted, try to match from the EOD tomorrow's seed."""
    conn = get_db()
    tomorrow = get_tomorrow_str()
    count = conn.execute(
        "SELECT COUNT(*) as c FROM today_tasks WHERE date = ?", (tomorrow,)
    ).fetchone()["c"]
    conn.close()

    if count > 0:
        return  # Already populated

    # Try to find tomorrow's morning plan first, then fall back to today's EOD
    plan_file = os.path.join(DAILY_DIR, f"morning-plan-{tomorrow}.md")
    eod_file = os.path.join(DAILY_DIR, f"eod-{get_today_str()}.md")

    content = None
    if os.path.exists(plan_file):
        with open(plan_file, "r", encoding="utf-8") as f:
            content = f.read()
    elif os.path.exists(eod_file):
        with open(eod_file, "r", encoding="utf-8") as f:
            content = f.read()

    if not content:
        return

    # Extract search terms from the seed section
    search_terms = []
    in_seed = False
    for line in content.split("\n"):
        stripped = line.strip()
        if "TOMORROW" in stripped.upper() and "SEED" in stripped.upper():
            in_seed = True
            continue
        if "PRIMARY LEVERAGE OUTCOME" in stripped or "PRIMARY" in stripped.upper():
            in_seed = True
            continue
        if in_seed and stripped and not stripped.startswith("#") and not stripped.startswith("━"):
            if stripped.startswith("Definition of Done"):
                continue
            if "SECONDARY" in stripped.upper():
                continue
            if "TIME ALLOCATION" in stripped.upper() or "SCHEDULE" in stripped.upper():
                break
            search_terms.append(stripped.lower())
            if len(search_terms) >= 6:
                break

    if not search_terms:
        return

    tasks = parse_master_todo(TODO_FILE)

    STOP_WORDS = {"the", "and", "for", "with", "from", "that", "this", "into", "also",
                  "about", "before", "after", "should", "would", "could", "will",
                  "been", "have", "your", "make", "like", "just", "what", "when",
                  "start", "daily", "one", "min", "check", "get", "day", "not",
                  "goal", "focused", "run", "any", "new"}
    matched_ids = []
    for task in tasks:
        if task["column"] == "done":
            continue
        task_clean = re.sub(r'[^\w\s]', '', task["task"].lower()).strip()
        sig_task = {w for w in task_clean.split() if len(w) > 2} - STOP_WORDS
        if len(sig_task) < 1:
            continue
        for term in search_terms:
            term_clean = re.sub(r'[^\w\s]', '', term).strip()
            sig_term = {w for w in term_clean.split() if len(w) > 2} - STOP_WORDS
            if len(sig_term) < 1:
                continue
            overlap = sig_task & sig_term
            if len(overlap) < 2:
                continue
            task_ratio = len(overlap) / len(sig_task)
            term_ratio = len(overlap) / len(sig_term)
            if task_ratio >= 0.5 or term_ratio >= 0.5:
                if task["id"] not in matched_ids:
                    matched_ids.append(task["id"])
                break

    for tid in matched_ids:
        db_add_tomorrow_task(tid)


def seed_today_from_morning_plan():
    """On startup, if today has no tasks slotted, try to match tasks from the morning plan."""
    conn = get_db()
    today = get_today_str()
    count = conn.execute(
        "SELECT COUNT(*) as c FROM today_tasks WHERE date = ?", (today,)
    ).fetchone()["c"]
    conn.close()

    if count > 0:
        return  # Already populated

    plan = get_todays_plan()
    if not plan:
        return

    tasks = parse_master_todo(TODO_FILE)

    # Build search terms from plan
    search_terms = []
    if plan.get("primary"):
        search_terms.append(plan["primary"].lower())
    for s in plan.get("secondaries", []):
        search_terms.append(s.lower())

    # Match tasks by keyword overlap (bidirectional)
    # A match occurs when either:
    #   - 50%+ of the task's key words appear in the plan term, OR
    #   - 50%+ of the plan term's key words appear in the task
    # Both require at least 2 overlapping words to prevent false positives
    STOP_WORDS = {"the", "and", "for", "with", "from", "that", "this", "into", "also",
                  "about", "before", "after", "should", "would", "could", "will",
                  "been", "have", "your", "make", "like", "just", "what", "when",
                  "start", "daily", "one", "min", "check", "get", "day", "not",
                  "goal", "focused", "run", "any", "new"}
    matched_ids = []
    for task in tasks:
        if task["column"] == "done":
            continue
        task_text = task["task"].lower()
        task_clean = re.sub(r'[^\w\s]', '', task_text).strip()
        sig_task = {w for w in task_clean.split() if len(w) > 2} - STOP_WORDS
        if len(sig_task) < 1:
            continue
        for term in search_terms:
            term_clean = re.sub(r'[^\w\s]', '', term.lower()).strip()
            sig_term = {w for w in term_clean.split() if len(w) > 2} - STOP_WORDS
            if len(sig_term) < 1:
                continue
            overlap = sig_task & sig_term
            if len(overlap) < 2:
                continue
            # Bidirectional: match if either side has 50%+ overlap
            task_ratio = len(overlap) / len(sig_task)
            term_ratio = len(overlap) / len(sig_term)
            if task_ratio >= 0.5 or term_ratio >= 0.5:
                if task["id"] not in matched_ids:
                    matched_ids.append(task["id"])
                    break

    for tid in matched_ids:
        db_add_today_task(tid)


# --- North Stars API ---

def db_get_north_stars():
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM north_stars WHERE archived = 0 ORDER BY id"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def db_create_north_star(data):
    conn = get_db()
    c = conn.execute(
        "INSERT INTO north_stars (title, domain, principle) VALUES (?, ?, ?)",
        (data.get("title", ""), data.get("domain", "Personal"), data.get("principle", ""))
    )
    ns_id = c.lastrowid
    conn.commit()
    row = conn.execute("SELECT * FROM north_stars WHERE id = ?", (ns_id,)).fetchone()
    conn.close()
    return dict(row)


def db_update_north_star(ns_id, data):
    conn = get_db()
    fields = []
    values = []
    for key in ["title", "domain", "principle", "archived"]:
        if key in data:
            fields.append(f"{key} = ?")
            values.append(data[key])
    if fields:
        values.append(ns_id)
        conn.execute(f"UPDATE north_stars SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
    row = conn.execute("SELECT * FROM north_stars WHERE id = ?", (ns_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def db_delete_north_star(ns_id):
    conn = get_db()
    conn.execute("UPDATE north_stars SET archived = 1 WHERE id = ?", (ns_id,))
    conn.commit()
    conn.close()


# --- Volumes API ---

def db_get_volumes():
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM volumes WHERE archived = 0 ORDER BY domain, name"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def db_create_volume(data):
    conn = get_db()
    c = conn.execute(
        "INSERT INTO volumes (name, unit, track_type, domain, north_star_id) VALUES (?, ?, ?, ?, ?)",
        (data.get("name", ""), data.get("unit", "count"), data.get("track_type", "count"),
         data.get("domain", "Personal"), data.get("north_star_id"))
    )
    vol_id = c.lastrowid
    conn.commit()
    row = conn.execute("SELECT * FROM volumes WHERE id = ?", (vol_id,)).fetchone()
    conn.close()
    return dict(row)


def db_update_volume(vol_id, data):
    conn = get_db()
    fields = []
    values = []
    for key in ["name", "unit", "track_type", "domain", "north_star_id", "archived", "weekly_goal", "goal_increase_per_week", "goal_start_date"]:
        if key in data:
            fields.append(f"{key} = ?")
            values.append(data[key])
    if fields:
        values.append(vol_id)
        conn.execute(f"UPDATE volumes SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
    row = conn.execute("SELECT * FROM volumes WHERE id = ?", (vol_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def db_delete_volume(vol_id):
    conn = get_db()
    conn.execute("UPDATE volumes SET archived = 1 WHERE id = ?", (vol_id,))
    conn.commit()
    conn.close()


# --- Volume Logs API ---

def db_log_volume(data):
    conn = get_db()
    c = conn.execute(
        "INSERT INTO volume_logs (volume_id, date, value, notes) VALUES (?, ?, ?, ?)",
        (data["volume_id"], data.get("date", date.today().isoformat()),
         data["value"], data.get("notes", ""))
    )
    log_id = c.lastrowid
    conn.commit()
    row = conn.execute("SELECT * FROM volume_logs WHERE id = ?", (log_id,)).fetchone()
    conn.close()
    return dict(row)


def db_get_volume_logs(volume_id, period="all"):
    """Get logs for a volume, optionally filtered by period."""
    conn = get_db()
    today = date.today()
    if period == "week":
        start = (today - timedelta(days=7)).isoformat()
    elif period == "month":
        start = (today - timedelta(days=30)).isoformat()
    elif period == "quarter":
        start = (today - timedelta(days=90)).isoformat()
    elif period == "year":
        start = (today - timedelta(days=365)).isoformat()
    else:
        start = "2000-01-01"

    rows = conn.execute(
        "SELECT * FROM volume_logs WHERE volume_id = ? AND date >= ? ORDER BY date",
        (volume_id, start)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def db_update_volume_log(log_id, data):
    conn = get_db()
    fields = []
    values = []
    for key in ["value", "notes", "date"]:
        if key in data:
            fields.append(f"{key} = ?")
            values.append(data[key])
    if fields:
        values.append(log_id)
        conn.execute(f"UPDATE volume_logs SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
    row = conn.execute("SELECT * FROM volume_logs WHERE id = ?", (log_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def db_delete_volume_log(log_id):
    conn = get_db()
    conn.execute("DELETE FROM volume_logs WHERE id = ?", (log_id,))
    conn.commit()
    conn.close()


def db_get_volume_summary(period="all"):
    """Get summary stats for all volumes: totals, weekly rate, sparkline data."""
    conn = get_db()
    volumes = conn.execute(
        "SELECT * FROM volumes WHERE archived = 0 ORDER BY domain, name"
    ).fetchall()

    today = date.today()
    if period == "week":
        start = (today - timedelta(days=7)).isoformat()
    elif period == "month":
        start = (today - timedelta(days=30)).isoformat()
    elif period == "quarter":
        start = (today - timedelta(days=90)).isoformat()
    elif period == "year":
        start = (today - timedelta(days=365)).isoformat()
    else:
        start = "2000-01-01"

    result = []
    for vol in volumes:
        vol_dict = dict(vol)
        is_pr = vol["track_type"] == "pr"

        if is_pr:
            # PR volumes: show the max value ever logged
            row = conn.execute(
                "SELECT COALESCE(MAX(value), 0) as total, COUNT(*) as entries FROM volume_logs WHERE volume_id = ? AND date >= ?",
                (vol["id"], start)
            ).fetchone()
            vol_dict["total"] = row["total"]
            vol_dict["entries"] = row["entries"]
            row_all = conn.execute(
                "SELECT COALESCE(MAX(value), 0) as total FROM volume_logs WHERE volume_id = ?",
                (vol["id"],)
            ).fetchone()
            vol_dict["total_all_time"] = row_all["total"]
            # Get the note from the best PR log (for weight context)
            pr_row = conn.execute(
                "SELECT notes FROM volume_logs WHERE volume_id = ? ORDER BY value DESC, date DESC LIMIT 1",
                (vol["id"],)
            ).fetchone()
            vol_dict["pr_note"] = pr_row["notes"] if pr_row and pr_row["notes"] else ""
        else:
            # Cumulative volumes: show sum
            row = conn.execute(
                "SELECT COALESCE(SUM(value), 0) as total, COUNT(*) as entries FROM volume_logs WHERE volume_id = ? AND date >= ?",
                (vol["id"], start)
            ).fetchone()
            vol_dict["total"] = row["total"]
            vol_dict["entries"] = row["entries"]
            row_all = conn.execute(
                "SELECT COALESCE(SUM(value), 0) as total FROM volume_logs WHERE volume_id = ?",
                (vol["id"],)
            ).fetchone()
            vol_dict["total_all_time"] = row_all["total"]

        # Weekly rate (last 4 weeks)
        four_weeks_ago = (today - timedelta(days=28)).isoformat()
        row_4w = conn.execute(
            "SELECT COALESCE(SUM(value), 0) as total FROM volume_logs WHERE volume_id = ? AND date >= ?",
            (vol["id"], four_weeks_ago)
        ).fetchone()
        vol_dict["weekly_rate"] = round(row_4w["total"] / 4, 1)

        # Sparkline data: daily totals for last 14 days
        sparkline_start = (today - timedelta(days=13)).isoformat()
        spark_rows = conn.execute(
            "SELECT date, SUM(value) as daily_total FROM volume_logs WHERE volume_id = ? AND date >= ? GROUP BY date ORDER BY date",
            (vol["id"], sparkline_start)
        ).fetchall()
        # Fill in missing days with 0
        spark_data = []
        for i in range(14):
            d = (today - timedelta(days=13 - i)).isoformat()
            val = 0
            for sr in spark_rows:
                if sr["date"] == d:
                    val = sr["daily_total"]
                    break
            spark_data.append(val)
        vol_dict["sparkline"] = spark_data

        # This week total (Mon-Sun)
        days_since_monday = today.weekday()  # 0=Mon
        this_monday = (today - timedelta(days=days_since_monday)).isoformat()
        this_sunday = (today - timedelta(days=days_since_monday) + timedelta(days=6)).isoformat()
        agg = "MAX" if is_pr else "SUM"
        row_week = conn.execute(
            f"SELECT COALESCE({agg}(value), 0) as total FROM volume_logs WHERE volume_id = ? AND date >= ? AND date <= ?",
            (vol["id"], this_monday, this_sunday)
        ).fetchone()
        vol_dict["this_week_total"] = row_week["total"]

        # Calculate current weekly goal (with progressive increase)
        base_goal = vol_dict.get("weekly_goal") or 0
        increase = vol_dict.get("goal_increase_per_week") or 0
        goal_start = vol_dict.get("goal_start_date") or ""
        if base_goal > 0 and increase > 0 and goal_start:
            try:
                start_dt = datetime.strptime(goal_start, "%Y-%m-%d").date()
                weeks_elapsed = max(0, (today - start_dt).days // 7)
                vol_dict["current_weekly_goal"] = round(base_goal + (increase * weeks_elapsed), 1)
            except:
                vol_dict["current_weekly_goal"] = base_goal
        else:
            vol_dict["current_weekly_goal"] = base_goal

        result.append(vol_dict)

    conn.close()
    return result


def db_get_dashboard_summary():
    """Get dashboard data: north stars with volume progress, today's kaizen, momentum."""
    north_stars = db_get_north_stars()
    volumes = db_get_volume_summary("all")

    # Link volumes to north stars
    for ns in north_stars:
        ns["volumes"] = [v for v in volumes if v.get("north_star_id") == ns["id"]]

    # Today's kaizen completion — use DB habits for counting
    kaizen_today = get_kaizen_today()
    habits = db_get_active_habits()
    rating_keys = {h["csv_key"] for h in habits if h["type"] == "rating"} if habits else {
        "Energy (AM)", "Mental Clarity (AM)", "Pain Level (AM)",
        "Energy (PM)", "Mental Clarity (PM)", "Pain Level (PM)"
    }
    kaizen_done = 0
    kaizen_total = 0
    for key, val in kaizen_today.items():
        if key in rating_keys:
            continue
        kaizen_total += 1
        if val and val.upper() not in ("", "NO"):
            kaizen_done += 1

    # Parse momentum log for recent scores
    momentum_recent = []
    if os.path.exists(MOMENTUM_LOG):
        with open(MOMENTUM_LOG, "r") as f:
            lines = f.readlines()
        if len(lines) > 1:
            headers = lines[0].strip().split(",")
            for line in lines[1:]:
                parts = line.strip().split(",")
                if len(parts) >= len(headers):
                    row = dict(zip(headers, parts))
                    momentum_recent.append(row)

    # Task counts
    tasks = parse_master_todo(TODO_FILE)
    task_counts = {}
    for t in tasks:
        task_counts[t["column"]] = task_counts.get(t["column"], 0) + 1

    return {
        "north_stars": north_stars,
        "volumes_by_domain": _group_volumes_by_domain(volumes),
        "kaizen_today": {"done": kaizen_done, "total": kaizen_total},
        "momentum_recent": momentum_recent[-7:],
        "task_counts": task_counts,
        "today": get_today_str(),
        "today_label": get_today_label(),
    }


def _group_volumes_by_domain(volumes):
    grouped = {}
    for v in volumes:
        d = v.get("domain", "Personal")
        if d not in grouped:
            grouped[d] = []
        grouped[d].append(v)
    return grouped


# --- Today's Plan Parser ---

DAILY_DIR = os.path.join(SKILL_DIR, "output", "daily")


def get_todays_plan():
    """Parse today's morning plan file for the docket summary."""
    today_str = get_today_str()
    plan_file = os.path.join(DAILY_DIR, f"morning-plan-{today_str}.md")

    if not os.path.exists(plan_file):
        return None

    with open(plan_file, "r", encoding="utf-8") as f:
        content = f.read()

    result = {
        "date": today_str,
        "primary": "",
        "secondaries": [],
        "time_blocks": [],
        "risk_flags": [],
    }

    lines = content.split("\n")
    section = None

    for line in lines:
        stripped = line.strip()

        # Detect sections
        if "PRIMARY LEVERAGE OUTCOME" in stripped:
            section = "primary"
            continue
        elif "SECONDARY TARGETS" in stripped:
            section = "secondaries"
            continue
        elif "TIME ALLOCATION" in stripped:
            section = "time"
            continue
        elif "RISK FLAGS" in stripped:
            section = "risks"
            continue
        elif "DOMAIN BALANCE" in stripped or "AT A GLANCE" in stripped:
            section = None
            continue

        if not stripped or stripped.startswith("━"):
            continue

        if section == "primary":
            if stripped.startswith("Definition of Done"):
                result["definition_of_done"] = stripped.replace("Definition of Done:", "").strip()
                section = None
            elif not result["primary"] and not stripped.startswith("#"):
                result["primary"] = stripped
        elif section == "secondaries":
            if re.match(r"^\d+\.", stripped):
                result["secondaries"].append(re.sub(r"^\d+\.\s*", "", stripped))
        elif section == "time":
            # Match time blocks like "9:20–9:45 AM | STABILIZE"
            m = re.match(r"^(\d+[:\d]*\s*[AP]?M?\s*[–-]\s*\d+[:\d]*\s*[AP]?M?)\s*\|\s*(.+)", stripped)
            if m:
                result["time_blocks"].append({"time": m.group(1).strip(), "label": m.group(2).strip()})
        elif section == "risks":
            if stripped.startswith("- "):
                # Extract just the key (e.g. "CIGARETTES: Don't buy them..." -> "CIGARETTES")
                text = stripped.lstrip("- ")
                result["risk_flags"].append(text)

    return result


def get_tomorrows_plan():
    """Parse tomorrow's morning plan file (if it exists) or today's EOD seed for schedule."""
    tomorrow_str = get_tomorrow_str()
    today_str = get_today_str()

    # First try tomorrow's morning plan
    plan_file = os.path.join(DAILY_DIR, f"morning-plan-{tomorrow_str}.md")
    if not os.path.exists(plan_file):
        # Fall back to today's EOD (which contains tomorrow's seed)
        plan_file = os.path.join(DAILY_DIR, f"eod-{today_str}.md")
        if not os.path.exists(plan_file):
            return None

    with open(plan_file, "r", encoding="utf-8") as f:
        content = f.read()

    result = {
        "date": tomorrow_str,
        "label": get_tomorrow_label(),
        "primary": "",
        "secondaries": [],
        "time_blocks": [],
        "source": "morning-plan" if f"morning-plan-{tomorrow_str}" in plan_file else "eod-seed",
    }

    lines = content.split("\n")
    section = None
    in_seed = False

    # If this is an EOD file, only parse the TOMORROW'S SEED section
    is_eod = "eod-" in plan_file
    if is_eod:
        for i, line in enumerate(lines):
            if "TOMORROW" in line.upper() and "SEED" in line.upper():
                in_seed = True
                lines = lines[i:]
                break
        if not in_seed:
            return None

    for line in lines:
        stripped = line.strip()

        if "PRIMARY LEVERAGE OUTCOME" in stripped or "PRIMARY" in stripped.upper() and "OUTCOME" in stripped.upper():
            section = "primary"
            continue
        elif "SECONDARY" in stripped.upper() and "TARGET" in stripped.upper():
            section = "secondaries"
            continue
        elif "TIME ALLOCATION" in stripped.upper() or "TIME BLOCK" in stripped.upper() or "SCHEDULE" in stripped.upper():
            section = "time"
            continue
        elif "RISK" in stripped.upper() and "FLAG" in stripped.upper():
            section = "risks"
            continue
        elif "DOMAIN BALANCE" in stripped.upper() or "WEEK AHEAD" in stripped.upper():
            section = None
            continue

        if not stripped or stripped.startswith("━"):
            continue

        if section == "primary":
            if stripped.startswith("Definition of Done"):
                section = None
            elif not result["primary"] and not stripped.startswith("#") and not stripped.startswith("---"):
                result["primary"] = stripped
        elif section == "secondaries":
            if re.match(r"^\d+\.", stripped):
                result["secondaries"].append(re.sub(r"^\d+\.\s*", "", stripped))
        elif section == "time":
            m = re.match(r"^(\d+[:\d]*\s*[AP]?M?\s*[–-]\s*\d+[:\d]*\s*[AP]?M?)\s*\|\s*(.+)", stripped)
            if m:
                result["time_blocks"].append({"time": m.group(1).strip(), "label": m.group(2).strip()})

    return result


def get_schedule():
    """Get schedule data for both today and tomorrow."""
    today_plan = get_todays_plan()
    tomorrow_plan = get_tomorrows_plan()

    return {
        "today": {
            "date": get_today_str(),
            "label": get_today_label(),
            "plan": today_plan,
        },
        "tomorrow": {
            "date": get_tomorrow_str(),
            "label": get_tomorrow_label(),
            "plan": tomorrow_plan,
        },
    }


def get_fitness_data():
    """Get fitness data: workout plan, current PRs, and recent workout logs."""
    conn = get_db()

    # Get all PR-type volumes (exercise PRs)
    pr_volumes = db_get_volume_summary("all")
    prs = [v for v in pr_volumes if v.get("track_type") == "pr"]

    # Get all health-domain volumes for activity tracking
    health_vols = [v for v in pr_volumes if v.get("domain") == "Health"]

    # Workout plan — load from DB settings, fall back to defaults
    import json as _json
    _defaults = {
        "day_a": ["Kneeling Shoulder Press", "Lat Pull (pulley machine)", "Lunges", "Hyper Extensions"],
        "day_b": ["Push Ups", "Rows", "RDLs", "Face Pulls"],
        "other_days": "Running, ski prep, tennis prep, basketball / basketball prep",
    }
    _settings = db_get_settings()
    try:
        workout_plan = _json.loads(_settings.get("workout_plan", "{}")) or _defaults
    except Exception:
        workout_plan = _defaults

    # Recent workout entries from kaizen CSV (last 14 days)
    today = date.today()
    two_weeks_ago = (today - timedelta(days=14)).isoformat()
    kaizen_data, _ = parse_kaizen_csv(KAIZEN_FILE)
    workout_data = kaizen_data.get("Workout", {})
    recent_workouts = []
    for d_str, val in workout_data.items():
        if d_str >= two_weeks_ago:
            recent_workouts.append({"date": d_str, "done": val == "YES"})
    recent_workouts.sort(key=lambda x: x["date"], reverse=True)

    # Sync kaizen duration entries → volume_logs (Meditation, Sauna, Cold Shower)
    kaizen_to_volume = {
        "Meditate": 6,      # volume_id for Meditation
        "Sauna": 15,        # volume_id for Sauna
        "Cold Shower": 16,  # volume_id for Cold Shower
    }
    conn = get_db()
    for kaizen_name, vol_id in kaizen_to_volume.items():
        kaizen_row = kaizen_data.get(kaizen_name, {})
        for d_str, val in kaizen_row.items():
            if not val or val in ("NO", "N/A", "---", ""):
                continue
            # Parse minutes from values like "10 min", "20", "50 min"
            import re as _re
            match = _re.search(r"(\d+)", str(val))
            if match:
                minutes = float(match.group(1))
                # Check if already logged for this date+volume
                existing = conn.execute(
                    "SELECT id FROM volume_logs WHERE volume_id = ? AND date = ?",
                    (vol_id, d_str)
                ).fetchone()
                if not existing:
                    conn.execute(
                        "INSERT INTO volume_logs (volume_id, date, value, notes) VALUES (?, ?, ?, ?)",
                        (vol_id, d_str, minutes, f"from kaizen: {val}")
                    )
    conn.commit()
    conn.close()

    # Re-fetch volumes after sync so totals are current
    pr_volumes = db_get_volume_summary("all")
    prs = [v for v in pr_volumes if v.get("track_type") == "pr"]
    health_vols = [v for v in pr_volumes if v.get("domain") == "Health"]

    # NP and 1F consecutive streaks (from kaizen CSV, counting backward from today)
    def calc_streak(kaizen_data, row_name):
        row = kaizen_data.get(row_name, {})
        dates_sorted = sorted(row.keys(), reverse=True)
        streak = 0
        started = False
        for d_str in dates_sorted:
            val = row.get(d_str, "").strip()
            if not val or val in ("", "---"):
                # Skip unfilled days (e.g. today not yet logged)
                if not started:
                    continue
                else:
                    break  # gap after streak started = end
            if val == "YES":
                started = True
                streak += 1
            else:
                break
        return streak

    np_streak = calc_streak(kaizen_data, "NP")
    ef_streak = calc_streak(kaizen_data, "1F")

    # Total activity stats
    ski_vol = next((v for v in health_vols if v.get("name") == "Ski Days"), None)
    stair_vol = next((v for v in health_vols if v.get("name") == "Stair Flights"), None)

    total_activity = {
        "ski_days_total": ski_vol["total_all_time"] if ski_vol else 0,
        "ski_days_this_week": ski_vol["this_week_total"] if ski_vol else 0,
        "stair_flights_total": stair_vol["total_all_time"] if stair_vol else 0,
        "stair_flights_this_week": stair_vol["this_week_total"] if stair_vol else 0,
        "np_streak": np_streak,
        "ef_streak": ef_streak,
    }

    # Oura Ring data
    oura = fetch_oura_data()

    return {
        "prs": prs,
        "health_volumes": health_vols,
        "workout_plan": workout_plan,
        "recent_workouts": recent_workouts,
        "total_activity": total_activity,
        "oura": oura,
    }


# --- Career DB Functions ---

def db_get_career_interviews():
    conn = get_db()
    rows = conn.execute("SELECT * FROM career_interviews ORDER BY created DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]

def db_create_career_interview(data):
    conn = get_db()
    c = conn.cursor()
    c.execute("""INSERT INTO career_interviews (company, role, stage, status, next_action, next_action_date, notes)
                 VALUES (?,?,?,?,?,?,?)""",
              (data.get("company",""), data.get("role",""), data.get("stage","Applied"),
               data.get("status","active"), data.get("next_action",""),
               data.get("next_action_date",""), data.get("notes","")))
    conn.commit()
    row = conn.execute("SELECT * FROM career_interviews WHERE id=?", (c.lastrowid,)).fetchone()
    conn.close()
    return dict(row)

def db_update_career_interview(id_, data):
    conn = get_db()
    fields = ["company","role","stage","status","next_action","next_action_date","notes"]
    updates = {k: data[k] for k in fields if k in data}
    if not updates:
        conn.close()
        return None
    set_clause = ", ".join(f"{k}=?" for k in updates)
    conn.execute(f"UPDATE career_interviews SET {set_clause} WHERE id=?",
                 list(updates.values()) + [id_])
    conn.commit()
    row = conn.execute("SELECT * FROM career_interviews WHERE id=?", (id_,)).fetchone()
    conn.close()
    return dict(row) if row else None

def db_delete_career_interview(id_):
    conn = get_db()
    conn.execute("DELETE FROM career_interviews WHERE id=?", (id_,))
    conn.commit()
    conn.close()

def db_get_career_week(week_start):
    conn = get_db()
    row = conn.execute("SELECT * FROM career_weekly_metrics WHERE week_start=?", (week_start,)).fetchone()
    conn.close()
    return dict(row) if row else None

def db_upsert_career_week(data):
    week_start = data.get("week_start", "")
    conn = get_db()
    existing = conn.execute("SELECT id FROM career_weekly_metrics WHERE week_start=?", (week_start,)).fetchone()
    if existing:
        conn.execute("""UPDATE career_weekly_metrics
                        SET applications=?, reach_outs=?, follow_ups_needed=?, skills_learned=?, notes=?
                        WHERE week_start=?""",
                     (data.get("applications",0), data.get("reach_outs",0),
                      data.get("follow_ups_needed",0), data.get("skills_learned",""),
                      data.get("notes",""), week_start))
    else:
        conn.execute("""INSERT INTO career_weekly_metrics (week_start, applications, reach_outs, follow_ups_needed, skills_learned, notes)
                        VALUES (?,?,?,?,?,?)""",
                     (week_start, data.get("applications",0), data.get("reach_outs",0),
                      data.get("follow_ups_needed",0), data.get("skills_learned",""),
                      data.get("notes","")))
    conn.commit()
    row = conn.execute("SELECT * FROM career_weekly_metrics WHERE week_start=?", (week_start,)).fetchone()
    conn.close()
    return dict(row)


# --- HTTP Server ---

class KanbanHandler(http.server.BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        # Suppress default request logging for cleaner output
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self.serve_html()
        elif path == "/api/tasks":
            self.get_tasks()
        elif path == "/api/kaizen":
            self.get_kaizen()
        elif path == "/api/dashboard":
            self.send_json(db_get_dashboard_summary())
        elif path == "/api/today_plan":
            plan = get_todays_plan()
            self.send_json({"plan": plan})
        elif path == "/api/schedule":
            self.send_json(get_schedule())
        elif path == "/api/today_tasks":
            self.send_json({"task_ids": db_get_today_tasks()})
        elif path == "/api/tomorrow_tasks":
            self.send_json({"task_ids": db_get_tomorrow_tasks()})
        elif path == "/api/north_stars":
            self.send_json({"north_stars": db_get_north_stars()})
        elif path == "/api/fitness":
            self.send_json(get_fitness_data())
        elif path == "/api/kaizen/config":
            self.send_json({"sections": db_get_kaizen_config(include_archived=True)})
        elif path == "/api/kaizen_row_tasks":
            self.get_kaizen_row_tasks()
        elif path == "/api/volumes":
            period = urlparse(self.path).query.replace("period=", "") or "all"
            self.send_json({"volumes": db_get_volume_summary(period)})
        elif re.match(r"/api/volumes/(\d+)/logs", path):
            vol_id = int(re.match(r"/api/volumes/(\d+)/logs", path).group(1))
            period = urlparse(self.path).query.replace("period=", "") or "all"
            self.send_json({"logs": db_get_volume_logs(vol_id, period)})
        elif path == "/api/hero-images":
            self.send_json(get_hero_images())
        elif path == "/api/career/interviews":
            self.send_json({"interviews": db_get_career_interviews()})
        elif path == "/api/career/week":
            qs = urlparse(self.path).query
            params = dict(p.split("=") for p in qs.split("&") if "=" in p)
            week_start = params.get("week_start", "")
            self.send_json(db_get_career_week(week_start) or {})
        elif path == "/api/settings":
            self.send_json(db_get_settings())
        elif path.startswith("/assets/"):
            self.serve_static(path)
        else:
            self.send_error(404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/undo":
            self.undo_action()
            return
        body = self.read_body()
        if path == "/api/tasks":
            self.create_task(body)
        elif path == "/api/tasks/reorder":
            self.reorder_tasks(body)
        elif path == "/api/north_stars":
            self.send_json(db_create_north_star(body), 201)
        elif path == "/api/volumes":
            self.send_json(db_create_volume(body), 201)
        elif path == "/api/volume_logs":
            self.send_json(db_log_volume(body), 201)
        elif path == "/api/kaizen/sections":
            self.create_kaizen_section(body)
        elif path == "/api/kaizen/habits":
            self.create_kaizen_habit(body)
        elif path == "/api/kaizen/sections/reorder":
            self.reorder_kaizen_sections(body)
        elif path == "/api/kaizen/habits/reorder":
            self.reorder_kaizen_habits(body)
        elif path == "/api/today_tasks":
            task_id = body.get("task_id", "")
            if task_id:
                # Clear any dismissal so auto-sync doesn't fight the manual add
                conn = get_db()
                conn.execute("DELETE FROM today_dismissed WHERE task_id = ? AND date = ?",
                             (task_id, get_today_str()))
                conn.commit()
                conn.close()
                db_add_today_task(task_id)
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "task_id required"}, 400)
        elif path == "/api/tomorrow_tasks":
            task_id = body.get("task_id", "")
            if task_id:
                db_add_tomorrow_task(task_id)
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "task_id required"}, 400)
        elif path == "/api/career/interviews":
            self.send_json(db_create_career_interview(body), 201)
        elif path == "/api/career/week":
            self.send_json(db_upsert_career_week(body))
        else:
            self.send_error(404)

    def do_PUT(self):
        path = urlparse(self.path).path
        if path == "/api/settings":
            body = self.read_body()
            for key, value in body.items():
                db_set_setting(key, value)
            self.send_json({"ok": True})
            return
        if path == "/api/kaizen":
            body = self.read_body()
            self.update_kaizen(body)
            return
        match = re.match(r"/api/kaizen/sections/([^/]+)$", path)
        if match:
            body = self.read_body()
            self.update_kaizen_section(match.group(1), body)
            return
        match = re.match(r"/api/kaizen/habits/(\d+)$", path)
        if match:
            body = self.read_body()
            self.update_kaizen_habit(int(match.group(1)), body)
            return
        match = re.match(r"/api/north_stars/(\d+)", path)
        if match:
            body = self.read_body()
            result = db_update_north_star(int(match.group(1)), body)
            self.send_json(result if result else {"error": "Not found"}, 200 if result else 404)
            return
        match = re.match(r"/api/volumes/(\d+)", path)
        if match:
            body = self.read_body()
            result = db_update_volume(int(match.group(1)), body)
            self.send_json(result if result else {"error": "Not found"}, 200 if result else 404)
            return
        match = re.match(r"/api/volume_logs/(\d+)", path)
        if match:
            body = self.read_body()
            result = db_update_volume_log(int(match.group(1)), body)
            self.send_json(result if result else {"error": "Not found"}, 200 if result else 404)
            return
        match = re.match(r"/api/career/interviews/(\d+)$", path)
        if match:
            body = self.read_body()
            result = db_update_career_interview(int(match.group(1)), body)
            self.send_json(result if result else {"error": "Not found"}, 200 if result else 404)
            return
        match = re.match(r"/api/tasks/(\w+)", path)
        if match:
            task_id = match.group(1)
            body = self.read_body()
            self.update_task(task_id, body)
        else:
            self.send_error(404)

    def do_DELETE(self):
        path = urlparse(self.path).path
        match = re.match(r"/api/kaizen_row_tasks/([\w-]+)", path)
        if match:
            self.dismiss_kaizen_row_task(match.group(1))
            return
        match = re.match(r"/api/today_tasks/(\w+)", path)
        if match:
            db_remove_today_task(match.group(1))
            self.send_json({"ok": True})
            return
        match = re.match(r"/api/tomorrow_tasks/(\w+)", path)
        if match:
            db_remove_tomorrow_task(match.group(1))
            self.send_json({"ok": True})
            return
        match = re.match(r"/api/volume_logs/(\d+)", path)
        if match:
            db_delete_volume_log(int(match.group(1)))
            self.send_json({"ok": True})
            return
        match = re.match(r"/api/north_stars/(\d+)", path)
        if match:
            db_delete_north_star(int(match.group(1)))
            self.send_json({"ok": True})
            return
        match = re.match(r"/api/volumes/(\d+)", path)
        if match:
            db_delete_volume(int(match.group(1)))
            self.send_json({"ok": True})
            return
        match = re.match(r"/api/career/interviews/(\d+)$", path)
        if match:
            db_delete_career_interview(int(match.group(1)))
            self.send_json({"ok": True})
            return
        match = re.match(r"/api/tasks/(\w+)", path)
        if match:
            task_id = match.group(1)
            self.delete_task(task_id)
        else:
            self.send_error(404)

    # --- Helpers ---

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        return json.loads(raw) if raw else {}

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def serve_html(self):
        with open(HTML_FILE, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def serve_static(self, path):
        """Serve static files from the assets directory."""
        clean_path = os.path.normpath(path.lstrip("/"))
        file_path = os.path.join(SKILL_DIR, clean_path)
        if not os.path.isfile(file_path) or ".." in clean_path:
            self.send_error(404)
            return
        ext = os.path.splitext(file_path)[1].lower()
        mime_types = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".png": "image/png", ".webp": "image/webp",
            ".gif": "image/gif", ".svg": "image/svg+xml",
            ".css": "text/css", ".js": "application/javascript",
        }
        content_type = mime_types.get(ext, "application/octet-stream")
        with open(file_path, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self.end_headers()
        self.wfile.write(content)

    # --- API Handlers ---

    def get_tasks(self):
        sync_today_from_deadlines()  # Auto-slot tasks based on deadline keywords
        tasks = parse_master_todo(TODO_FILE)
        # Kaizen tasks are now rendered in their own row via /api/kaizen_row_tasks
        self.send_json({"tasks": tasks})

    def create_task(self, body):
        tasks = parse_master_todo(TODO_FILE)

        # Determine order: append to end of column/domain group
        column = body.get("column", "todo")
        domain = body.get("domain", "Personal")
        existing = [t for t in tasks if t["column"] == column and t["domain"] == domain]
        max_order = max((t["order"] for t in existing), default=-1)

        new_task = make_task(
            task=body.get("task", "New task"),
            domain=domain,
            column=column,
            notes=body.get("notes", ""),
            blocked_by=body.get("blocked_by", ""),
            completed_date=body.get("completed_date", ""),
            order=max_order + 1,
        )

        if column == "done" and not new_task["completed_date"]:
            new_task["completed_date"] = str(date.today().strftime("%b %d"))

        tasks.append(new_task)
        save_tasks(tasks)
        self.send_json(new_task, 201)

    def update_task(self, task_id, body):
        tasks = parse_master_todo(TODO_FILE)
        target = None
        for t in tasks:
            if t["id"] == task_id:
                target = t
                break

        if not target:
            self.send_json({"error": "Task not found"}, 404)
            return

        old_column = target["column"]
        new_column = body.get("column", old_column)

        # Update fields
        for key in ["task", "domain", "notes", "blocked_by", "completed_date", "order"]:
            if key in body:
                target[key] = body[key]

        if "column" in body:
            target["column"] = new_column

        # Auto-set completed_date when moving to done
        if new_column == "done" and old_column != "done" and not target["completed_date"]:
            target["completed_date"] = date.today().strftime("%b %d")

        # Clear completed_date when moving out of done
        if new_column != "done" and old_column == "done":
            target["completed_date"] = ""

        # Auto-set blocked_by when moving to blocked
        if new_column == "blocked" and old_column != "blocked" and not target["blocked_by"]:
            target["blocked_by"] = "TBD"

        # Clear blocked_by when moving out of blocked
        if new_column != "blocked" and old_column == "blocked":
            target["blocked_by"] = ""

        save_tasks(tasks)
        self.send_json(target)

    def delete_task(self, task_id):
        tasks = parse_master_todo(TODO_FILE)
        tasks = [t for t in tasks if t["id"] != task_id]
        save_tasks(tasks)
        self.send_json({"ok": True})

    def reorder_tasks(self, body):
        task_ids = body.get("task_ids", [])
        column = body.get("column")
        domain = body.get("domain")

        if not task_ids or not column:
            self.send_json({"error": "task_ids and column required"}, 400)
            return

        tasks = parse_master_todo(TODO_FILE)
        id_to_task = {t["id"]: t for t in tasks}

        for i, tid in enumerate(task_ids):
            if tid in id_to_task:
                id_to_task[tid]["order"] = i

        save_tasks(tasks)
        self.send_json({"ok": True})

    def undo_action(self):
        if undo():
            self.send_json({"ok": True, "undone": True})
        else:
            self.send_json({"ok": False, "error": "Nothing to undo"}, 400)

    # --- Kaizen API ---

    def get_kaizen(self):
        self.send_json(get_kaizen_grid())

    def update_kaizen(self, body):
        activity = body.get("activity", "")
        value = body.get("value", "")
        target_date = body.get("date", None)
        if not activity:
            self.send_json({"error": "activity required"}, 400)
            return
        save_kaizen_entry(activity, value, target_date)
        self.send_json({"ok": True})

    # --- Kaizen Config API ---

    def create_kaizen_section(self, body):
        name = body.get("display_name", "").strip()
        if not name:
            self.send_json({"error": "display_name required"}, 400)
            return
        # Generate a slug key from the name
        key = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')
        conn = get_db()
        # Ensure unique key
        existing = conn.execute("SELECT key FROM kaizen_sections WHERE key = ?", (key,)).fetchone()
        if existing:
            key = key + "_" + str(int(datetime.now().timestamp()) % 10000)
        max_order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 as n FROM kaizen_sections").fetchone()["n"]
        color = body.get("color", "#f0f0f5")
        conn.execute(
            "INSERT INTO kaizen_sections (key, display_name, sort_order, color) VALUES (?, ?, ?, ?)",
            (key, name, max_order, color)
        )
        conn.commit()
        row = conn.execute("SELECT * FROM kaizen_sections WHERE key = ?", (key,)).fetchone()
        conn.close()
        self.send_json(dict(row), 201)

    def create_kaizen_habit(self, body):
        section_key = body.get("section_key", "").strip()
        name = body.get("display_name", "").strip()
        if not section_key or not name:
            self.send_json({"error": "section_key and display_name required"}, 400)
            return
        csv_key = body.get("csv_key", name).strip()
        habit_type = body.get("type", "toggle")
        conn = get_db()
        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 as n FROM kaizen_habits WHERE section_key = ?",
            (section_key,)
        ).fetchone()["n"]
        conn.execute(
            "INSERT INTO kaizen_habits (csv_key, display_name, section_key, type, priority, sort_order) VALUES (?, ?, ?, ?, ?, ?)",
            (csv_key, name, section_key, habit_type, 0, max_order)
        )
        habit_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()
        row = conn.execute("SELECT * FROM kaizen_habits WHERE id = ?", (habit_id,)).fetchone()
        conn.close()
        self.send_json(dict(row), 201)

    def update_kaizen_section(self, section_key, body):
        conn = get_db()
        fields = []
        values = []
        for key in ["display_name", "sort_order", "color", "archived"]:
            if key in body:
                fields.append(f"{key} = ?")
                values.append(body[key])
        if fields:
            values.append(section_key)
            conn.execute(f"UPDATE kaizen_sections SET {', '.join(fields)} WHERE key = ?", values)
            conn.commit()
        row = conn.execute("SELECT * FROM kaizen_sections WHERE key = ?", (section_key,)).fetchone()
        conn.close()
        self.send_json(dict(row) if row else {"error": "Not found"}, 200 if row else 404)

    def update_kaizen_habit(self, habit_id, body):
        conn = get_db()
        fields = []
        values = []
        for key in ["display_name", "section_key", "sort_order", "priority", "archived"]:
            if key in body:
                fields.append(f"{key} = ?")
                values.append(body[key])
        if fields:
            values.append(habit_id)
            conn.execute(f"UPDATE kaizen_habits SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()
        row = conn.execute("SELECT * FROM kaizen_habits WHERE id = ?", (habit_id,)).fetchone()
        conn.close()
        self.send_json(dict(row) if row else {"error": "Not found"}, 200 if row else 404)

    def reorder_kaizen_sections(self, body):
        keys = body.get("keys", [])
        conn = get_db()
        for i, key in enumerate(keys):
            conn.execute("UPDATE kaizen_sections SET sort_order = ? WHERE key = ?", (i, key))
        conn.commit()
        conn.close()
        self.send_json({"ok": True})

    def reorder_kaizen_habits(self, body):
        habits = body.get("habits", [])  # [{id, section_key, sort_order}]
        conn = get_db()
        for h in habits:
            conn.execute(
                "UPDATE kaizen_habits SET section_key = ?, sort_order = ? WHERE id = ?",
                (h["section_key"], h["sort_order"], h["id"])
            )
        conn.commit()
        conn.close()
        self.send_json({"ok": True})

    # --- Kaizen Row Tasks API ---

    def get_kaizen_row_tasks(self):
        """Return 5 kaizen row tickets with completion counts for today."""
        today = get_today_str()
        conn = get_db()
        dismissed = set(row[0] for row in conn.execute(
            "SELECT task_id FROM today_dismissed WHERE date = ?", (today,)
        ).fetchall())
        conn.close()

        kaizen_today = get_kaizen_today()
        config = db_get_kaizen_config(include_archived=False)

        # Map section keys to ticket ID and icon (name comes from DB display_name)
        ticket_meta = {
            "morning_routine": {"id": "kaizen-morning-routine", "icon": "sunrise"},
            "morning_kaizen": {"id": "kaizen-morning-kaizen", "icon": "activity"},
            "work": {"id": "kaizen-work", "icon": "briefcase"},
            "evening_kaizen": {"id": "kaizen-evening-kaizen", "icon": "moon"},
            "night_routine": {"id": "kaizen-night-routine", "icon": "bed"},
        }

        tasks = []
        for sec in config:
            meta = ticket_meta.get(sec["key"])
            if not meta:
                continue  # skip ratings section
            if meta["id"] in dismissed:
                continue

            # Count completion for this section's habits
            total = 0
            done = 0
            for habit in sec["habits"]:
                if habit["type"] == "rating":
                    continue
                total += 1
                val = kaizen_today.get(habit["csv_key"], "")
                if val and val.upper() not in ("", "NO"):
                    done += 1

            tasks.append({
                "id": meta["id"],
                "task": sec["display_name"],
                "icon": meta["icon"],
                "section_key": sec["key"],
                "done": done,
                "total": total,
                "domain": "Health",
                "column": "todo",
            })

        self.send_json({"tasks": tasks})

    def dismiss_kaizen_row_task(self, task_id):
        """Dismiss a kaizen row ticket for today."""
        conn = get_db()
        today = get_today_str()
        conn.execute("INSERT OR IGNORE INTO today_dismissed (task_id, date) VALUES (?, ?)", (task_id, today))
        conn.commit()
        conn.close()
        self.send_json({"ok": True})

    # Handle OPTIONS for CORS preflight
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main():
    if not os.path.exists(TODO_FILE):
        print(f"Error: {TODO_FILE} not found.")
        print("Run 'bash scripts/setup.sh' first.")
        return

    init_db()
    seed_kaizen_config()
    seed_today_from_morning_plan()
    seed_tomorrow_from_eod()
    print(f"  Database: {DB_FILE}")

    class ReusableHTTPServer(http.server.HTTPServer):
        allow_reuse_address = True
    server = ReusableHTTPServer(("localhost", PORT), KanbanHandler)
    print(f"\n  Momentum OS")
    print(f"  http://localhost:{PORT}")
    print(f"  Synced to: {TODO_FILE}")
    print(f"  Press Ctrl+C to stop.\n")
    webbrowser.open(f"http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
