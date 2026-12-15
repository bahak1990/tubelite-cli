"""Lightweight local HTTP server for TubeWork with instant stale-while-revalidate caching."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs, urlparse
import webbrowser

from .captions import fetch_video_captions
from .rss import fetch_multiple_feeds
from .search import discover_ai_videos, fetch_video_details, search_youtube
from .sources import (
    classify_tags,
    extract_github_repo,
    get_config_path,
    load_channels,
    resolve_channel_input,
    save_channels,
    score_video_signal,
)
from .trends import discover_trending_videos

WEB_INDEX = Path(__file__).resolve().parent / "web" / "index.html"
FEED_CACHE_STALE_SECONDS = 300
_FEED_LOCK = threading.Lock()
_MEMORY_FEED: tuple[float, dict] | None = None
_REFRESHING = False


def _relative_age(iso_str: str) -> str:
    if not iso_str:
        return "Recent"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        days = max(0, (datetime.now(timezone.utc) - dt).days)
        if days == 0:
            return "Today"
        if days == 1:
            return "1 day ago"
        if days < 7:
            return f"{days} days ago"
        if days < 30:
            w = days // 7
            return f"{w} week ago" if w == 1 else f"{w} weeks ago"
        if days < 365:
            m = days // 30
            return f"{m} month ago" if m == 1 else f"{m} months ago"
        y = days // 365
        return f"{y} year ago" if y == 1 else f"{y} years ago"
    except Exception:
        return iso_str[:10]


def _get_feed_cache_path() -> Path:
    return get_config_path().parent / "feed_cache.json"


def _load_disk_feed() -> tuple[float, dict] | None:
    p = _get_feed_cache_path()
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "videos" in raw and "channels" in raw:
            return (float(raw.get("_cached_at", 0.0)), raw)
    except Exception:
        pass
    return None


def _save_disk_feed(payload: dict) -> None:
    try:
        p = _get_feed_cache_path()
        data = dict(payload)
        data["_cached_at"] = time.time()
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def build_feed_payload(use_cache: bool = True, seed: int = 0) -> dict:
    global _MEMORY_FEED
    channels = load_channels()
    channel_map = {c.id: c for c in channels}
    subscribed_ids = [c.id for c in channels if c.subscribed] or [c.id for c in channels[:6]]

    rss_entries = fetch_multiple_feeds(
        subscribed_ids,
        limit_per_channel=8,
        max_workers=6,
        use_cache=use_cache,
    )
    videos: list[dict] = []
    seen_ids: set[str] = set()

    for idx, entry in enumerate(rss_entries):
        if not entry.video_id or entry.video_id in seen_ids:
            continue
        if "#shorts" in (entry.title or "").lower():
            continue
        seen_ids.add(entry.video_id)
        ch = channel_map.get(entry.channel_id)
        base_cat = ch.category if ch else "models"
        primary, tags = classify_tags(entry.title, entry.description, base_cat)
        repo = extract_github_repo(entry.description)
        sig = score_video_signal(entry.title, entry.description, repo=repo, base_category=base_cat)
        if sig >= 65 and "trending" not in tags:
            tags.append("trending")
        badge = "GitHub" if repo else ("Academic" if primary == "academic" else ("Trending" if "trending" in tags else ""))
        videos.append(
            {
                "id": entry.video_id,
                "video_id": entry.video_id,
                "title": entry.title,
                "channelId": entry.channel_id or "unknown",
                "channelName": entry.channel_name or (ch.name if ch else "Creator"),
                "views": "New" if idx < 5 else "YouTube",
                "age": _relative_age(entry.published),
                "publishedAt": entry.published[:10] if entry.published else "",
                "duration": "HD",
                "totalSec": 900,
                "category": primary,
                "tags": tags,
                "badge": badge,
                "likes": None,
                "signal": sig,
                "repo": repo or "",
                "post": "",
                "thumbnail": entry.thumbnail,
                "embedUrl": entry.embed_url,
                "url": entry.url,
                "desc": entry.description or entry.title,
            }
        )

    for item in discover_trending_videos(use_cache=use_cache):
        vid = item["video_id"]
        if vid in seen_ids:
            continue
        score = int(item.get("score", 0))
        seen_ids.add(vid)
        videos.append(
            {
                "id": vid,
                "video_id": vid,
                "title": item["title"],
                "channelId": item["channel_id"],
                "channelName": item["channel_name"],
                "views": f"{score} pts",
                "age": "Trending",
                "duration": "HD",
                "totalSec": 900,
                "category": item["category"],
                "tags": item["tags"],
                "badge": item["badge"],
                "likes": score,
                "signal": 80 + min(score, 200) // 10,
                "repo": item.get("repo", ""),
                "post": item.get("post", ""),
                "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                "embedUrl": item["embed_url"],
                "url": item["url"],
                "desc": item["desc"],
            }
        )

    for item in discover_ai_videos(seed=seed, per_query=8):
        vid = item["video_id"]
        if vid in seen_ids:
            continue
        seen_ids.add(vid)
        if seed > 0:
            item = dict(item)
            item["signal"] = item.get("signal", 60) + 15
        videos.append(item)

    videos.sort(key=lambda x: (x.get("signal", 0), x.get("publishedAt", x.get("age", ""))), reverse=True)
    if seed > 0 and len(videos) > 12:
        shift = (seed * 4) % min(len(videos), 24)
        videos = videos[shift:] + videos[:shift]

    payload = {
        "channels": [asdict(c) for c in channels],
        "videos": videos,
    }
    with _FEED_LOCK:
        _MEMORY_FEED = (time.time(), payload)
    _save_disk_feed(payload)
    return payload


def _trigger_background_refresh() -> None:
    global _REFRESHING
    with _FEED_LOCK:
        if _REFRESHING:
            return
        _REFRESHING = True

    def _worker() -> None:
        global _REFRESHING
        try:
            build_feed_payload(use_cache=False)
        except Exception:
            pass
        finally:
            with _FEED_LOCK:
                _REFRESHING = False

    threading.Thread(target=_worker, daemon=True).start()


def get_fast_feed_payload(force_refresh: bool = False, seed: int = 0) -> dict:
    global _MEMORY_FEED
    if force_refresh:
        return build_feed_payload(use_cache=False, seed=seed)

    now = time.time()
    with _FEED_LOCK:
        mem = _MEMORY_FEED

    if mem is None:
        disk = _load_disk_feed()
        if disk is not None:
            with _FEED_LOCK:
                _MEMORY_FEED = disk
            mem = disk

    if mem is not None:
        ts, payload = mem
        channels = load_channels()
        payload = {
            "channels": [asdict(c) for c in channels],
            "videos": payload.get("videos", []),
        }
        if now - ts > FEED_CACHE_STALE_SECONDS:
            _trigger_background_refresh()
        return payload

    return build_feed_payload(use_cache=True)


class TubeWorkHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, payload: dict | list, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, html_bytes: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html_bytes)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(html_bytes)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            if WEB_INDEX.exists():
                self._send_html(WEB_INDEX.read_bytes())
            else:
                self._send_json({"error": "UI file not found"}, status=404)
            return

        if parsed.path == "/api/health":
            self._send_json({"status": "ok", "version": "0.5.0"})
            return

        if parsed.path == "/api/feed":
            qs = parse_qs(parsed.query)
            force = qs.get("refresh", ["0"])[0] == "1"
            try:
                seed = int(qs.get("seed", ["0"])[0] or "0")
            except ValueError:
                seed = 0
            self._send_json(get_fast_feed_payload(force_refresh=force, seed=seed))
            return

        if parsed.path == "/api/video":
            qs = parse_qs(parsed.query)
            vid = (qs.get("video_id", [""])[0] or "").strip()
            if not vid:
                self._send_json({"error": "video_id is required"}, status=400)
                return
            self._send_json(fetch_video_details(vid))
            return

        if parsed.path == "/api/search":
            qs = parse_qs(parsed.query)
            q = (qs.get("q", [""])[0] or "").strip()
            if not q:
                self._send_json({"query": "", "videos": []})
                return
            yt_results = search_youtube(q, max_results=20)
            q_low = q.lower()
            feed_data = get_fast_feed_payload(force_refresh=False)
            seen_vids = {v["video_id"] for v in yt_results}
            local_matches = [
                v for v in feed_data.get("videos", [])
                if v.get("video_id") not in seen_vids
                and (q_low in (v.get("title") or "").lower() or q_low in (v.get("channelName") or "").lower())
            ]
            merged = (local_matches[:6] + yt_results)[:24]
            self._send_json({"query": q, "videos": merged})
            return

        if parsed.path == "/api/captions":
            qs = parse_qs(parsed.query)
            vid = (qs.get("video_id", [""])[0] or "").strip()
            target = (qs.get("lang", ["ar"])[0] or "ar").strip()
            fallback = (qs.get("q", [""])[0] or "").strip()
            if not vid:
                self._send_json({"error": "video_id is required"}, status=400)
                return
            cues = fetch_video_captions(vid, target_lang=target, fallback_text=fallback)
            self._send_json({"video_id": vid, "cues": cues})
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
        try:
            data = json.loads(body)
        except Exception:
            self._send_json({"error": "Invalid JSON"}, status=400)
            return

        if parsed.path == "/api/subscriptions":
            action = data.get("action")
            channels = load_channels()
            if action == "toggle":
                cid = (data.get("channel_id") or "").strip()
                for c in channels:
                    if c.id == cid:
                        c.subscribed = not c.subscribed
                        save_channels(channels)
                        self._send_json({"channel": asdict(c), "channels": [asdict(x) for x in channels]})
                        return
                self._send_json({"error": "Channel not found"}, status=404)
                return

            if action == "lang":
                cid = (data.get("channel_id") or "").strip()
                lang_pref = (data.get("lang_pref") or "global").strip()
                for c in channels:
                    if c.id == cid:
                        c.lang_pref = lang_pref
                        save_channels(channels)
                        self._send_json({"channel": asdict(c)})
                        return
                self._send_json({"error": "Channel not found"}, status=404)
                return

            if action == "add":
                query = (data.get("query") or "").strip()
                try:
                    new_ch = resolve_channel_input(query)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return
                if any(c.id == new_ch.id for c in channels):
                    self._send_json({"error": "Channel already tracked", "channel": asdict(new_ch)}, status=409)
                    return
                channels.append(new_ch)
                save_channels(channels)
                _trigger_background_refresh()
                self._send_json({"channel": asdict(new_ch), "channels": [asdict(x) for x in channels]})
                return

        self._send_json({"error": "Not found"}, status=404)


def create_server(host: str = "127.0.0.1", port: int = 8765) -> tuple[ThreadingHTTPServer, int]:
    server = None
    actual_port = port
    for candidate in range(port, port + 15):
        try:
            server = ThreadingHTTPServer((host, candidate), TubeWorkHandler)
            actual_port = candidate
            break
        except OSError:
            continue
    if server is None:
        server = ThreadingHTTPServer((host, 0), TubeWorkHandler)
        actual_port = server.server_address[1]
    return server, actual_port


def run_server(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    _trigger_background_refresh()
    server, actual_port = create_server(host=host, port=port)
    url = f"http://{host}:{actual_port}"
    print(f"TubeWork v0.5.0 running at {url} (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
