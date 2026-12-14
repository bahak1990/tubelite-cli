"""Fetch and parse public YouTube channel Atom/RSS feeds."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ATOM_NS = "{http://www.w3.org/2005/Atom}"
YT_NS = "{http://www.youtube.com/xml/schemas/2015}"
FEED_URL_TEMPLATE = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"


@dataclass(frozen=True)
class VideoEntry:
    video_id: str
    title: str
    published: str
    url: str
    embed_url: str


def build_feed_url(channel_id: str) -> str:
    clean_id = channel_id.strip()
    if not clean_id:
        raise ValueError("channel_id must not be empty")
    return FEED_URL_TEMPLATE.format(channel_id=clean_id)


def parse_feed_xml(xml_text: str, limit: int = 10) -> list[VideoEntry]:
    root = ET.fromstring(xml_text)
    entries: list[VideoEntry] = []
    for entry in root.findall(f"{ATOM_NS}entry")[:limit]:
        video_id = (entry.findtext(f"{YT_NS}videoId") or "").strip()
        title = (entry.findtext(f"{ATOM_NS}title") or "").strip()
        published = (entry.findtext(f"{ATOM_NS}published") or "").strip()
        link_el = entry.find(f"{ATOM_NS}link")
        url = link_el.attrib.get("href", "") if link_el is not None else ""
        if not url and video_id:
            url = f"https://www.youtube.com/watch?v={video_id}"
        embed_url = (
            f"https://www.youtube-nocookie.com/embed/{video_id}" if video_id else ""
        )
        entries.append(
            VideoEntry(
                video_id=video_id,
                title=title,
                published=published,
                url=url,
                embed_url=embed_url,
            )
        )
    return entries


def fetch_channel_feed(channel_id: str, limit: int = 10, timeout: int = 15) -> list[VideoEntry]:
    url = build_feed_url(channel_id)
    req = Request(url, headers={"User-Agent": "tubelite-cli/0.1.0"})
    with urlopen(req, timeout=timeout) as resp:
        xml_text = resp.read().decode("utf-8")
    return parse_feed_xml(xml_text, limit=limit)
