import unittest

from tubelite.rss import build_feed_url, parse_feed_xml
from tubelite.sources import classify_tags, extract_github_repo

SAMPLE_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <yt:videoId>dQw4w9WgXcQ</yt:videoId>
    <title>Sample Video</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=dQw4w9WgXcQ"/>
    <published>2026-12-01T10:00:00+00:00</published>
  </entry>
</feed>
"""


class TestRSS(unittest.TestCase):
    def test_build_feed_url(self) -> None:
        self.assertEqual(
            build_feed_url(" UC123 "),
            "https://www.youtube.com/feeds/videos.xml?channel_id=UC123",
        )

    def test_build_feed_url_empty(self) -> None:
        with self.assertRaises(ValueError):
            build_feed_url("   ")

    def test_parse_feed_xml(self) -> None:
        entries = parse_feed_xml(SAMPLE_ATOM, limit=5)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].video_id, "dQw4w9WgXcQ")
        self.assertEqual(entries[0].title, "Sample Video")
        self.assertEqual(
            entries[0].embed_url,
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        )

    def test_extract_github_repo(self) -> None:
        desc = "Code here: https://github.com/karpathy/llm.c.git and notes."
        self.assertEqual(extract_github_repo(desc), "karpathy/llm.c.git")
        self.assertEqual(extract_github_repo("no repo here"), "")

    def test_classify_tags(self) -> None:
        primary, tags = classify_tags(
            "Qwen3 Open-Source Benchmark",
            "Check https://github.com/QwenLM/Qwen3 for weights",
            "models",
        )
        self.assertEqual(primary, "github")
        self.assertIn("models", tags)
        self.assertIn("github", tags)


if __name__ == "__main__":
    unittest.main()
