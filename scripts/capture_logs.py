#!/usr/bin/env python3
"""
Capture and filter Efferhub JSON logs for agent debugging.
This script can tail logs from a file or parse JSON logs from stdout.
"""

import json
import sys
import subprocess
from datetime import datetime
from typing import Optional

def parse_json_log(line: str) -> Optional[dict]:
    """Parse a JSON log line."""
    try:
        return json.loads(line.strip())
    except json.JSONDecodeError:
        return None

def format_log_entry(entry: dict) -> str:
    """Format a log entry for display."""
    time = entry.get("time", "")
    level = entry.get("level", "UNKNOWN")
    logger = entry.get("logger", "")
    message = entry.get("message", "")
    
    # Color codes
    colors = {
        "ERROR": "\033[0;31m",
        "WARNING": "\033[1;33m",
        "INFO": "\033[0;32m",
        "DEBUG": "\033[0;36m",
    }
    reset = "\033[0m"
    
    color = colors.get(level, "")
    level_str = f"{color}{level:8}{reset}"
    
    # Extract logger name (e.g., "efferhub.ws_worker" -> "ws_worker")
    logger_short = logger.split(".")[-1] if "." in logger else logger
    
    return f"{time} {level_str} [{logger_short:15}] {message}"

def filter_agent_logs(entry: dict, bot_id: Optional[int] = None, agent_id: Optional[int] = None) -> bool:
    """Check if log entry is agent-related and matches filters."""
    message = entry.get("message", "").lower()
    logger_name = entry.get("logger", "").lower()
    
    # Check if it's agent-related
    agent_keywords = [
        "agent",
        "llm",
        "generating reply",
        "processing agent",
        "agent produced",
        "agent processing complete",
        "process_message",
    ]
    
    is_agent_related = any(keyword in message.lower() or keyword in logger_name for keyword in agent_keywords)
    
    if not is_agent_related:
        return False
    
    # Filter by bot_id if specified
    if bot_id is not None:
        message_lower = message.lower()
        if f"bot {bot_id}" not in message_lower and f"bot_id.*{bot_id}" not in message_lower:
            # Try to extract bot_id from message
            if f"bot {bot_id}" not in message and f"bot_id={bot_id}" not in message:
                return False
    
    # Filter by agent_id if specified
    if agent_id is not None:
        message_lower = message.lower()
        if f"agent {agent_id}" not in message_lower and f"agent.*{agent_id}" not in message_lower:
            return False
    
    return True

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Capture and filter Efferhub JSON logs for agent debugging")
    parser.add_argument("--bot-id", type=int, help="Filter logs for specific bot ID")
    parser.add_argument("--agent-id", type=int, help="Filter logs for specific agent ID")
    parser.add_argument("--level", choices=["DEBUG", "INFO", "WARNING", "ERROR"], help="Filter by log level")
    parser.add_argument("--file", help="Read from log file instead of stdin")
    parser.add_argument("--tail", type=int, default=100, help="Show last N lines (default: 100)")
    parser.add_argument("--follow", "-f", action="store_true", help="Follow log file (like tail -f)")
    
    args = parser.parse_args()
    
    if args.file:
        # Read from file
        try:
            with open(args.file, "r") as f:
                if args.follow:
                    # Tail -f style following
                    import time
                    f.seek(0, 2)  # Go to end of file
                    while True:
                        line = f.readline()
                        if line:
                            entry = parse_json_log(line)
                            if entry and filter_agent_logs(entry, args.bot_id, args.agent_id):
                                if not args.level or entry.get("level") == args.level:
                                    print(format_log_entry(entry))
                        else:
                            time.sleep(0.1)
                else:
                    # Read last N lines
                    lines = f.readlines()
                    for line in lines[-args.tail:]:
                        entry = parse_json_log(line)
                        if entry and filter_agent_logs(entry, args.bot_id, args.agent_id):
                            if not args.level or entry.get("level") == args.level:
                                print(format_log_entry(entry))
        except FileNotFoundError:
            print(f"Error: Log file '{args.file}' not found", file=sys.stderr)
            sys.exit(1)
    else:
        # Read from stdin
        for line in sys.stdin:
            entry = parse_json_log(line)
            if entry and filter_agent_logs(entry, args.bot_id, args.agent_id):
                if not args.level or entry.get("level") == args.level:
                    print(format_log_entry(entry))

if __name__ == "__main__":
    main()








