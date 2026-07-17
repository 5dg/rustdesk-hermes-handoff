"""Focused regression checks for one-session Hermes handoff bundles."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "hermes_handoff.py"
SCHEMA = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, parent_session_id TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, timestamp REAL);
CREATE TABLE session_model_usage (session_id TEXT, model TEXT, PRIMARY KEY(session_id, model));
"""


def create_db(home: str, session_ids: list[str]) -> None:
    conn = sqlite3.connect(Path(home) / "state.db")
    conn.executescript(SCHEMA)
    for session_id in session_ids:
        conn.execute("INSERT INTO sessions VALUES (?, NULL)", (session_id,))
        conn.execute("INSERT INTO messages(session_id, role, content, timestamp) VALUES (?, 'user', ?, 1)", (session_id, session_id))
        conn.execute("INSERT INTO session_model_usage VALUES (?, 'test')", (session_id,))
    conn.commit()
    conn.close()


class SessionHandoffTest(unittest.TestCase):
    def test_selected_session_only_and_duplicate_zip_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hermes-verify-source-") as source, tempfile.TemporaryDirectory(prefix="hermes-verify-destination-") as destination, tempfile.TemporaryDirectory(prefix="hermes-verify-output-") as output:
            create_db(source, ["wanted", "source-extra"])
            create_db(destination, ["destination-extra"])
            subprocess.run([sys.executable, HELPER, "prepare", "--session-id", "wanted", "--output-dir", output], check=True, env=dict(os.environ, HERMES_HOME=source))
            bundle = next(Path(output).glob("*.zip"))
            subprocess.run([sys.executable, HELPER, "verify", bundle], check=True)
            subprocess.run([sys.executable, HELPER, "install", bundle, "--yes-import"], check=True, env=dict(os.environ, HERMES_HOME=destination))
            conn = sqlite3.connect(Path(destination) / "state.db")
            self.assertEqual(conn.execute("SELECT id FROM sessions ORDER BY id").fetchall(), [("destination-extra",), ("wanted",)])
            conn.close()
            duplicate = Path(output) / "duplicate.zip"
            with zipfile.ZipFile(bundle) as source_zip, zipfile.ZipFile(duplicate, "w") as forged:
                for name in source_zip.namelist():
                    forged.writestr(name, source_zip.read(name))
                forged.writestr("session.json", b"{}")
            rejected = subprocess.run([sys.executable, HELPER, "verify", duplicate], capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Invalid or oversized bundle layout", rejected.stderr)
    def test_round_trip_appends_only_new_messages(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hermes-verify-desktop-") as desktop, tempfile.TemporaryDirectory(prefix="hermes-verify-laptop-") as laptop, tempfile.TemporaryDirectory(prefix="hermes-verify-output-") as output:
            create_db(desktop, ["shared"])
            create_db(laptop, [])
            desktop_env = dict(os.environ, HERMES_HOME=desktop)
            laptop_env = dict(os.environ, HERMES_HOME=laptop)
            subprocess.run([sys.executable, HELPER, "prepare", "--session-id", "shared", "--output-dir", output], check=True, env=desktop_env)
            first = next(Path(output).glob("*.zip"))
            subprocess.run([sys.executable, HELPER, "install", first, "--yes-import"], check=True, env=laptop_env)
            conn = sqlite3.connect(Path(laptop) / "state.db")
            conn.execute("INSERT INTO messages(session_id, role, content, timestamp) VALUES ('shared', 'assistant', 'laptop-work', 2)")
            conn.commit(); conn.close()
            return_dir = Path(output) / "return"; return_dir.mkdir()
            subprocess.run([sys.executable, HELPER, "prepare", "--session-id", "shared", "--output-dir", return_dir], check=True, env=laptop_env)
            returned = next(return_dir.glob("*.zip"))
            subprocess.run([sys.executable, HELPER, "install", returned, "--yes-import"], check=True, env=desktop_env)
            conn = sqlite3.connect(Path(desktop) / "state.db")
            self.assertEqual(conn.execute("SELECT content FROM messages WHERE session_id='shared' ORDER BY id").fetchall(), [("shared",), ("laptop-work",)])
            conn.close()


if __name__ == "__main__":
    unittest.main()
