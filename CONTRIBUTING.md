# Contributing to TubeLite CLI

Thank you for helping improve TubeLite CLI!

## Development Setup

```bash
git clone https://github.com/bahak1990/tubelite-cli.git
cd tubelite-cli
python -m unittest discover -s tests
```

## Guidelines

1. Keep core functionality dependency-free (Python 3.10+ standard library).
2. Add unit tests under `tests/` for any new parser or CLI behavior.
3. Open a small, focused pull request describing what changed and how to test it.
