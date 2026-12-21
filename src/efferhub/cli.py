"""Console entry point for Efferhub."""

from __future__ import annotations

import argparse
import os


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="efferhub")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="Start the dashboard and bot listeners")
    args = parser.parse_args(argv)

    if args.command == "serve":
        serve()


def serve() -> None:
    import uvicorn
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    host = os.environ.get("EFFERHUB_HOST", "127.0.0.1")
    port = int(os.environ.get("EFFERHUB_PORT", "8000"))
    uvicorn.run("efferhub.main:app", host=host, port=port)
