"""Proactive local scheduler for Goals and saved Routines (never runs silently)."""
from datetime import datetime, timedelta


def list_schedules(store):
    return [(k, v) for k, v in store.items("schedule") if isinstance(v, dict)]


def save_schedule(store, kind, ref_id, label, task_text, interval_minutes=1440, plan=None):
    if interval_minutes < 1:
        raise ValueError("Interval must be at least 1 minute.")
    next_run = (datetime.now() + timedelta(minutes=interval_minutes)).isoformat(timespec="minutes")
    return store.save("schedule", {
        "kind": kind,
        "ref_id": ref_id,
        "label": label.strip() or "Scheduled task",
        "task": task_text,
        "plan": plan,
        "interval_minutes": int(interval_minutes),
        "next_run": next_run,
        "enabled": True,
    })


def due_schedules(store, now=None):
    """Return schedules whose next_run <= now, advancing their next_run timestamp."""
    now = now or datetime.now()
    due = []
    for key, item in list_schedules(store):
        if not item.get("enabled", True):
            continue
        try:
            when = datetime.fromisoformat(item["next_run"])
        except (KeyError, ValueError):
            continue
        if when <= now:
            due.append((key, dict(item)))
            step = max(1, int(item.get("interval_minutes", 1440)))
            nxt = when + timedelta(minutes=step)
            while nxt <= now:
                nxt += timedelta(minutes=step)
            updated = dict(item, next_run=nxt.isoformat(timespec="minutes"))
            store.update("schedule", key, updated)
    return due


def schedule_summary(store, kind, ref_id):
    matches = [v for _, v in list_schedules(store) if v.get("kind") == kind and v.get("ref_id") == ref_id and v.get("enabled", True)]
    if not matches:
        return ""
    nxt = min(m.get("next_run", "") for m in matches)
    return f"Next: {nxt.replace('T', ' ')}"
