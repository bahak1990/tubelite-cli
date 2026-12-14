# TubeLite CLI

Lightweight, privacy-first YouTube RSS feed tracker, metadata parser, and distraction-free local launcher.

TubeLite lets you follow YouTube channels without an account, algorithmic recommendations, or tracking cookies by reading standard YouTube Atom/RSS feeds directly from the terminal.

## Features

- **Zero-API-Key Channel Tracking**: Fetch latest uploads from any YouTube channel via public Atom feeds.
- **Distraction-Free Playback**: Generate clean `youtube-nocookie.com` embed links or open videos directly in your local player.
- **Structured Export**: Export channel feeds to JSON or Markdown reading lists.
- **Zero External Dependencies**: Built purely on the Python 3 standard library.

## Installation

```bash
git clone https://github.com/bahak1990/tubelite-cli.git
cd tubelite-cli
pip install -e .
```

## Quick Start

```bash
# Fetch the 5 latest videos from a YouTube channel ID
python -m tubelite fetch UC_x5XG1OV2P6uZZ5FSM9Ttw --limit 5

# Export feed as Markdown
python -m tubelite fetch UC_x5XG1OV2P6uZZ5FSM9Ttw --format markdown > feed.md
```

## Roadmap

- [ ] Local HTML5 distraction-free web viewer (`tubelite serve`)
- [ ] OPML import/export for subscription lists
- [ ] Subtitle/transcript extraction and local search index
- [ ] Automated CI release pipeline

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Security

Please see [SECURITY.md](SECURITY.md) for reporting vulnerabilities.

## License

MIT License — see [LICENSE](LICENSE) for details.
