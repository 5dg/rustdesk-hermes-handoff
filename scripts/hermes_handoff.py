#!/usr/bin/env python3
"""Create and install a credential-free Hermes session handoff bundle."""
from __future__ import annotations

import argparse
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

BUNDLE_VERSION = 1
DB_MEMBER = "state.db"
META_MEMBER = "handoff.json"
MANIFEST_MEMBER = "SHA256SUMS"


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()


def state_db() -> Path:
    return hermes_home() / "state.db"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def online_backup(source: Path, destination: Path) -> None:
    """Make a transactionally consistent SQLite backup, including WAL changes."""
    source_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dest_conn = sqlite3.connect(destination)
        try:
            source_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        source_conn.close()


def require_session(snapshot: Path, session_id: str) -> None:
    conn = sqlite3.connect(f"file:{snapshot}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT 1 FROM sessions WHERE id = ? LIMIT 1", (session_id,)
        ).fetchone()
    except sqlite3.Error as exc:
        raise SystemExit(f"Could not validate Hermes session store: {exc}") from exc
    finally:
        conn.close()
    if row is None:
        raise SystemExit(f"Session ID not found in the snapshot: {session_id}")


def secure_member_name(name: str) -> bool:
    candidate = Path(name)
    return not candidate.is_absolute() and ".." not in candidate.parts


def read_bundle(bundle: Path, workdir: Path) -> tuple[Path, dict]:
    if not bundle.is_file():
        raise SystemExit(f"Bundle does not exist: {bundle}")
    try:
        with zipfile.ZipFile(bundle) as archive:
            names = set(archive.namelist())
            required = {DB_MEMBER, META_MEMBER, MANIFEST_MEMBER}
            if names != required or not all(secure_member_name(n) for n in names):
                raise SystemExit("Invalid bundle layout.")
            archive.extractall(workdir)
    except zipfile.BadZipFile as exc:
        raise SystemExit(f"Invalid ZIP bundle: {exc}") from exc

    db = workdir / DB_MEMBER
    meta = json.loads((workdir / META_MEMBER).read_text(encoding="utf-8"))
    manifest = (workdir / MANIFEST_MEMBER).read_text(encoding="utf-8").strip().split()
    if len(manifest) != 2 or manifest[1] != DB_MEMBER or manifest[0] != sha256(db):
        raise SystemExit("Checksum verification failed.")
    if meta.get("bundle_version") != BUNDLE_VERSION or not isinstance(meta.get("session_id"), str):
        raise SystemExit("Unsupported or malformed handoff metadata.")
    require_session(db, meta["session_id"])
    return db, meta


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

    with tempfile.TemporaryDirectory(prefix="hermes-handoff-") as tmp:
        temp = Path(tmp)
        snapshot = temp / DB_MEMBER
        online_backup(source, snapshot)
        require_session(snapshot, args.session_id)
        metadata = {
            "bundle_version": BUNDLE_VERSION,
            "session_id": args.session_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "contents": [DB_MEMBER],
            "credentials_included": False,
        }
        (temp / META_MEMBER).write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        (temp / MANIFEST_MEMBER).write_text(f"{sha256(snapshot)}  {DB_MEMBER}\n", encoding="utf-8")
        with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in (DB_MEMBER, META_MEMBER, MANIFEST_MEMBER):
                archive.write(temp / name, name)
    print(bundle)
    print(f"Session: {args.session_id}")
    print("Verified snapshot created. Transfer only this ZIP with RustDesk file transfer.")
    return 0


def command_verify(args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory(prefix="hermes-handoff-verify-") as tmp:
        _, meta = read_bundle(Path(args.bundle).expanduser().resolve(), Path(tmp))
    print(f"OK: bundle is valid for session {meta['session_id']}")
    print("Contents: state.db only; credentials_included=false")
    return 0


def command_install(args: argparse.Namespace) -> int:
    if not args.yes_replace:
        raise SystemExit("Refusing to replace local session history. Re-run with --yes-replace after user confirmation.")
    home = hermes_home()
    home.mkdir(parents=True, exist_ok=True)
    target = state_db()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = home / f"state.db.before-handoff-{stamp}.bak"
    with tempfile.TemporaryDirectory(prefix="hermes-handoff-install-") as tmp:
        snapshot, meta = read_bundle(Path(args.bundle).expanduser().resolve(), Path(tmp))
        staged = home / f".state.db.handoff-{os.getpid()}.tmp"
        shutil.copy2(snapshot, staged)
        if target.exists():
            # Preserve a consistent backup of the destination, even if it uses WAL.
            online_backup(target, backup)
        os.replace(staged, target)
    print(f"Installed session store for session: {meta['session_id']}")
    if backup.exists():
        print(f"Previous destination session store backed up at: {backup}")
    print(f"Restart Hermes if it is already running, then run: hermes --resume {meta['session_id']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="create a verified credential-free handoff bundle")
    prepare.add_argument("--session-id", required=True)
    prepare.add_argument("--output-dir", default=".")
    prepare.set_defaults(func=command_prepare)
    verify = commands.add_parser("verify", help="verify a handoff bundle")
    verify.add_argument("bundle")
    verify.set_defaults(func=command_verify)
    install = commands.add_parser("install", help="replace local Hermes state with a verified bundle")
    install.add_argument("bundle")
    install.add_argument("--yes-replace", action="store_true", help="acknowledge local session history replacement")
    install.set_defaults(func=command_install)
    return parser


if __name__ == "__main__":
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))
