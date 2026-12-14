"""Auto-discovery trend hunter scanning Hacker News and Reddit for high-signal AI videos & repos."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
import time
from urllib.request import Request, urlopen

YT_ID_RE = re.compile(
    r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([A-Za-z0-9_-]{11})"
)
GITHUB_RE = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")

_TREND_CACHE: tuple[float, list[dict]] | None = None
TREND_TTL_SECONDS = 900

MIN_HN_POINTS = 25
MIN_REDDIT_SCORE = 40


@dataclass(frozen=True)
class TrendItem:
    video_id: str
    title: str
    channel_name: str
    url: str
    embed_url: str
    post_source: str
    repo: str
    score: int


def _fetch_json(url: str, timeout: int = 7) -> dict:
    req = Request(url, headers={"User-Agent": "TubeWork/0.3.0 (AI-Community-Feed)"})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _scan_hacker_news() -> list[dict]:
    items: list[dict] = []
    try:
        data = _fetch_json(
            "https://hn.algolia.com/api/v1/search_by_date?query=AI+LLM+agent+github&tags=story&numericFilters=points>=25&hitsPerPage=30"
        )
        for hit in data.get("hits", []):
            url = hit.get("url") or ""
            m = YT_ID_RE.search(url)
            if not m:
                continue
            points = int(hit.get("points") or 0)
            if points < MIN_HN_POINTS:
                continue
            vid = m.group(1)
            title = (hit.get("title") or "").strip()
            items.append(
                {
                    "id": f"hn_{vid}",
                    "video_id": vid,
                    "title": title,
                    "channel_id": "discover_hn",
                    "channel_name": hit.get("author") or "HN Discovery",
                    "published": hit.get("created_at") or "",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "embed_url": f"https://www.youtube-nocookie.com/embed/{vid}",
                    "category": "experiments",
                    "tags": ["trending", "forums", "experiments"],
                    "badge": f"HN · {points} pts",
                    "repo": "",
                    "post": f"Hacker News · {points} pts",
                    "desc": f"Discovered via Hacker News ({points} points): {title}",
                    "score": points,
                }
            )
    except Exception:
        pass
    return items


def _scan_reddit(subreddit: str) -> list[dict]:
    items: list[dict] = []
    try:
        data = _fetch_json(f"https://www.reddit.com/r/{subreddit}/hot.json?limit=25")
        for child in data.get("data", {}).get("children", []):
            p = child.get("data", {})
            score = int(p.get("score") or 0)
            if score < MIN_REDDIT_SCORE:
                continue
            url = p.get("url") or ""
            selftext = p.get("selftext") or ""
            m = YT_ID_RE.search(url) or YT_ID_RE.search(selftext)
            if not m:
                continue
            vid = m.group(1)
            title = (p.get("title") or "").strip()
            gh = GITHUB_RE.search(f"{url} {selftext}")
            repo = gh.group(1).rstrip(".,)/") if gh else ""
            tags = ["trending", "forums", "models"]
            if repo:
                tags.append("github")
            items.append(
                {
                    "id": f"rd_{vid}",
                    "video_id": vid,
                    "title": title,
                    "channel_id": "discover_reddit",
                    "channel_name": f"r/{subreddit}",
                    "published": "",
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "embed_url": f"https://www.youtube-nocookie.com/embed/{vid}",
                    "category": "forums",
                    "tags": tags,
                    "badge": f"r/{subreddit} · {score}",
                    "repo": repo,
                    "post": f"r/{subreddit} · {score} upvotes",
                    "desc": (selftext[:240] or f"Trending on r/{subreddit} ({score} upvotes)."),
                    "score": score,
                }
            )
    except Exception:
        pass
    return items


def discover_trending_videos(use_cache: bool = True) -> list[dict]:
    global _TREND_CACHE
    now = time.monotonic()
    if use_cache and _TREND_CACHE is not None:
        ts, cached = _TREND_CACHE
        if now - ts < TREND_TTL_SECONDS:
            return cached

    discovered: list[dict] = []
    discovered.extend(_scan_hacker_news())
    discovered.extend(_scan_reddit("LocalLLaMA"))
    discovered.extend(_scan_reddit("MachineLearning"))

    seen_vids: set[str] = set()
    unique: list[dict] = []
    for item in sorted(discovered, key=lambda x: x.get("score", 0), reverse=True):
        vid = item["video_id"]
        if vid not in seen_vids:
            seen_vids.add(vid)
            unique.append(item)

    _TREND_CACHE = (now, unique)
    return unique
