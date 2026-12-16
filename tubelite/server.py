"""Lightweight local HTTP server for TubeWork with instant stale-while-revalidate caching."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import shutil
import uuid
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs, urlparse
import webbrowser

from .captions import fetch_video_captions
from .rss import fetch_multiple_feeds
from .search import discover_ai_videos, discover_recommendation_videos, discover_view_videos, enrich_videos_metadata, fetch_video_details, search_youtube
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
_VIEW_CACHE: dict[tuple[str, int], tuple[float, dict]] = {}
_CHANNEL_CACHE: dict[str, tuple[float, dict]] = {}
_PREWARMING = False
_VIEWS_DISK_LOADED = False


def _get_views_cache_path() -> Path:
    return get_config_path().parent / "views_cache.json"


def _load_views_disk_cache() -> None:
    global _VIEWS_DISK_LOADED
    if _VIEWS_DISK_LOADED:
        return
    _VIEWS_DISK_LOADED = True
    p_cache = _get_views_cache_path()
    if not p_cache.exists():
        return
    try:
        raw = json.loads(p_cache.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k, entry in raw.items():
                if isinstance(entry, dict) and "payload" in entry:
                    _VIEW_CACHE[(k, 0)] = (float(entry.get("ts", 0.0)), entry["payload"])
    except Exception:
        pass


def _save_views_disk_cache() -> None:
    try:
        out = {}
        for (view, seed), (ts, payload) in list(_VIEW_CACHE.items()):
            if seed == 0:
                out[view] = {"ts": ts, "payload": payload}
        _get_views_cache_path().write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _freshness_score(v: dict) -> float:
    """Return a higher score for newer videos so home/tab feeds stay fresh."""
    pub = str(v.get("publishedAt") or "").strip()
    if pub:
        try:
            dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            days = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
            return max(0.0, 1000.0 - days * 12.0)
        except Exception:
            pass
    age = str(v.get("age") or "").lower()
    if any(k in age for k in ("minute", "min", "hour", "today", "just now")) or re.search(r"\b\d+\s*(?:m|h|hr)\b", age):
        return 995.0
    if "trending" in age:
        return 985.0
    m = re.search(r"(\d+)\s*(d|day|days|w|wk|week|weeks|mo|month|months|y|yr|year|years)\b", age)
    if m:
        n = int(m.group(1))
        u = m.group(2)
        if u in ("d", "day", "days"):
            days = n
        elif u in ("w", "wk", "week", "weeks"):
            days = n * 7
        elif u in ("mo", "month", "months"):
            days = n * 30
        else:
            days = n * 365
        return max(0.0, 1000.0 - days * 12.0)
    return 940.0 if "recent" in age else 500.0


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
        badge = "GitHub" if repo else ("Academic" if primary == "academic" else "")
        videos.append(
            {
                "id": entry.video_id,
                "video_id": entry.video_id,
                "title": entry.title,
                "channelId": entry.channel_id or "unknown",
                "channelName": entry.channel_name or (ch.name if ch else "Creator"),
                "views": "New" if idx < 5 else "YouTube",
                "age": _relative_age(entry.published),
                "publishedAt": entry.published[:19] if entry.published else "",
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

    videos.sort(key=lambda x: (_freshness_score(x), x.get("signal", 0)), reverse=True)
    threading.Thread(target=enrich_videos_metadata, args=(videos, 12), daemon=True).start()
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


def _trigger_background_prewarm() -> None:
    global _PREWARMING
    with _FEED_LOCK:
        if _PREWARMING:
            return
        _PREWARMING = True

    def _worker() -> None:
        global _PREWARMING
        try:
            _load_views_disk_cache()
            time.sleep(1.5)
            for v in ("trending", "github", "models", "x", "posts", "academic", "experiments", "forums"):
                try:
                    get_view_feed_payload(v, force_refresh=False, seed=0)
                except Exception:
                    pass
                time.sleep(0.4)
        finally:
            with _FEED_LOCK:
                _PREWARMING = False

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


def get_channel_feed_payload(channel_id: str, force_refresh: bool = False) -> dict:
    clean_id = (channel_id or "").strip()
    now = time.time()
    if not force_refresh and clean_id in _CHANNEL_CACHE:
        ts, cached = _CHANNEL_CACHE[clean_id]
        if now - ts < FEED_CACHE_STALE_SECONDS:
            return cached
    channels = load_channels()
    ch = next((c for c in channels if c.id == clean_id), None)
    ch_name = ch.name if ch else clean_id
    videos: list[dict] = []
    seen_ids: set[str] = set()

    # 1. Channel's own RSS uploads
    if clean_id.startswith("UC"):
        try:
            for entry in fetch_multiple_feeds([clean_id], limit_per_channel=12, max_workers=1, use_cache=not force_refresh):
                if not entry.video_id or entry.video_id in seen_ids:
                    continue
                seen_ids.add(entry.video_id)
                videos.append(
                    {
                        "id": entry.video_id,
                        "video_id": entry.video_id,
                        "title": entry.title,
                        "channelId": clean_id,
                        "channelName": entry.channel_name or ch_name,
                        "views": "Channel",
                        "age": _relative_age(entry.published),
                        "publishedAt": entry.published[:19] if entry.published else "",
                        "duration": "HD",
                        "totalSec": 900,
                        "category": ch.category if ch else "models",
                        "tags": [ch.category if ch else "models"],
                        "badge": ch_name,
                        "likes": None,
                        "signal": 80,
                        "repo": extract_github_repo(entry.description) or "",
                        "post": "",
                        "thumbnail": entry.thumbnail,
                        "embedUrl": entry.embed_url,
                        "url": entry.url,
                        "desc": entry.description or entry.title,
                    }
                )
        except Exception:
            pass

    # 2. Fresh YouTube videos discussing this channel / platform (e.g. Anthropic, Hugging Face)
    if ch_name:
        for item in search_youtube(f"{ch_name} AI", max_results=14, use_cache=not force_refresh, sp="EgIIAw%3D%3D"):
            vid = item.get("video_id")
            if not vid or vid in seen_ids:
                continue
            seen_ids.add(vid)
            cloned = dict(item)
            cloned["channelId"] = clean_id
            if not cloned.get("badge"):
                cloned["badge"] = ch_name
            videos.append(cloned)

    videos.sort(key=lambda x: (_freshness_score(x), x.get("signal", 0)), reverse=True)
    payload = {"channel": clean_id, "channels": [asdict(c) for c in channels], "videos": videos}
    _CHANNEL_CACHE[clean_id] = (now, payload)
    return payload


def get_view_feed_payload(view: str, force_refresh: bool = False, seed: int = 0) -> dict:
    clean_view = (view or "home").strip().lower()
    if clean_view in ("home", "all", ""):
        return get_fast_feed_payload(force_refresh=force_refresh, seed=seed)

    _load_views_disk_cache()
    now = time.time()
    cache_key = (clean_view, seed)
    if not force_refresh and cache_key in _VIEW_CACHE:
        ts, cached = _VIEW_CACHE[cache_key]
        age = now - ts
        if age < 1800:
            if age > FEED_CACHE_STALE_SECONDS:
                threading.Thread(target=get_view_feed_payload, args=(clean_view, True, seed), daemon=True).start()
            return cached

    channels = load_channels()
    videos: list[dict] = []
    seen_ids: set[str] = set()

    if clean_view in ("trending", "forums", "posts", "github"):
        for item in discover_trending_videos(use_cache=not force_refresh):
            vid = item["video_id"]
            if vid in seen_ids:
                continue
            if clean_view == "github" and not item.get("repo") and "github" not in (item.get("tags") or []):
                continue
            if clean_view == "forums" and "forums" not in (item.get("tags") or []):
                continue
            seen_ids.add(vid)
            score = int(item.get("score", 0))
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
                    "tags": list(set((item.get("tags") or []) + [clean_view])),
                    "badge": item["badge"],
                    "likes": score,
                    "signal": 85 + min(score, 200) // 10,
                    "repo": item.get("repo", ""),
                    "post": item.get("post", ""),
                    "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                    "embedUrl": item["embed_url"],
                    "url": item["url"],
                    "desc": item["desc"],
                }
            )

    for item in discover_view_videos(clean_view, seed=seed, per_query=8):
        vid = item["video_id"]
        if vid not in seen_ids:
            seen_ids.add(vid)
            videos.append(item)

    videos.sort(key=lambda x: (_freshness_score(x), x.get("signal", 0)), reverse=True)

    # Backfill from home feed only if dedicated results are fewer than 12
    if len(videos) < 12:
        home_data = get_fast_feed_payload(force_refresh=False, seed=0)
        for item in home_data.get("videos", []):
            vid = item.get("video_id")
            if not vid or vid in seen_ids:
                continue
            tags = item.get("tags") or []
            if clean_view == "github" and item.get("repo"):
                seen_ids.add(vid)
                videos.append(item)
            elif clean_view in tags or item.get("category") == clean_view:
                seen_ids.add(vid)
                videos.append(item)
            if len(videos) >= 16:
                break
    payload = {
        "view": clean_view,
        "channels": [asdict(c) for c in channels],
        "videos": videos,
    }
    _VIEW_CACHE[cache_key] = (now, payload)
    if seed == 0:
        _save_views_disk_cache()
    return payload


_DOWNLOAD_JOBS: dict[str, dict] = {}
_DOWNLOAD_LOCK = threading.Lock()


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    winget_ff = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "ffmpeg.EXE"
    if winget_ff.exists():
        return str(winget_ff)
    return None


def start_download_job(video_id: str, quality: str = "720", title: str = "") -> dict:
    clean_id = (video_id or "").strip()
    q = (quality or "720").strip().lower()
    job_id = uuid.uuid4().hex[:10]
    out_dir = Path.home() / "Downloads" / "TubeWork"
    out_dir.mkdir(parents=True, exist_ok=True)
    job = {
        "job_id": job_id,
        "video_id": clean_id,
        "title": title or clean_id,
        "quality": q,
        "status": "starting",
        "progress": 0,
        "file_path": "",
        "error": "",
    }
    with _DOWNLOAD_LOCK:
        _DOWNLOAD_JOBS[job_id] = job

    def _run() -> None:
        try:
            import yt_dlp  # type: ignore

            def _hook(d: dict) -> None:
                st = d.get("status")
                if st == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    pct = int((done / total) * 100) if total else 0
                    with _DOWNLOAD_LOCK:
                        job["status"] = "downloading"
                        job["progress"] = min(99, max(0, pct))
                elif st == "finished":
                    with _DOWNLOAD_LOCK:
                        job["status"] = "converting" if q == "mp3" else "finalizing"
                        job["progress"] = 99
                        if d.get("filename"):
                            job["file_path"] = str(d["filename"])

            ydl_opts: dict = {
                "outtmpl": str(out_dir / "%(title).90s [%(id)s].%(ext)s"),
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "progress_hooks": [_hook],
            }
            ff = _find_ffmpeg()
            if ff:
                ydl_opts["ffmpeg_location"] = ff

            if q == "mp3":
                ydl_opts["format"] = "bestaudio/best"
                ydl_opts["postprocessors"] = [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }
                ]
            else:
                height = q if q.isdigit() else "720"
                ydl_opts["format"] = f"bestvideo[height<={height}]+bestaudio/best[height<={height}]/best"
                ydl_opts["merge_output_format"] = "mp4"

            url = f"https://www.youtube.com/watch?v={clean_id}"
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if info:
                    final_path = ydl.prepare_filename(info)
                    if q == "mp3":
                        final_path = str(Path(final_path).with_suffix(".mp3"))
                    elif not Path(final_path).exists():
                        mp4_cand = Path(final_path).with_suffix(".mp4")
                        if mp4_cand.exists():
                            final_path = str(mp4_cand)
                    with _DOWNLOAD_LOCK:
                        job["file_path"] = final_path
            with _DOWNLOAD_LOCK:
                job["status"] = "done"
                job["progress"] = 100
        except Exception as exc:
            with _DOWNLOAD_LOCK:
                job["status"] = "error"
                job["error"] = str(exc)[:200]

    threading.Thread(target=_run, daemon=True).start()
    return dict(job)


_WINDOW_CONTROLLER = None


def set_window_controller(ctrl) -> None:
    global _WINDOW_CONTROLLER
    _WINDOW_CONTROLLER = ctrl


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

        if parsed.path == "/api/download":
            qs = parse_qs(parsed.query)
            jid = (qs.get("job_id", [""])[0] or "").strip()
            with _DOWNLOAD_LOCK:
                job = _DOWNLOAD_JOBS.get(jid)
            if not job:
                self._send_json({"error": "Download job not found"}, status=404)
            else:
                self._send_json(dict(job))
            return

        if parsed.path == "/api/health":
            self._send_json({"status": "ok", "version": "0.5.2"})
            return

        if parsed.path == "/api/feed":
            qs = parse_qs(parsed.query)
            force = qs.get("refresh", ["0"])[0] == "1"
            ch_id = (qs.get("channel", [""])[0] or "").strip()
            view = (qs.get("view", ["home"])[0] or "home").strip().lower()
            try:
                seed = int(qs.get("seed", ["0"])[0] or "0")
            except ValueError:
                seed = 0
            try:
                page = int(qs.get("page", ["0"])[0] or "0")
            except ValueError:
                page = 0
            eff_seed = page if page > 0 else seed
            if ch_id:
                self._send_json(get_channel_feed_payload(ch_id, force_refresh=force))
            elif view and view not in ("home", "all"):
                self._send_json(get_view_feed_payload(view, force_refresh=force, seed=eff_seed))
            elif page > 0:
                extra = discover_ai_videos(seed=page, per_query=10)
                self._send_json({"videos": extra, "page": page})
            else:
                self._send_json(get_fast_feed_payload(force_refresh=force, seed=eff_seed))
            return

        if parsed.path == "/api/recommendations":
            qs = parse_qs(parsed.query)
            title = (qs.get("title", [""])[0] or "").strip()[:120]
            try:
                page = max(0, min(100, int(qs.get("page", ["0"])[0] or "0")))
            except ValueError:
                page = 0
            if not title:
                self._send_json({"videos": [], "page": page}, status=400)
                return
            self._send_json({"videos": discover_recommendation_videos(title, page=page, per_query=8), "page": page})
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

        if parsed.path == "/api/window":
            ctrl = _WINDOW_CONTROLLER
            if ctrl is None:
                self._send_json({"error": "No desktop window"}, status=400)
                return
            action = (data.get("action") or "").strip()
            if action == "minimize":
                ctrl.minimize()
                self._send_json({"ok": True})
                return
            if action == "toggle_maximize":
                mx = ctrl.toggle_maximize()
                self._send_json({"ok": True, "maximized": bool(mx)})
                return
            if action == "set_fullscreen":
                fs = ctrl.set_fullscreen(bool(data.get("enable")))
                self._send_json({"ok": True, "fullscreen": bool(fs)})
                return
            if action == "get_pos":
                self._send_json({"pos": ctrl.get_pos()})
                return
            if action == "get_bounds":
                self._send_json({"bounds": ctrl.get_bounds()})
                return
            if action == "move_to":
                ctrl.move_to(int(data.get("x", 0)), int(data.get("y", 0)))
                self._send_json({"ok": True})
                return
            if action == "set_bounds":
                ctrl.set_bounds(int(data.get("x", 0)), int(data.get("y", 0)), int(data.get("w", 1200)), int(data.get("h", 700)))
                self._send_json({"ok": True})
                return
            if action == "close":
                ctrl.close()
                self._send_json({"ok": True})
                return
            self._send_json({"error": "Unknown action"}, status=400)
            return

        if parsed.path == "/api/download":
            vid = (data.get("video_id") or "").strip()
            quality = (data.get("quality") or "720").strip()
            title = (data.get("title") or "").strip()
            if not vid:
                self._send_json({"error": "video_id is required"}, status=400)
                return
            job = start_download_job(vid, quality=quality, title=title)
            self._send_json(job)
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


class _StrictThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False


def create_server(host: str = "127.0.0.1", port: int = 8765) -> tuple[ThreadingHTTPServer, int]:
    server = None
    actual_port = port
    for candidate in range(port, port + 15):
        try:
            server = _StrictThreadingHTTPServer((host, candidate), TubeWorkHandler)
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
    print(f"TubeWork v0.5.2 running at {url} (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
