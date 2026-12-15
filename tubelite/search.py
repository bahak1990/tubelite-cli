"""Real-time YouTube search, video metadata extraction, and AI topic discovery without API keys."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from .sources import classify_tags, score_video_signal

_SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}
_VIDEO_META_CACHE: dict[str, tuple[float, dict]] = {}
SEARCH_CACHE_TTL = 600
VIDEO_META_CACHE_TTL = 1800

DISCOVERY_QUERIES: list[str] = [
    "AI agents open source github tutorial",
    "Claude Code MCP server workflow",
    "Local LLM Ollama DeepSeek Qwen",
    "best open source AI tools github",
    "machine learning paper explained",
    "AI coding workflow cursor windsurf",
]

YT_INITIAL_DATA_RE = re.compile(r"var ytInitialData\s*=\s*(\{.*?\});</script>", re.DOTALL)
YT_INITIAL_DATA_ALT_RE = re.compile(r'window\["ytInitialData"\]\s*=\s*(\{.*?\});', re.DOTALL)
YT_PLAYER_RESP_RE = re.compile(r"var ytInitialPlayerResponse\s*=\s*(\{.*?\});</script>", re.DOTALL)
URL_RE = re.compile(r"https?://[^\s<>\"')\]}]+")


def _fetch_html(url: str, timeout: int = 8) -> str:
    req = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_duration_sec(dur_text: str) -> int:
    parts = [p for p in (dur_text or "").strip().split(":") if p.isdigit()]
    if not parts:
        return 900
    nums = [int(p) for p in parts]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    return nums[0]


def _extract_runs_text(obj: dict | None) -> str:
    if not isinstance(obj, dict):
        return ""
    if "simpleText" in obj:
        return str(obj["simpleText"])
    runs = obj.get("runs") or []
    return "".join(str(r.get("text", "")) for r in runs if isinstance(r, dict))


def _walk_video_renderers(node, out: list[dict]) -> None:
    if isinstance(node, dict):
        if "videoRenderer" in node and isinstance(node["videoRenderer"], dict):
            out.append(node["videoRenderer"])
            return
        for val in node.values():
            _walk_video_renderers(val, out)
    elif isinstance(node, list):
        for item in node:
            _walk_video_renderers(item, out)


def _format_views_count(raw_count: str | int | None) -> str:
    if raw_count is None:
        return ""
    try:
        n = int(str(raw_count).replace(",", "").strip())
    except ValueError:
        return str(raw_count).strip()
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M views".replace(".0M", "M")
    if n >= 1_000:
        return f"{n / 1_000:.1f}K views".replace(".0K", "K")
    return f"{n} views"


def extract_links_from_text(text: str, max_links: int = 12) -> list[dict]:
    links: list[dict] = []
    seen: set[str] = set()
    for raw in URL_RE.findall(text or ""):
        clean = raw.rstrip(".,;:!?")
        if clean in seen or "youtube.com/redirect" in clean:
            continue
        seen.add(clean)
        label = re.sub(r"^https?://(www\.)?", "", clean)
        if len(label) > 54:
            label = label[:51] + "..."
        links.append({"url": clean, "label": label})
        if len(links) >= max_links:
            break
    return links


def fetch_video_details(video_id: str, use_cache: bool = True) -> dict:
    clean_id = (video_id or "").strip()
    if not clean_id:
        return {}
    now = time.monotonic()
    if use_cache and clean_id in _VIDEO_META_CACHE:
        ts, cached = _VIDEO_META_CACHE[clean_id]
        if now - ts < VIDEO_META_CACHE_TTL:
            return cached

    url = f"https://www.youtube.com/watch?v={clean_id}"
    try:
        raw_html = _fetch_html(url, timeout=7)
    except Exception:
        return {}

    info: dict = {"video_id": clean_id}
    pm = YT_PLAYER_RESP_RE.search(raw_html)
    if pm:
        try:
            pdata = json.loads(pm.group(1))
            vd = pdata.get("videoDetails") or {}
            if vd.get("shortDescription"):
                info["desc"] = str(vd["shortDescription"]).strip()
            if vd.get("viewCount"):
                info["views"] = _format_views_count(vd["viewCount"])
            if vd.get("author"):
                info["channelName"] = str(vd["author"]).strip()
            micro = (pdata.get("microformat") or {}).get("playerMicroformatRenderer") or {}
            if micro.get("publishDate"):
                info["age"] = str(micro["publishDate"])[:10]
        except Exception:
            pass

    dm = YT_INITIAL_DATA_RE.search(raw_html) or YT_INITIAL_DATA_ALT_RE.search(raw_html)
    if dm:
        try:
            raw_json = dm.group(1)
            sub_m = re.search(r'"subscriberCountText":\{"simpleText":"([^"]+)"', raw_json)
            if sub_m:
                info["subs"] = sub_m.group(1)
            rel_m = re.search(r'"relativeDateText":\{"simpleText":"([^"]+)"', raw_json)
            if rel_m:
                info["age"] = rel_m.group(1)
            view_m = re.search(r'"shortViewCount":\{"simpleText":"([^"]+)"', raw_json)
            if view_m and not info.get("views"):
                info["views"] = view_m.group(1)
        except Exception:
            pass

    if info.get("desc"):
        info["links"] = extract_links_from_text(info["desc"])
    else:
        info["links"] = []

    if info:
        _VIDEO_META_CACHE[clean_id] = (now, info)
    return info


def parse_youtube_search_html(raw_html: str, max_results: int = 20) -> list[dict]:
    m = YT_INITIAL_DATA_RE.search(raw_html) or YT_INITIAL_DATA_ALT_RE.search(raw_html)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []

    renderers: list[dict] = []
    _walk_video_renderers(data, renderers)

    results: list[dict] = []
    seen: set[str] = set()
    for vr in renderers:
        vid = str(vr.get("videoId") or "").strip()
        if len(vid) != 11 or vid in seen:
            continue

        title = _extract_runs_text(vr.get("title")).strip()
        if not title or "#shorts" in title.lower():
            continue

        dur_text = _extract_runs_text(vr.get("lengthText")).strip() or "HD"
        total_sec = _parse_duration_sec(dur_text)
        if dur_text != "HD" and total_sec < 55:
            continue

        owner_runs = (vr.get("ownerText") or vr.get("longBylineText") or {}).get("runs") or []
        channel_name = "".join(str(r.get("text", "")) for r in owner_runs if isinstance(r, dict)).strip() or "Creator"
        channel_id = ""
        if owner_runs and isinstance(owner_runs[0], dict):
            nav = owner_runs[0].get("navigationEndpoint") or {}
            channel_id = str((nav.get("browseEndpoint") or {}).get("browseId") or "").strip()
        if not channel_id:
            channel_id = "yt_" + re.sub(r"[^a-z0-9]", "", channel_name.lower())[:14]

        views = _extract_runs_text(vr.get("shortViewCountText") or vr.get("viewCountText")).strip() or "YouTube"
        age = _extract_runs_text(vr.get("publishedTimeText")).strip() or "Recent"

        snippets = vr.get("detailedMetadataSnippets") or []
        desc = ""
        if snippets and isinstance(snippets[0], dict):
            desc = _extract_runs_text(snippets[0].get("snippetText")).strip()
        if not desc:
            desc = title

        primary, tags = classify_tags(title, desc, "models")
        sig = score_video_signal(title, desc, base_category=primary)
        badge = "GitHub" if "github" in tags else ("Academic" if primary == "academic" else ("Trending" if sig >= 65 else ""))

        seen.add(vid)
        results.append(
            {
                "id": vid,
                "video_id": vid,
                "title": title,
                "channelId": channel_id,
                "channelName": channel_name,
                "views": views,
                "age": age,
                "duration": dur_text,
                "totalSec": total_sec,
                "category": primary,
                "tags": tags,
                "badge": badge,
                "likes": None,
                "signal": sig,
                "repo": "",
                "post": "",
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                "embedUrl": f"https://www.youtube.com/embed/{vid}",
                "url": f"https://www.youtube.com/watch?v={vid}",
                "desc": desc,
            }
        )
        if len(results) >= max_results:
            break

    return results


def search_youtube(query: str, max_results: int = 20, use_cache: bool = True) -> list[dict]:
    clean = query.strip()
    if not clean:
        return []
    key = clean.lower()
    now = time.monotonic()
    if use_cache and key in _SEARCH_CACHE:
        ts, cached = _SEARCH_CACHE[key]
        if now - ts < SEARCH_CACHE_TTL:
            return cached[:max_results]

    url = f"https://www.youtube.com/results?search_query={quote_plus(clean)}&sp=EgIQAQ%253D%253D"
    try:
        raw_html = _fetch_html(url, timeout=8)
        items = parse_youtube_search_html(raw_html, max_results=max_results)
        if items:
            _SEARCH_CACHE[key] = (now, items)
        return items
    except Exception:
        return []


def discover_ai_videos(seed: int = 0, per_query: int = 8) -> list[dict]:
    """Pull fresh, varied AI/GitHub videos from rotating discovery queries."""
    if not DISCOVERY_QUERIES:
        return []
    q1 = DISCOVERY_QUERIES[seed % len(DISCOVERY_QUERIES)]
    q2 = DISCOVERY_QUERIES[(seed + 1) % len(DISCOVERY_QUERIES)]
    combined: list[dict] = []
    seen: set[str] = set()
    for q in (q1, q2):
        for item in search_youtube(q, max_results=per_query, use_cache=(seed == 0)):
            if item["video_id"] not in seen:
                seen.add(item["video_id"])
                combined.append(item)
    return combined
