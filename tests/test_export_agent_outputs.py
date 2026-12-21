"""The agent-output export reads the SQLite table and writes JSON lines."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_agent_outputs.py"


def test_export_writes_one_json_line_per_agent_output(tmp_path: Path) -> None:
    db_path = tmp_path / "efferhub.db"
    output_path = tmp_path / "out" / "agent-outputs.jsonl"
    connection = sqlite3.connect(db_path)
    connection.execute(
        """
        CREATE TABLE agentoutputlog (
            id INTEGER PRIMARY KEY,
            bot_id INTEGER,
            agent_id INTEGER,
            agent_name TEXT,
            agent_role TEXT,
            output_text TEXT,
            channel_id TEXT,
            thread_root_id TEXT,
            trigger_post_id TEXT,
            created_at TEXT
        )
        """
    )
    connection.execute(
        """
        INSERT INTO agentoutputlog (
            id, bot_id, agent_id, agent_name, agent_role, output_text,
            channel_id, thread_root_id, trigger_post_id, created_at
        ) VALUES (1, 4, 9, 'Main Agent', 'speaker', 'hello', 'chan', 'root', 'post', '2026-12-21')
        """
    )
    connection.commit()
    connection.close()

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--db",
            str(db_path),
            "--output",
            str(output_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "Wrote 1 agent outputs" in completed.stdout
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["agent_name"] == "Main Agent"
    assert payload["output_text"] == "hello"
    assert payload["trigger_post_id"] == "post"
    assert "token" not in payload
