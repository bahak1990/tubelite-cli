"""Real-time YouTube search, video metadata extraction, and AI topic discovery without API keys."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from .sources import classify_tags, score_video_signal

_SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}
_VIDEO_META_CACHE: dict[str, tuple[float, dict]] = {}
SEARCH_CACHE_TTL = 600
VIDEO_META_CACHE_TTL = 1800

DISCOVERY_QUERIES: list[str] = [
    "practical AI workflows tutorial automate real tasks",
    "how to use AI agents for real work hands on demo",
    "ChatGPT Claude Gemini practical use cases tutorial",
    "AI tools workflow productivity real examples tutorial",
    "build an AI app with a new model step by step",
    "local LLM Ollama automate tasks tutorial",
    "Claude Code MCP server useful workflow demo",
    "open source AI tools real project tutorial github",
    "AI image video voice tools creative workflow tutorial",
    "AI coding agent build real project Cursor Windsurf",
    "AI research assistant workflow summarize documents tutorial",
    "innovative ways to use generative AI practical examples",
    "RAG knowledge base AI assistant build tutorial",
    "compare new AI models real tasks hands on",
    "AI automation n8n agents business workflow demo",
    "small business AI use cases practical tutorial",
]

RECOMMENDATION_QUERIES: list[str] = [
    "AI tools practical use cases workflow tutorial",
    "AI agent automate real task demo tutorial",
    "build useful project with AI model step by step",
    "ChatGPT Claude Gemini tips real workflow",
    "innovative generative AI applications hands on",
    "open source AI tool tutorial real project",
    "AI automation workflow n8n MCP practical demo",
    "local AI models practical setup and use",
    "AI coding assistant real project walkthrough",
    "AI for research learning productivity workflow",
    "AI image video audio creation workflow tutorial",
    "new AI model practical benchmark use cases",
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


VIEW_DISCOVERY_QUERIES: dict[str, list[str]] = {
    "trending": [
        "AI news breakthrough this week",
        "new AI tool viral demo",
        "artificial intelligence coding trending",
        "OpenAI Anthropic Google DeepMind news",
        "biggest AI updates software engineering",
        "AI agent breakthrough demo",
    ],
    "github": [
        "github open source AI repository demo",
        "new github AI agent project",
        "open source developer tool github",
        "top trending github repositories AI",
        "self hosted open source AI github",
        "python typescript github AI project",
    ],
    "models": [
        "new LLM model release benchmark",
        "open weights AI model DeepSeek Qwen Claude",
        "new AI model update review",
        "local LLM Ollama Llama Qwen benchmark",
        "reasoning model comparison GPT Claude Gemini",
        "multimodal vision voice AI model",
    ],
    "academic": [
        "AI research paper explained",
        "machine learning lecture deep dive",
        "neural network architecture paper",
        "reinforcement learning LLM paper",
        "attention transformer scaling laws lecture",
        "Stanford MIT AI deep learning lecture",
    ],
    "experiments": [
        "built with AI agent coding demo",
        "Claude Code Cursor Windsurf workflow",
        "MCP server AI experiment",
        "autonomous coding agent real project",
        "AI app prototype demo build",
        "voice AI robotics agent experiment",
    ],
    "posts": [
        "AI developer engineering blog breakdown",
        "software engineering AI architecture post",
        "developer workflow deep dive AI",
        "production LLM engineering lessons",
        "system design AI developer post",
        "backend frontend AI coding workflow",
    ],
    "forums": [
        "Reddit LocalLLaMA AI discussion",
        "Hacker News AI developer discussion",
        "open source AI community best tools",
        "developer community debate AI coding",
        "self hosted AI hardware forum discussion",
        "tech forum AI benchmark review",
    ],
    "x": [
        "AI developer X twitter demo thread",
        "trending on X AI agent tool",
        "Karpathy AI developer post X twitter",
        "AI researcher viral demo X twitter",
        "indie hacker AI launch X twitter",
        "open source AI demo shared on X",
    ],
}


def search_youtube(
    query: str,
    max_results: int = 20,
    use_cache: bool = True,
    sp: str = "EgIQAQ%3D%3D",
) -> list[dict]:
    clean = query.strip()
    if not clean:
        return []
    key = f"{clean.lower()}::{sp}"
    now = time.monotonic()
    if use_cache and key in _SEARCH_CACHE:
        ts, cached = _SEARCH_CACHE[key]
        if now - ts < SEARCH_CACHE_TTL:
            return cached[:max_results]

    url = f"https://www.youtube.com/results?search_query={quote_plus(clean)}&sp={sp}"
    try:
        raw_html = _fetch_html(url, timeout=8)
        items = parse_youtube_search_html(raw_html, max_results=max_results)
        if items:
            _SEARCH_CACHE[key] = (now, items)
        return items
    except Exception:
        return []


def discover_ai_videos(seed: int = 0, per_query: int = 8) -> list[dict]:
    """Pull fresh practical AI videos from a rotating, focused query pool."""
    if not DISCOVERY_QUERIES:
        return []
    start = (seed * 2) % len(DISCOVERY_QUERIES)
    queries = [DISCOVERY_QUERIES[(start + offset) % len(DISCOVERY_QUERIES)] for offset in range(2)]
    combined: list[dict] = []
    seen: set[str] = set()
    # Fresh results first; later pages use relevance so useful tutorials stay discoverable.
    sp_filter = "EgIIAw%3D%3D" if seed < 2 else "EgIQAQ%3D%3D"
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(search_youtube, q, per_query, seed < 2, sp_filter) for q in queries]
        for future in as_completed(futures):
            try:
                for item in future.result():
                    if item["video_id"] not in seen:
                        seen.add(item["video_id"])
                        combined.append(item)
            except Exception:
                continue
    return combined


def discover_recommendation_videos(title: str, page: int = 0, per_query: int = 8) -> list[dict]:
    """Fetch a small batch of related practical AI videos when the viewer asks for more."""
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()[:90]
    start = (max(0, page) * 2) % len(RECOMMENDATION_QUERIES)
    queries = [RECOMMENDATION_QUERIES[(start + offset) % len(RECOMMENDATION_QUERIES)] for offset in range(2)]
    if clean_title and page == 0:
        queries[0] = f"{clean_title} AI tutorial practical workflow"
    sp_filter = "EgIQAQ%3D%3D" if page > 0 else "EgIIAw%3D%3D"
    combined: list[dict] = []
    seen: set[str] = set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(search_youtube, query, per_query, True, sp_filter) for query in queries]
        for future in as_completed(futures):
            try:
                for item in future.result():
                    vid = item.get("video_id")
                    if vid and vid not in seen:
                        seen.add(vid)
                        combined.append(item)
            except Exception:
                continue
    return combined


def discover_view_videos(view: str, seed: int = 0, per_query: int = 8) -> list[dict]:
    """Fetch dedicated fresh videos for a specific sidebar view (trending, github, models, etc.)."""
    queries = VIEW_DISCOVERY_QUERIES.get(view, [])
    if not queries:
        return []
    start = (seed * 3) % len(queries)
    ordered = queries[start:] + queries[:start]
    sp_filter = "EgIIAw%3D%3D" if seed < 2 else "EgIQAQ%3D%3D"
    combined: list[dict] = []
    seen: set[str] = set()
    with ThreadPoolExecutor(max_workers=min(3, len(ordered))) as pool:
        futs = [
            pool.submit(search_youtube, q, per_query, seed == 0, sp_filter)
            for q in ordered[:3]
        ]
        for fut in as_completed(futs):
            try:
                for item in fut.result():
                    vid = item["video_id"]
                    if vid in seen:
                        continue
                    seen.add(vid)
                    cloned = dict(item)
                    tags = list(cloned.get("tags") or [])
                    if view not in tags:
                        tags.append(view)
                    cloned["tags"] = tags
                    if view == "github":
                        cloned["category"] = "github"
                        cloned["badge"] = "GitHub"
                    elif view == "x":
                        cloned["category"] = "x"
                        cloned["badge"] = "X / Dev"
                    elif view == "forums":
                        cloned["category"] = "forums"
                        cloned["badge"] = "Forums"
                    elif view == "posts":
                        cloned["category"] = "posts"
                        cloned["badge"] = "Dev Post"
                    elif view == "models":
                        cloned["category"] = "models"
                        cloned["badge"] = "Model"
                    elif view == "academic":
                        cloned["category"] = "academic"
                        cloned["badge"] = "Academic"
                    elif view == "experiments":
                        cloned["category"] = "experiments"
                        cloned["badge"] = "Experiment"
                    elif view == "trending" and not cloned.get("badge"):
                        cloned["badge"] = "Trending"
                    combined.append(cloned)
            except Exception:
                pass
    return combined


def enrich_videos_metadata(videos: list[dict], max_items: int = 12) -> None:
    """Populate real view counts & dates on RSS video cards in parallel."""
    targets = [
        v for v in videos
        if v.get("video_id") and v.get("views") in ("New", "YouTube", "")
    ][:max_items]
    if not targets:
        return
    with ThreadPoolExecutor(max_workers=6) as pool:
        fut_map = {pool.submit(fetch_video_details, v["video_id"], True): v for v in targets}
        for fut in as_completed(fut_map):
            v = fut_map[fut]
            try:
                info = fut.result()
                if info.get("views"):
                    v["views"] = info["views"]
                if info.get("age") and v.get("age") in ("Recent", ""):
                    v["age"] = info["age"]
                if info.get("links") and not v.get("repo"):
                    for lnk in info["links"]:
                        u = lnk.get("url", "")
                        if "github.com/" in u:
                            v["repo"] = u.split("github.com/", 1)[1].strip("/")
                            if "github" not in (v.get("tags") or []):
                                v["tags"] = list(v.get("tags") or []) + ["github"]
                            v["badge"] = "GitHub"
                            break
            except Exception:
                pass
