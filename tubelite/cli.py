"""Command-line interface for TubeLite."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from .rss import VideoEntry, fetch_channel_feed


def format_markdown(entries: list[VideoEntry]) -> str:
    lines = ["# TubeLite Feed", ""]
    for item in entries:
        lines.append(f"- [{item.title}]({item.embed_url or item.url}) ({item.published})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tubelite", description="Privacy-first YouTube RSS tracker")
    sub = parser.add_subparsers(dest="command", required=True)

    fetch_p = sub.add_parser("fetch", help="Fetch latest videos from a YouTube channel ID")
    fetch_p.add_argument("channel_id", help="YouTube channel ID (e.g. UC_x5XG1OV2P6uZZ5FSM9Ttw)")
    fetch_p.add_argument("--limit", type=int, default=5, help="Max entries to return")
    fetch_p.add_argument("--format", choices=["json", "markdown"], default="json")

    args = parser.parse_args(argv)
    if args.command == "fetch":
        entries = fetch_channel_feed(args.channel_id, limit=args.limit)
        if args.format == "markdown":
            print(format_markdown(entries))
        else:
            print(json.dumps([asdict(e) for e in entries], indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
