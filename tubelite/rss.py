"""Fetch and parse public YouTube channel Atom/RSS feeds."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import time
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ATOM_NS = "{http://www.w3.org/2005/Atom}"
YT_NS = "{http://www.youtube.com/xml/schemas/2015}"
MEDIA_NS = "{http://search.yahoo.com/mrss/}"
FEED_URL_TEMPLATE = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"

_FEED_CACHE: dict[tuple[str, int], tuple[float, list[VideoEntry]]] = {}
CACHE_TTL_SECONDS = 600


@dataclass(frozen=True)
class VideoEntry:
    video_id: str
    title: str
    published: str
    url: str
    embed_url: str
    channel_id: str = ""
    channel_name: str = ""
    description: str = ""
    thumbnail: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)
    source: str = "youtube_rss"


def build_feed_url(channel_id: str) -> str:
    clean_id = channel_id.strip()
    if not clean_id:
        raise ValueError("channel_id must not be empty")
    return FEED_URL_TEMPLATE.format(channel_id=clean_id)


def parse_feed_xml(xml_text: str, limit: int = 10, channel_id: str = "") -> list[VideoEntry]:
    root = ET.fromstring(xml_text)
    feed_author = (root.findtext(f"{ATOM_NS}author/{ATOM_NS}name") or "").strip()
    entries: list[VideoEntry] = []
    for entry in root.findall(f"{ATOM_NS}entry")[:limit]:
        video_id = (entry.findtext(f"{YT_NS}videoId") or "").strip()
        title = (entry.findtext(f"{ATOM_NS}title") or "").strip()
        published = (entry.findtext(f"{ATOM_NS}published") or "").strip()
        author_name = (entry.findtext(f"{ATOM_NS}author/{ATOM_NS}name") or feed_author).strip()
        ch_id = (entry.findtext(f"{YT_NS}channelId") or channel_id).strip()
        link_el = entry.find(f"{ATOM_NS}link")
        url = link_el.attrib.get("href", "") if link_el is not None else ""
        if not url and video_id:
            url = f"https://www.youtube.com/watch?v={video_id}"
        embed_url = f"https://www.youtube-nocookie.com/embed/{video_id}" if video_id else ""

        media_group = entry.find(f"{MEDIA_NS}group")
        description = ""
        thumbnail = ""
        if media_group is not None:
            description = (media_group.findtext(f"{MEDIA_NS}description") or "").strip()
            thumb_el = media_group.find(f"{MEDIA_NS}thumbnail")
            if thumb_el is not None:
                thumbnail = thumb_el.attrib.get("url", "")
        if not thumbnail and video_id:
            thumbnail = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"

        entries.append(
            VideoEntry(
                video_id=video_id,
                title=title,
                published=published,
                url=url,
                embed_url=embed_url,
                channel_id=ch_id,
                channel_name=author_name,
                description=description[:600],
                thumbnail=thumbnail,
            )
        )
    return entries


def fetch_channel_feed(
    channel_id: str,
    limit: int = 10,
    timeout: int = 10,
    use_cache: bool = True,
) -> list[VideoEntry]:
    key = (channel_id.strip(), limit)
    now = time.monotonic()
    if use_cache and key in _FEED_CACHE:
        ts, cached = _FEED_CACHE[key]
        if now - ts < CACHE_TTL_SECONDS:
            return cached

    url = build_feed_url(channel_id)
    req = Request(url, headers={"User-Agent": "TubeWork/0.2.0"})
    with urlopen(req, timeout=timeout) as resp:
        xml_text = resp.read().decode("utf-8", errors="replace")
    entries = parse_feed_xml(xml_text, limit=limit, channel_id=channel_id.strip())
    _FEED_CACHE[key] = (now, entries)
    return entries


def fetch_multiple_feeds(
    channel_ids: list[str],
    limit_per_channel: int = 4,
    max_workers: int = 6,
    use_cache: bool = True,
) -> list[VideoEntry]:
    results: list[VideoEntry] = []
    if not channel_ids:
        return results
    with ThreadPoolExecutor(max_workers=min(max_workers, len(channel_ids))) as pool:
        futures = {
            pool.submit(fetch_channel_feed, cid, limit_per_channel, 8, use_cache): cid
            for cid in channel_ids
        }
        for fut in as_completed(futures):
            try:
                results.extend(fut.result())
            except Exception:
                continue
    results.sort(key=lambda e: e.published, reverse=True)
    return results
