"""Export an Event lap-detail backfill patch from the local YurLaps database.

The script opens the SQLite database read-only, finds one final non-archived
Event (by exact id or unique part of its name), reads its stored stage result
rows and ``event_lap`` rows, and writes the JSON patch accepted by the website
RPC ``public.backfill_event_lap_details(uuid, jsonb)``.

Usage:
    python tools/export_event_lap_backfill.py --event "GS Autowork" \
        --output gs-autowork-lap-backfill.json

The patch is written to stdout when ``--output`` is omitted or ``-``; a
human-readable summary always goes to stderr.  All operator messages are
ASCII-only so the script also runs on Windows cp1252 consoles.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import default_data_dir  # noqa: E402
from app.event_lap_backfill import (  # noqa: E402
    build_backfill_patch,
    event_is_final,
)

try:                     # Windows cp1252 console cannot print fancy glyphs
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass


def _ascii(value) -> str:
    """Keep diagnostic text printable on any Windows/locale console."""
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def _warn(message: str) -> None:
    sys.stderr.write(_ascii(message) + "\n")


def open_read_only(path: Path) -> sqlite3.Connection:
    path = Path(path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Database not found: {path}")
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
    except sqlite3.Error as error:
        raise RuntimeError(f"Cannot open database read-only: {error}") from error
    return conn


def _load_document(raw) -> dict | None:
    try:
        document = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _eligibility(row, document: dict) -> str:
    if row["archived_at"] is not None:
        return "archived"
    if not event_is_final(document):
        return "not final"
    return "eligible"


def select_event(conn: sqlite3.Connection, query: str):
    """Pick one eligible Event row/document; exact id wins over name parts."""
    query = str(query or "").strip()
    if not query:
        raise ValueError("--event requires an Event id or name")
    try:
        rows = conn.execute(
            "SELECT id, document_json, archived_at FROM event_meet"
            " ORDER BY updated_at DESC"
        ).fetchall()
    except sqlite3.Error as error:
        raise RuntimeError(
            f"Not a readable YurLaps club database: {error}") from error

    parsed = []
    for row in rows:
        document = _load_document(row["document_json"])
        if document is None:
            continue
        parsed.append((row, document))

    exact = [(row, document) for row, document in parsed
             if str(row["id"]) == query]
    if exact:
        row, document = exact[0]
        reason = _eligibility(row, document)
        if reason == "archived":
            raise ValueError(
                f"Event {row['id']} is archived; archived Events cannot be "
                "backfilled")
        if reason == "not final":
            raise ValueError(
                f"Event {row['id']} is not final; only final Events can be "
                "backfilled")
        return row, document

    needle = query.casefold()
    matches = [(row, document) for row, document in parsed
               if needle in str(document.get("name") or "").casefold()]
    if not matches:
        raise ValueError(f"No Event matches --event {query!r}")
    eligible = [(row, document) for row, document in matches
                if _eligibility(row, document) == "eligible"]
    if len(eligible) == 1:
        return eligible[0]
    if len(eligible) > 1:
        listing = ", ".join(
            f"{row['id']} ({document.get('name') or 'unnamed'})"
            for row, document in eligible)
        raise ValueError(
            f"Multiple final Events match {query!r}: {listing}. "
            "Pass the exact Event id.")
    details = ", ".join(
        f"{row['id']} ({document.get('name') or 'unnamed'}: "
        f"{_eligibility(row, document)})"
        for row, document in matches)
    raise ValueError(
        f"No final non-archived Event matches {query!r}: {details}")


def load_event_inputs(conn: sqlite3.Connection, event_id: str) -> dict:
    results_by_stage = {}
    try:
        result_rows = conn.execute(
            "SELECT stage_id, result_json FROM event_stage_result"
            " WHERE event_id=? ORDER BY saved_at", (event_id,)
        ).fetchall()
    except sqlite3.Error as error:
        raise RuntimeError(f"Cannot read event_stage_result: {error}") from error
    for row in result_rows:
        try:
            payload = json.loads(row["result_json"] or "{}")
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"Stage result {row['stage_id']} has invalid JSON: {error}"
            ) from error
        raw_rows = payload.get("rows") if isinstance(payload, dict) else None
        rows = [item for item in (raw_rows or []) if isinstance(item, dict)] \
            if isinstance(raw_rows, list) else []
        results_by_stage[str(row["stage_id"])] = rows
    try:
        lap_rows = conn.execute(
            "SELECT stage_id, entry_id, lap_no, lap_ms, source, valid"
            " FROM event_lap WHERE event_id=? ORDER BY id", (event_id,)
        ).fetchall()
    except sqlite3.Error as error:
        raise RuntimeError(f"Cannot read event_lap: {error}") from error
    return {
        "results_by_stage": results_by_stage,
        "laps": [dict(row) for row in lap_rows],
    }


def export_event(conn: sqlite3.Connection, query: str) -> tuple:
    row, document = select_event(conn, query)
    event_id = str(row["id"])
    inputs = load_event_inputs(conn, event_id)
    patch = build_backfill_patch(
        event_id, document, inputs["results_by_stage"], inputs["laps"])
    return row, document, patch


def _summary(document: dict, event_id: str, patch: dict) -> str:
    stages = patch.get("stages") or []
    results = sum(len(stage.get("results") or []) for stage in stages)
    laps = sum(len(result.get("lap_details") or [])
               for stage in stages for result in (stage.get("results") or []))
    return (
        f"Event: {document.get('name') or '(unnamed)'} ({event_id})\n"
        f"Stages: {len(stages)}, results: {results}, laps: {laps}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export an Event lap-detail backfill patch from the local "
                    "YurLaps SQLite database (read-only).")
    parser.add_argument(
        "--db", default=None,
        help="Path to yurlaps_club.sqlite3 "
             "(default: %APPDATA%/YurLaps on Windows, ~/.yurlaps elsewhere)")
    parser.add_argument(
        "--event", required=True,
        help="Event id or unique part of the Event name")
    parser.add_argument(
        "--output", default="-",
        help="Write the JSON patch to this file, or - for stdout (default)")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    db_path = (Path(args.db).expanduser() if args.db
               else default_data_dir() / "yurlaps_club.sqlite3")
    conn = None
    try:
        conn = open_read_only(db_path)
        row, document, patch = export_event(conn, args.event)
        encoded = json.dumps(patch, indent=2, ensure_ascii=True) + "\n"
        output = str(args.output or "-").strip()
        if output in ("", "-"):
            sys.stdout.write(encoded)
            destination = "stdout"
        else:
            output_path = Path(output).expanduser()
            if output_path.resolve() == Path(db_path).resolve():
                raise ValueError("Refusing to overwrite the source database")
            try:
                output_path.write_text(encoded, encoding="utf-8")
            except OSError as error:
                raise RuntimeError(
                    f"Cannot write output file {output_path}: {error}") from error
            destination = str(output_path)
        _warn(_summary(document, str(row["id"]), patch))
        _warn(f"Database: {db_path} (read-only)")
        _warn(f"Wrote patch to: {destination}")
        return 0
    except (ValueError, RuntimeError, FileNotFoundError) as error:
        _warn(f"Error: {error}")
        return 1
    except sqlite3.Error as error:
        _warn(f"Error: database error: {error}")
        return 1
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
