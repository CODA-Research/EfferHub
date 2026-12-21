#!/usr/bin/env python3
"""Write agent outputs from the Efferhub SQLite database as JSON lines.

Chat messages stay in Mattermost. This script reads only the agentoutputlog
table. It does not read bot tokens.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

COLUMNS = (
    "id",
    "bot_id",
    "agent_id",
    "agent_name",
    "agent_role",
    "output_text",
    "channel_id",
    "thread_root_id",
    "trigger_post_id",
    "created_at",
)


def default_db_path() -> Path:
    data_dir = os.environ.get("EFFERHUB_DATA_DIR") or "./data"
    return Path(data_dir) / "efferhub.db"


def export_agent_outputs(db_path: Path, output_path: Path) -> int:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")

    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        connection.row_factory = sqlite3.Row
        names = {
            row[1]
            for row in connection.execute("PRAGMA table_info(agentoutputlog)")
        }
        if not names:
            raise RuntimeError("Table agentoutputlog is not in this database.")
        missing = [name for name in COLUMNS if name not in names]
        if missing:
            raise RuntimeError("agentoutputlog is missing columns: " + ", ".join(missing))

        rows = connection.execute(
            "SELECT "
            + ", ".join(COLUMNS)
            + " FROM agentoutputlog ORDER BY id"
        )
        count = 0
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as handle:
            for row in rows:
                payload = {name: row[name] for name in COLUMNS}
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
                count += 1
        return count
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None, help="Path to efferhub.db")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("agent-outputs.jsonl"),
        help="JSON lines file to write",
    )
    args = parser.parse_args(argv)
    db_path = args.db or default_db_path()
    try:
        count = export_agent_outputs(db_path, args.output)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Wrote {count} agent outputs to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
