"""Lightweight real-time subtitle fetching (Android Innertube + timedtext) and batch Arabic translation."""

from __future__ import annotations

import html
import json
import re
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

_CAPTION_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
CAPTION_TTL_SECONDS = 1800

CAPTION_TRACKS_RE = re.compile(r'"captionTracks":(\[.*?\])')
INNERTUBE_KEY_RE = re.compile(r'"INNERTUBE_API_KEY":"([^"]+)"')
ANDROID_UA = "com.google.android.youtube/20.10.38 (Linux; U; Android 11)"


def _fetch_text(url: str, timeout: int = 8, user_agent: str | None = None) -> str:
    req = Request(
        url,
        headers={
            "User-Agent": user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def translate_text(text: str, target_lang: str = "ar", source_lang: str = "auto") -> str:
    clean = text.strip()
    if not clean:
        return ""
    url = (
        "https://translate.googleapis.com/translate_a/single"
        f"?client=gtx&sl={quote(source_lang)}&tl={quote(target_lang)}&dt=t&q={quote(clean)}"
    )
    try:
        raw = _fetch_text(url, timeout=6)
        data = json.loads(raw)
        return "".join(seg[0] for seg in data[0] if seg and seg[0])
    except Exception:
        return ""


def translate_batch(texts: list[str], target_lang: str = "ar", source_lang: str = "auto") -> list[str]:
    """Translate multiple short lines in a single request to stay fast."""
    if not texts:
        return []
    if len(texts) == 1:
        return [translate_text(texts[0], target_lang, source_lang) or texts[0]]
    if len(texts) > 35:
        merged: list[str] = []
        for i in range(0, len(texts), 35):
            merged.extend(translate_batch(texts[i : i + 35], target_lang, source_lang))
        return merged

    joined = "\n".join(t.replace("\n", " ").strip() for t in texts)
    translated = translate_text(joined, target_lang, source_lang)
    if translated:
        parts = [p.strip() for p in translated.split("\n")]
        if len(parts) == len(texts):
            return parts

    out: list[str] = []
    for t in texts:
        res = translate_text(t, target_lang, source_lang)
        out.append(res or t)
    return out


def _parse_timedtext_xml(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    cues: list[dict] = []
    # Classic <text start="1.2" dur="3.4">
    for node in root.findall(".//text"):
        start = float(node.attrib.get("start", "0"))
        dur = float(node.attrib.get("dur", "3"))
        txt = html.unescape("".join(node.itertext())).replace("\n", " ").strip()
        if txt:
            cues.append({"start": start, "dur": dur, "orig": txt})
    if cues:
        return cues
    # Timedtext format="3": <p t="1234" d="3456"><s>word</s>...</p>
    for node in root.findall(".//p"):
        start = float(node.attrib.get("t", "0")) / 1000.0
        dur = float(node.attrib.get("d", "3000")) / 1000.0
        txt = html.unescape("".join(node.itertext())).replace("\n", " ").strip()
        if txt:
            cues.append({"start": start, "dur": dur, "orig": txt})
    return cues


def _parse_json3(raw_json: str) -> list[dict]:
    data = json.loads(raw_json)
    cues: list[dict] = []
    for ev in data.get("events", []):
        segs = ev.get("segs") or []
        txt = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if txt:
            cues.append(
                {
                    "start": float(ev.get("tStartMs", 0)) / 1000.0,
                    "dur": float(ev.get("dDurationMs", 3000)) / 1000.0,
                    "orig": txt,
                }
            )
    return cues


def _split_fallback_sentences(text: str, max_cues: int = 8) -> list[dict]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if p.strip()]
    if not parts:
        return []
    cues: list[dict] = []
    t = 0.0
    for part in parts[:max_cues]:
        cues.append({"start": t, "dur": 5.0, "orig": part[:220]})
        t += 5.0
    return cues


def _fetch_android_tracks(video_id: str, page_html: str) -> list[dict]:
    m_key = INNERTUBE_KEY_RE.search(page_html)
    if not m_key:
        return []
    api_key = m_key.group(1)
    body = json.dumps(
        {
            "context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}},
            "videoId": video_id,
        }
    ).encode("utf-8")
    req = Request(
        f"https://www.youtube.com/youtubei/v1/player?key={api_key}",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": ANDROID_UA},
    )
    with urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return data.get("captions", {}).get("playerCaptionsTracklistRenderer", {}).get("captionTracks", []) or []


def fetch_video_captions(
    video_id: str,
    target_lang: str = "ar",
    max_cues: int = 200,
    fallback_text: str = "",
) -> list[dict]:
    clean_id = video_id.strip()
    if not clean_id:
        return []
    key = (clean_id, target_lang)
    now = time.monotonic()
    if key in _CAPTION_CACHE:
        ts, cached = _CAPTION_CACHE[key]
        if now - ts < CAPTION_TTL_SECONDS:
            return cached

    cues: list[dict] = []
    ar_direct: list[str] = []
    source_lang = "en"

    try:
        page = _fetch_text(f"https://www.youtube.com/watch?v={clean_id}&hl=en", timeout=8)
        tracks = _fetch_android_tracks(clean_id, page)
        if not tracks:
            m = CAPTION_TRACKS_RE.search(page)
            if m:
                tracks = json.loads(m.group(1))

        if tracks:
            ar_track = next((t for t in tracks if (t.get("languageCode") or "").startswith("ar")), None)
            chosen = ar_track
            if chosen:
                source_lang = "ar"
            else:
                for lang_code in ("en", "en-US", "zh-Hans", "zh"):
                    chosen = next((t for t in tracks if t.get("languageCode") == lang_code), None)
                    if chosen:
                        source_lang = lang_code.split("-")[0]
                        break
                if not chosen:
                    chosen = tracks[0]
                    source_lang = (chosen.get("languageCode") or "auto").split("-")[0]

            if chosen and chosen.get("baseUrl"):
                base_url = chosen["baseUrl"].replace("\\u0026", "&")
                raw = _fetch_text(base_url + "&fmt=json3", timeout=8, user_agent=ANDROID_UA)
                if raw.strip().startswith("{"):
                    cues = _parse_json3(raw)[:max_cues]
                elif "<p " in raw or "<text" in raw:
                    cues = _parse_timedtext_xml(raw)[:max_cues]
                else:
                    xml_data = _fetch_text(base_url, timeout=8, user_agent=ANDROID_UA)
                    if "<p " in xml_data or "<text" in xml_data:
                        cues = _parse_timedtext_xml(xml_data)[:max_cues]

                if cues and source_lang != "ar":
                    try:
                        ar_raw = _fetch_text(base_url + "&tlang=ar&fmt=json3", timeout=6, user_agent=ANDROID_UA)
                        if ar_raw.strip().startswith("{"):
                            ar_cues = _parse_json3(ar_raw)[:max_cues]
                        elif "<p " in ar_raw or "<text" in ar_raw:
                            ar_cues = _parse_timedtext_xml(ar_raw)[:max_cues]
                        else:
                            ar_cues = []
                        if len(ar_cues) == len(cues):
                            ar_direct = [c["orig"] for c in ar_cues]
                    except Exception:
                        ar_direct = []
    except Exception:
        cues = []

    if not cues and fallback_text.strip():
        cues = _split_fallback_sentences(fallback_text, max_cues=8)
        source_lang = "auto"

    if not cues:
        return []

    orig_list = [c["orig"] for c in cues]
    if source_lang == "en":
        en_list = orig_list
    else:
        en_list = translate_batch(orig_list, "en", source_lang)

    if source_lang == "ar":
        ar_list = orig_list
    elif ar_direct:
        ar_list = ar_direct
    else:
        ar_list = translate_batch(en_list, "ar", "en" if source_lang == "en" else source_lang)

    enriched: list[dict] = []
    for idx, cue in enumerate(cues):
        enriched.append(
            {
                "start": cue["start"],
                "dur": cue["dur"],
                "orig": cue["orig"],
                "en": en_list[idx] if idx < len(en_list) else cue["orig"],
                "ar": ar_list[idx] if idx < len(ar_list) else cue["orig"],
            }
        )

    if enriched:
        _CAPTION_CACHE[key] = (now, enriched)
    return enriched
