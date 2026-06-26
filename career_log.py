"""
career_log.py — storage layer for the voice career assistant.

A single JSON file (career_log.json) holds the user's full professional history.
Both import_existing.py (bulk load) and agent.py (live conversation) read and
write through the helpers here so the schema stays consistent.

Schema
------
{
  "profile":         { "name": str, "title": str, "notes": str },
  "projects":        [ { "name", "description", "skills": [str], "impact", "date" } ],
  "certifications":  [ { "name", "status", "target_date", "progress_notes": [str] } ],
  "skills":          [ { "name", "level", "evidence": [str] } ],
  "accomplishments": [ { "title", "description", "metrics", "date" } ],
  "meta":            { "created", "last_updated" }
}

Categories that the assistant can append to: projects, certifications, skills,
accomplishments. Each is a list of objects. Helpers below deduplicate by a
natural key (name/title) and merge new detail into existing entries instead of
creating duplicates.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

LOG_FILENAME = "career_log.json"

# Certifications the user is starting with, per the project brief.
SEED_CERTIFICATIONS = [
    {"name": "Microsoft AB-410", "status": "pursuing", "target_date": "", "progress_notes": []},
    {"name": "Microsoft AB-100", "status": "pursuing", "target_date": "", "progress_notes": []},
]

CATEGORIES = ("projects", "certifications", "skills", "accomplishments")

# Natural key used to detect "the same entry" within a category.
_KEY_FIELD = {
    "projects": "name",
    "certifications": "name",
    "skills": "name",
    "accomplishments": "title",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_log() -> dict:
    """A fresh, empty log seeded with the two starting certifications."""
    return {
        "profile": {"name": "", "title": "", "notes": ""},
        "projects": [],
        "certifications": [dict(c) for c in SEED_CERTIFICATIONS],
        "skills": [],
        "accomplishments": [],
        "meta": {"created": _now(), "last_updated": _now()},
    }


def log_path(directory: str | None = None) -> str:
    """Absolute path to career_log.json (next to this file by default)."""
    base = directory or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, LOG_FILENAME)


def load_log(path: str | None = None) -> dict:
    """Load the log, creating a seeded one on disk if it does not exist."""
    path = path or log_path()
    if not os.path.exists(path):
        log = default_log()
        save_log(log, path)
        return log
    with open(path, "r", encoding="utf-8") as f:
        log = json.load(f)
    return _ensure_shape(log)


def save_log(log: dict, path: str | None = None) -> None:
    path = path or log_path()
    log.setdefault("meta", {})
    log["meta"]["last_updated"] = _now()
    # Write atomically-ish: temp file then replace, so a crash mid-write can't
    # corrupt the only copy of the user's history.
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def _ensure_shape(log: dict) -> dict:
    """Backfill any missing top-level keys so older files keep working."""
    base = default_log()
    for key, value in base.items():
        log.setdefault(key, value)
    # Make sure the seed certs exist even if the file pre-dates them.
    existing = {c.get("name", "").lower() for c in log["certifications"]}
    for cert in SEED_CERTIFICATIONS:
        if cert["name"].lower() not in existing:
            log["certifications"].append(dict(cert))
    return log


def _find(entries: list[dict], key_field: str, value: str) -> dict | None:
    value_l = (value or "").strip().lower()
    if not value_l:
        return None
    for entry in entries:
        if str(entry.get(key_field, "")).strip().lower() == value_l:
            return entry
    return None


def add_entry(log: dict, category: str, entry: dict) -> tuple[dict, str]:
    """
    Insert or merge `entry` into `log[category]`.

    Returns (log, human_message) where human_message describes what happened,
    suitable for speaking back to the user or printing.

    Merge behavior: if an entry with the same natural key already exists, list
    fields (skills, evidence, progress_notes) are unioned and scalar fields are
    filled in only when previously empty — so re-logging the same project adds
    detail rather than clobbering it.
    """
    if category not in CATEGORIES:
        raise ValueError(f"Unknown category {category!r}; expected one of {CATEGORIES}")

    entries = log.setdefault(category, [])
    key_field = _KEY_FIELD[category]
    key_value = entry.get(key_field, "")
    existing = _find(entries, key_field, key_value)

    if existing is None:
        entries.append(entry)
        label = key_value or category[:-1]
        return log, f"Added new {category[:-1]}: {label}."

    # Merge into the existing entry.
    for field, value in entry.items():
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            current = existing.setdefault(field, [])
            seen = {str(x).strip().lower() for x in current}
            for item in value:
                if str(item).strip().lower() not in seen:
                    current.append(item)
        else:
            if not existing.get(field):
                existing[field] = value
    return log, f"Updated existing {category[:-1]}: {key_value}."


def add_certification_progress(log: dict, name: str, note: str,
                               status: str | None = None) -> tuple[dict, str]:
    """Append a progress note (and optionally update status) for a cert."""
    cert = _find(log.setdefault("certifications", []), "name", name)
    if cert is None:
        cert = {"name": name, "status": status or "pursuing",
                "target_date": "", "progress_notes": []}
        log["certifications"].append(cert)
    if note:
        cert.setdefault("progress_notes", []).append(f"{_now()[:10]}: {note}")
    if status:
        cert["status"] = status
    return log, f"Logged progress for {name}."


def summarize_counts(log: dict) -> str:
    """One-line inventory, handy for greetings and debugging."""
    return (f"{len(log.get('projects', []))} projects, "
            f"{len(log.get('skills', []))} skills, "
            f"{len(log.get('accomplishments', []))} accomplishments, "
            f"{len(log.get('certifications', []))} certifications")
