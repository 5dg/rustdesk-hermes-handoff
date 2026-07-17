#!/usr/bin/env python3
"""Transfer one Hermes conversation, not the entire Hermes state database."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

BUNDLE_VERSION = 2
PAYLOAD_MEMBER = "session.json"
META_MEMBER = "handoff.json"
MANIFEST_MEMBER = "SHA256SUMS"
TABLES = ("sessions", "messages", "session_model_usage")
MAX_PAYLOAD_BYTES = 128 * 1024 * 1024
MAX_META_BYTES = 1024 * 1024
MAX_MANIFEST_BYTES = 4096


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()


def state_db() -> Path:
    return hermes_home() / "state.db"


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def schema_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def online_backup(source: Path, destination: Path) -> None:
    """Create a transactionally consistent SQLite copy, including WAL changes."""
    source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dest_conn = sqlite3.connect(destination)
        try:
            source_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        source_conn.close()


def json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__bytes_b64__": base64.b64encode(value).decode("ascii")}
    return value


def restore_value(value: Any) -> Any:
    if isinstance(value, dict) and set(value) == {"__bytes_b64__"}:
        return base64.b64decode(value["__bytes_b64__"])
    return value


def rows_for_session(conn: sqlite3.Connection, table: str, session_id: str) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    if table == "sessions":
        rows = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchall()
    else:
        rows = conn.execute(f"SELECT * FROM {table} WHERE session_id = ?", (session_id,)).fetchall()
    return [{key: json_value(row[key]) for key in row.keys()} for row in rows]


def build_payload(snapshot: Path, session_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(f"file:{snapshot}?mode=ro", uri=True)
    try:
        tables = {table: rows_for_session(conn, table, session_id) for table in TABLES}
        schema = {table: schema_columns(conn, table) for table in TABLES}
    except sqlite3.Error as exc:
        raise SystemExit(f"Could not read Hermes session store: {exc}") from exc
    finally:
        conn.close()
    if len(tables["sessions"]) != 1:
        raise SystemExit(f"Session ID not found in Hermes state database: {session_id}")
    return {"bundle_version": BUNDLE_VERSION, "session_id": session_id, "schema": schema, "tables": tables}


def secure_member_name(name: str) -> bool:
    candidate = Path(name)
    return not candidate.is_absolute() and ".." not in candidate.parts


def validate_payload(payload: Any) -> None:
    if not isinstance(payload, dict) or payload.get("bundle_version") != BUNDLE_VERSION or not isinstance(payload.get("session_id"), str):
        raise SystemExit("Unsupported or malformed handoff payload.")
    tables = payload.get("tables")
    schema = payload.get("schema")
    if not isinstance(tables, dict) or set(tables) != set(TABLES) or not isinstance(schema, dict) or set(schema) != set(TABLES):
        raise SystemExit("Handoff payload has unexpected tables.")
    for table in TABLES:
        if not isinstance(tables[table], list) or not isinstance(schema[table], list) or not schema[table] or any(not isinstance(column, str) for column in schema[table]):
            raise SystemExit("Handoff payload has malformed table data.")
        if any(not isinstance(row, dict) or set(row) != set(schema[table]) for row in tables[table]):
            raise SystemExit("Handoff payload rows do not match their schema.")
    if len(tables["sessions"]) != 1 or tables["sessions"][0].get("id") != payload["session_id"]:
        raise SystemExit("Handoff payload does not contain the requested session.")
    if any(row.get("session_id") != payload["session_id"] for table in TABLES[1:] for row in tables[table]):
        raise SystemExit("Handoff payload includes records from another session.")


def read_bundle(bundle: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    if not bundle.is_file():
        raise SystemExit(f"Bundle does not exist: {bundle}")
    limits = {PAYLOAD_MEMBER: MAX_PAYLOAD_BYTES, META_MEMBER: MAX_META_BYTES, MANIFEST_MEMBER: MAX_MANIFEST_BYTES}
    try:
        with zipfile.ZipFile(bundle) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or set(names) != set(limits) or any(info.is_dir() or info.file_size > limits[info.filename] for info in infos):
                raise SystemExit("Invalid or oversized bundle layout.")
            members = {name: archive.read(name) for name in limits}
    except zipfile.BadZipFile as exc:
        raise SystemExit(f"Invalid ZIP bundle: {exc}") from exc
    manifest = members[MANIFEST_MEMBER].decode("utf-8", "strict").strip().splitlines()
    expected = {line.split(maxsplit=1)[1]: line.split(maxsplit=1)[0] for line in manifest if len(line.split(maxsplit=1)) == 2}
    if len(manifest) != 2 or len(expected) != 2 or expected.get(PAYLOAD_MEMBER) != sha256_bytes(members[PAYLOAD_MEMBER]) or expected.get(META_MEMBER) != sha256_bytes(members[META_MEMBER]):
        raise SystemExit("Checksum verification failed.")
    try:
        payload = json.loads(members[PAYLOAD_MEMBER])
        metadata = json.loads(members[META_MEMBER])
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Malformed handoff JSON: {exc}") from exc
    validate_payload(payload)
    counts = {table: len(payload["tables"][table]) for table in TABLES}
    if not isinstance(metadata, dict) or metadata.get("bundle_version") != BUNDLE_VERSION or metadata.get("session_id") != payload["session_id"] or metadata.get("contents") != counts or metadata.get("scope") != "one_session" or metadata.get("credentials_included") is not False:
        raise SystemExit("Handoff metadata does not match payload.")
    return payload, metadata


def command_prepare(args: argparse.Namespace) -> int:
    source = state_db()
    if not source.is_file():
        raise SystemExit(f"Hermes state database not found: {source}")
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bundle = output_dir / f"hermes-handoff-{stamp}.zip"
    if bundle.exists():
        raise SystemExit(f"Refusing to overwrite existing bundle: {bundle}")
    with tempfile.TemporaryDirectory(prefix="hermes-handoff-") as temp_dir:
        temp = Path(temp_dir)
        snapshot = temp / "source-state.db"
        online_backup(source, snapshot)
        payload = build_payload(snapshot, args.session_id)
        payload_bytes = (json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        (temp / PAYLOAD_MEMBER).write_bytes(payload_bytes)
        counts = {table: len(payload["tables"][table]) for table in TABLES}
        metadata = {
            "bundle_version": BUNDLE_VERSION,
            "session_id": args.session_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "contents": counts,
            "credentials_included": False,
            "scope": "one_session",
        }
        meta_bytes = (json.dumps(metadata, indent=2) + "\n").encode("utf-8")
        (temp / META_MEMBER).write_bytes(meta_bytes)
        (temp / MANIFEST_MEMBER).write_text(f"{sha256_bytes(payload_bytes)}  {PAYLOAD_MEMBER}\n{sha256_bytes(meta_bytes)}  {META_MEMBER}\n", encoding="utf-8")
        fd = os.open(bundle, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as bundle_file, zipfile.ZipFile(bundle_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in (PAYLOAD_MEMBER, META_MEMBER, MANIFEST_MEMBER):
                archive.write(temp / name, name)
    print(bundle)
    print(f"Session: {args.session_id}; messages: {counts['messages']}")
    print("Verified one-session bundle created. No credentials or unrelated sessions are included.")
    return 0


def command_verify(args: argparse.Namespace) -> int:
    payload, metadata = read_bundle(Path(args.bundle).expanduser().resolve())
    counts = metadata["contents"]
    print(f"OK: one-session bundle for {payload['session_id']}")
    print(f"Records: {counts['sessions']} session, {counts['messages']} messages, {counts['session_model_usage']} usage rows")
    print("Credentials included: false")
    return 0


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def message_fingerprint(row: dict[str, Any]) -> str:
    """Stable identity for a message across databases with different row IDs."""
    value = {key: row[key] for key in sorted(row) if key != "id"}
    return sha256_bytes(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def existing_messages(conn: sqlite3.Connection, session_id: str) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM messages WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    return [{key: json_value(row[key]) for key in row.keys()} for row in rows]


def insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]], *, skip_id: bool = False, replace: bool = False) -> None:
    available = table_columns(conn, table)
    for raw_row in rows:
        row = {key: restore_value(value) for key, value in raw_row.items() if key in available and not (skip_id and key == "id")}
        if not row:
            continue
        columns = list(row)
        placeholders = ", ".join("?" for _ in columns)
        verb = "INSERT OR REPLACE" if replace else "INSERT"
        conn.execute(f"{verb} INTO {table} ({', '.join(columns)}) VALUES ({placeholders})", [row[column] for column in columns])


def command_install(args: argparse.Namespace) -> int:
    if not args.yes_import:
        raise SystemExit("Refusing to import into local session history. Re-run with --yes-import after user confirmation.")
    home = hermes_home()
    target = state_db()
    if not target.is_file():
        raise SystemExit(f"Destination Hermes state database not found: {target}. Start Hermes once on this device first.")
    payload, _ = read_bundle(Path(args.bundle).expanduser().resolve())
    session_id = payload["session_id"]
    conn = sqlite3.connect(target)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        already_present = bool(conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone())
        destination_schema = {table: table_columns(conn, table) for table in TABLES}
        if any(not destination_schema[table] or not set(payload["schema"][table]).issubset(destination_schema[table]) for table in TABLES):
            raise SystemExit("Destination Hermes database is incompatible with this bundle; no fields were dropped.")
        backup = home / f"state.db.before-session-import-{time.time_ns()}.bak"
        online_backup(target, backup)
        os.chmod(backup, 0o600)
        session = dict(payload["tables"]["sessions"][0])
        session["parent_session_id"] = None
        incoming = payload["tables"]["messages"]
        current = existing_messages(conn, session_id) if already_present else []
        incoming_ids = [message_fingerprint(row) for row in incoming]
        current_ids = [message_fingerprint(row) for row in current]
        if current_ids != incoming_ids[:len(current_ids)]:
            raise SystemExit("Session conflict: destination history is not a prefix of the incoming handoff. Use RustDesk Remote Takeover or resolve manually.")
        new_messages = incoming[len(current):]
        conn.execute("BEGIN IMMEDIATE")
        if already_present:
            fields = {key: restore_value(value) for key, value in session.items() if key in destination_schema["sessions"] and key not in {"id", "parent_session_id"}}
            if fields:
                conn.execute(f"UPDATE sessions SET {', '.join(f'{key} = ?' for key in fields)} WHERE id = ?", [*fields.values(), session_id])
        else:
            insert_rows(conn, "sessions", [session])
        insert_rows(conn, "messages", new_messages, skip_id=True)
        insert_rows(conn, "session_model_usage", payload["tables"]["session_model_usage"], replace=True)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"Imported one session: {session_id}")
    print(f"Destination state backup: {backup}")
    print(f"Restart Hermes if it is already running, then run: hermes --resume {session_id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="export exactly one Hermes session")
    prepare.add_argument("--session-id", required=True)
    prepare.add_argument("--output-dir", default=".")
    prepare.set_defaults(func=command_prepare)
    verify = commands.add_parser("verify", help="verify a one-session handoff bundle")
    verify.add_argument("bundle")
    verify.set_defaults(func=command_verify)
    install = commands.add_parser("install", help="import one session into the local Hermes store")
    install.add_argument("bundle")
    install.add_argument("--yes-import", action="store_true", help="acknowledge one-session import")
    install.set_defaults(func=command_install)
    return parser


if __name__ == "__main__":
    arguments = build_parser().parse_args()
    raise SystemExit(arguments.func(arguments))
