"""Curated AI channels, user subscriptions, and lightweight topic classification."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

GITHUB_RE = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
CHANNEL_ID_META_RE = re.compile(r'itemprop="channelId"\s+content="(UC[A-Za-z0-9_-]{20,})"')
CHANNEL_TITLE_RE = re.compile(r"<title>(.*?)\s*-\s*YouTube</title>", re.IGNORECASE)


@dataclass
class ChannelSource:
    id: str
    name: str
    initials: str
    category: str
    subs: str = "AI Creator"
    subscribed: bool = True
    lang_pref: str = "global"


DEFAULT_CHANNELS: list[ChannelSource] = [
    ChannelSource("UCXUPKJO5MZQN11PqgIvyuvQ", "Andrej Karpathy", "AK", "academic", "940K subscribers", False),
    ChannelSource("UCYO_jab_esuFRV4b17AJtAw", "3Blue1Brown", "3B", "academic", "6.8M subscribers", False),
    ChannelSource("UCrDwWp7EBBv4NwvScIpBDOA", "Anthropic", "AN", "models", "610K subscribers", False),
    ChannelSource("UCHlNU7kIZhRgSbhHvFoy72w", "Hugging Face", "HF", "github", "520K subscribers", False),
    ChannelSource("UCZHmQk67mSJgfCCTn7xBfew", "Yannic Kilcher", "YK", "academic", "310K subscribers", False),
    ChannelSource("UCbfYPyITQ-7l4upoX8nvctg", "Two Minute Papers", "2M", "experiments", "1.6M subscribers", False),
    ChannelSource("UCsBjURrPoezykLs9EqgamOA", "Fireship", "FS", "experiments", "3.4M subscribers", False),
    ChannelSource("UCawZsQWqfGSbCI5yjkdVkTA", "Matthew Berman", "MB", "models", "420K subscribers", False),
    ChannelSource("UCNJ1Ymd5yFuUPtn21xtRbbw", "AI Explained", "AE", "models", "380K subscribers", False),
    ChannelSource("UC-2YHgc363EdcusLIBbgxzg", "bycloud", "BC", "experiments", "290K subscribers", False),
]


def get_config_path() -> Path:
    cfg_dir = Path.home() / ".tubework"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir / "subscriptions.json"


def load_channels() -> list[ChannelSource]:
    path = get_config_path()
    if not path.exists():
        save_channels(DEFAULT_CHANNELS)
        return [ChannelSource(**asdict(c)) for c in DEFAULT_CHANNELS]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        loaded = [ChannelSource(**item) for item in raw]
        existing_ids = {c.id for c in loaded}
        updated = False
        for c in DEFAULT_CHANNELS:
            if c.id not in existing_ids:
                loaded.append(ChannelSource(**asdict(c)))
                updated = True
        if updated:
            save_channels(loaded)
        return loaded
    except Exception:
        return [ChannelSource(**asdict(c)) for c in DEFAULT_CHANNELS]


def save_channels(channels: list[ChannelSource]) -> None:
    path = get_config_path()
    path.write_text(json.dumps([asdict(c) for c in channels], indent=2), encoding="utf-8")


def resolve_channel_input(query: str, timeout: int = 8) -> ChannelSource:
    clean = query.strip()
    if not clean:
        raise ValueError("Channel handle or ID cannot be empty")
    if clean.startswith("UC") and len(clean) >= 20 and " " not in clean:
        return ChannelSource(id=clean, name=clean[:12], initials=clean[2:4].upper(), category="models", subs="Tracked channel", subscribed=True)

    handle = clean if clean.startswith("@") else f"@{clean.replace(' ', '')}"
    url = f"https://www.youtube.com/{handle}"
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    m_id = CHANNEL_ID_META_RE.search(html)
    if not m_id:
        raise ValueError(f"Could not resolve channel ID for {clean}")
    cid = m_id.group(1)
    m_title = CHANNEL_TITLE_RE.search(html)
    name = m_title.group(1).strip() if m_title else clean.lstrip("@")
    initials = "".join(w[0] for w in name.split()[:2]).upper() or name[:2].upper()
    return ChannelSource(id=cid, name=name, initials=initials, category="models", subs="Subscribed channel", subscribed=True)


def extract_github_repo(text: str) -> str:
    m = GITHUB_RE.search(text or "")
    if not m:
        return ""
    return m.group(1).rstrip(".,)/")


def classify_tags(title: str, description: str, base_category: str = "models") -> tuple[str, list[str]]:
    hay = f"{title} {description}".lower()
    tags: set[str] = {base_category}
    if any(k in hay for k in ("gpt", "claude", "gemini", "llama", "qwen", "deepseek", "model", "reasoning", "weights", "benchmark")):
        tags.add("models")
    if "github.com" in hay or any(k in hay for k in ("open source", "open-source", "repo", "cli", "weights", "gguf", "pytorch", "code", "mcp")):
        tags.add("github")
    if any(k in hay for k in ("lecture", "explained", "paper", "math", "transformer", "attention", "course", "stanford", "arxiv")):
        tags.add("academic")
    if any(k in hay for k in ("experiment", "demo", "agent", "mcp", "workflow", "trick", "live", "exclusive", "build", "local")):
        tags.add("experiments")
    if any(k in hay for k in ("reddit", "localllama", "hacker news", "forum", "thread")):
        tags.add("forums")

    primary = base_category
    if "github" in tags and "github.com" in hay:
        primary = "github"
    elif "academic" in tags and base_category == "academic":
        primary = "academic"
    elif "experiments" in tags:
        primary = "experiments"
    return primary, sorted(tags)


def score_video_signal(title: str, description: str, repo: str = "", base_category: str = "models") -> int:
    hay = f"{title} {description}".lower()
    score = 40
    if repo:
        score += 35
    if any(k in hay for k in ("agent", "workflow", "mcp", "from scratch", "open-source", "open source", "benchmark", "architecture")):
        score += 20
    if any(k in hay for k in ("claude", "qwen", "deepseek", "llama", "gemini", "gpt", "pytorch", "gguf", "local")):
        score += 15
    if base_category in ("academic", "github"):
        score += 10
    if "#shorts" in hay:
        score -= 45
    return score
