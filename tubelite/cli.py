"""Command-line interface for TubeWork / TubeLite."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from .rss import VideoEntry, fetch_channel_feed
from .server import run_server


def format_markdown(entries: list[VideoEntry]) -> str:
    lines = ["# TubeWork Feed", ""]
    for item in entries:
        lines.append(f"- [{item.title}]({item.embed_url or item.url}) ({item.published})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tubework", description="Privacy-first AI YouTube feed & local viewer")
    sub = parser.add_subparsers(dest="command", required=True)

    fetch_p = sub.add_parser("fetch", help="Fetch latest videos from a YouTube channel ID")
    fetch_p.add_argument("channel_id", help="YouTube channel ID (e.g. UC_x5XG1OV2P6uZZ5FSM9Ttw)")
    fetch_p.add_argument("--limit", type=int, default=5, help="Max entries to return")
    fetch_p.add_argument("--format", choices=["json", "markdown"], default="json")

    serve_p = sub.add_parser("serve", help="Launch the local TubeWork web interface")
    serve_p.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=8765, help="Port number (default: 8765)")
    serve_p.add_argument("--no-browser", action="store_true", help="Do not auto-open the browser")

    args = parser.parse_args(argv)
    if args.command == "fetch":
        entries = fetch_channel_feed(args.channel_id, limit=args.limit)
        if args.format == "markdown":
            print(format_markdown(entries))
        else:
            print(json.dumps([asdict(e) for e in entries], indent=2))
        return 0

    if args.command == "serve":
        run_server(host=args.host, port=args.port, open_browser=not args.no_browser)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
