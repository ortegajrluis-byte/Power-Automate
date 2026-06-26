"""
import_existing.py — bootstrap career_log.json from existing .txt notes.

Reads every .txt file under your Work Portfolio folder, asks Claude to parse and
categorize the content into projects / skills / accomplishments / certification
progress, and merges the result into career_log.json so the voice agent starts
with your full history already loaded.

Run this ONCE before using the agent (re-running is safe — entries merge and
deduplicate rather than duplicating).

Usage:
    setx ANTHROPIC_API_KEY "sk-ant-..."     # then open a new terminal
    python import_existing.py
    python import_existing.py --portfolio "D:\\some\\other\\folder"   # override path
    python import_existing.py --dry-run                              # parse, don't write

Requires the ANTHROPIC_API_KEY environment variable.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

import anthropic

import career_log as cl

MODEL = "claude-opus-4-8"

# Default location of the user's existing notes (from the project brief).
DEFAULT_PORTFOLIO = r"C:\Users\orteg\OneDrive\Resume\Claude\Projects\Work Portfolio"

# JSON schema Claude must fill in for each file. additionalProperties:false +
# required everywhere is mandatory for structured outputs.
PARSE_SCHEMA = {
    "type": "object",
    "properties": {
        "projects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "skills": {"type": "array", "items": {"type": "string"}},
                    "impact": {"type": "string"},
                    "date": {"type": "string"},
                },
                "required": ["name", "description", "skills", "impact", "date"],
                "additionalProperties": False,
            },
        },
        "skills": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "level": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "level", "evidence"],
                "additionalProperties": False,
            },
        },
        "accomplishments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "metrics": {"type": "string"},
                    "date": {"type": "string"},
                },
                "required": ["title", "description", "metrics", "date"],
                "additionalProperties": False,
            },
        },
        "certification_progress": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "status": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["name", "status", "note"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["projects", "skills", "accomplishments", "certification_progress"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = (
    "You parse a person's raw professional notes into structured career data. "
    "Extract only what the text supports — do not invent projects, metrics, or "
    "skills that aren't stated or strongly implied. Leave a field as an empty "
    "string or empty list when the note doesn't cover it. Skills should be "
    "concrete and resume-worthy (tools, platforms, methodologies), not vague "
    "traits. For certification_progress, only include entries when the note "
    "actually mentions a certification or exam."
)


def find_txt_files(folder: str) -> list[str]:
    pattern = os.path.join(folder, "**", "*.txt")
    return sorted(glob.glob(pattern, recursive=True))


def parse_file(client: anthropic.Anthropic, text: str, filename: str) -> dict:
    """Send one file's contents to Claude and get back structured data."""
    response = client.messages.create(
        model=MODEL,
        max_tokens=8000,
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": (
                f"Source file: {filename}\n\n"
                f"Parse the following notes into the career schema:\n\n{text}"
            ),
        }],
        # Structured output: the response's first text block is guaranteed to be
        # valid JSON matching PARSE_SCHEMA.
        output_config={"format": {"type": "json_schema", "schema": PARSE_SCHEMA}},
    )
    for block in response.content:
        if block.type == "text":
            return json.loads(block.text)
    return {"projects": [], "skills": [], "accomplishments": [],
            "certification_progress": []}


def merge_parsed(log: dict, parsed: dict) -> int:
    """Fold one file's parsed result into the log. Returns entries added/merged."""
    touched = 0
    for project in parsed.get("projects", []):
        if project.get("name"):
            cl.add_entry(log, "projects", project)
            touched += 1
    for skill in parsed.get("skills", []):
        if skill.get("name"):
            cl.add_entry(log, "skills", skill)
            touched += 1
    for acc in parsed.get("accomplishments", []):
        if acc.get("title"):
            cl.add_entry(log, "accomplishments", acc)
            touched += 1
    for prog in parsed.get("certification_progress", []):
        if prog.get("name"):
            cl.add_certification_progress(
                log, prog["name"], prog.get("note", ""),
                status=prog.get("status") or None)
            touched += 1
    return touched


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portfolio", default=DEFAULT_PORTFOLIO,
                        help="Folder to scan for .txt files")
    parser.add_argument("--dry-run", action="store_true",
                        help="Parse and report, but do not write career_log.json")
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ERROR: set the ANTHROPIC_API_KEY environment variable first.",
              file=sys.stderr)
        return 1

    if not os.path.isdir(args.portfolio):
        print(f"ERROR: portfolio folder not found:\n  {args.portfolio}\n"
              f"Pass --portfolio to point at the right location.", file=sys.stderr)
        return 1

    files = find_txt_files(args.portfolio)
    if not files:
        print(f"No .txt files found under {args.portfolio}. Nothing to import.")
        return 0

    print(f"Found {len(files)} .txt file(s) under {args.portfolio}.\n")
    client = anthropic.Anthropic()
    log = cl.load_log()
    total = 0

    for i, path in enumerate(files, 1):
        name = os.path.relpath(path, args.portfolio)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read().strip()
        except OSError as e:
            print(f"  [{i}/{len(files)}] {name}: skipped ({e})")
            continue
        if not text:
            print(f"  [{i}/{len(files)}] {name}: empty, skipped")
            continue

        print(f"  [{i}/{len(files)}] {name}: parsing...", flush=True)
        try:
            parsed = parse_file(client, text, name)
        except anthropic.APIError as e:
            print(f"      API error, skipped: {e}")
            continue
        added = merge_parsed(log, parsed)
        total += added
        print(f"      extracted {added} item(s)")

    print(f"\nDone. {total} item(s) extracted across {len(files)} file(s).")
    print("Current log:", cl.summarize_counts(log))

    if args.dry_run:
        print("\n(--dry-run) career_log.json was NOT modified.")
    else:
        cl.save_log(log)
        print(f"\nWrote {cl.log_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
