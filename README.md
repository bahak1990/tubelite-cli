# TubeWork (`tubelite-cli`)

**A lightweight, pure-black (`#000000`) AI & GitHub video workspace with live YouTube search, real-time Arabic & English subtitles, voice dubbing, and zero-login local subscriptions.**

*منصة فيديو خفيفة باللون الأسود الخالص (`#000000`) مخصصة لمجتمع الذكاء الاصطناعي ومشاريع GitHub، مع بحث مباشر في يوتيوب، وترجمة عربية فورية، ودبلجة صوتية، واشتراكات محلية بدون تسجيل دخول.*

---

## Why TubeWork? | لماذا TubeWork؟

AI engineers, researchers, and builders often waste time navigating algorithmic clutter, Shorts noise, and scattered channels—and Arabic-speaking learners face an extra barrier when high-signal technical talks lack accessible Arabic subtitles. **TubeWork** solves this as a zero-API-key, local-first desktop & web workspace built in pure Python + vanilla HTML/JS.

صُمّم **TubeWork** ليكون بيئة مشاهدة وبحث مركّزة للمطورين والمهتمين بالذكاء الاصطناعي ومشاريع GitHub، بعيداً عن ضوضاء المقاطع القصيرة والتوصيات العشوائية، مع أولوية كاملة للغة العربية عبر الترجمة الفورية والنص الكامل والدبلجة الصوتية.

---

## Screenshots | صور من داخل التطبيق

### Home Feed & Pure Black Workspace | الشاشة الرئيسية والواجهة الداكنة
![TubeWork Home Feed](docs/screenshots/home-feed.png)

### Watch View with Floating Arabic Subtitles & Full Script | شاشة المشاهدة والترجمة العربية العائمة
![TubeWork Watch View with Arabic Subtitles](docs/screenshots/watch-arabic.png)

---

## Key Features | المميزات الرئيسية

- **Pure `#000000` Distraction-Free UI**: High-contrast `#FFFFFF` active states, clean 2-column watch layout, and zero ads or Shorts clutter.
- **Arabic-First Live Subtitles & Voice Dubbing**:
  - Floating non-blocking Arabic subtitle overlay directly on the video (`#videoSubOverlay` with `pointer-events: none`).
  - **`النص الكامل`** (Full Arabic Script drawer) with `‹`/`›` cue stepping and **`Audio · AR Dub`** / **`EN Dub`** via Web Speech API.
- **Real-Time YouTube Search (`/api/search`)**: Search any model, paper, or GitHub repository across YouTube without API keys.
- **Curated AI Channels + Rotating Discovery**: Combines 10 curated channels (Andrej Karpathy, 3Blue1Brown, Anthropic, Hugging Face, Yannic Kilcher, Two Minute Papers, Fireship, Matthew Berman, AI Explained, bycloud) with Hacker News (`25+` pts), Reddit (`r/LocalLLaMA`, `40+` score), and rotating AI discovery.
- **Zero-Login Local Subscriptions**: Manage channels locally in `~/.tubework/subscriptions.json` via `@handle` or `UC...` channel ID.
- **Fullscreen & Audio Control**: Dedicated floating `⛶` button, top-bar `⛶ Fullscreen`, `F` keyboard shortcut (preserving Arabic subtitles in fullscreen), and automatic audio stop when returning home.
- **Desktop App Packaging**: Silent Windows launcher (`TubeWork.vbs`) and standalone `.exe` builder (`build_exe.bat`).

---

## Engineering Deep Dive | التحديات التقنية والحلول الهندسية

1. **Bypassing Web Caption Blocking (`tubelite/captions.py`)**:
   - Standard YouTube web `captionTracks` `baseUrl` endpoints frequently return `0` bytes without a browser PO Token.
   - **Solution**: TubeWork extracts `INNERTUBE_API_KEY` from the watch page, queries YouTube's `ANDROID` Innertube `/youtubei/v1/player` endpoint (`clientVersion: "20.10.38"`), parses XML `format=3` (`<p t="..." d="...">`), and accelerates Arabic rendering via `tlang=ar` with single-request `translate_batch()` fallback.
2. **Zero-API-Key Live Search & Quality Filtering (`tubelite/search.py`)**:
   - Parses `ytInitialData` `videoRenderer` objects using `sp=EgIQAQ%253D%253D` (video-only filter), explicitly stripping `#shorts` and clips under 55 seconds.
   - Rotating 6-query AI & GitHub discovery seeds refresh the home feed on demand (`/api/feed?refresh=1&seed=...`).
3. **Instant Startup via Stale-While-Revalidate Cache (`tubelite/server.py`)**:
   - Persists feed snapshots in `~/.tubework/feed_cache.json` so the UI renders immediately while refreshing feeds concurrently in the background.
   - Includes automatic port fallback (`8765+`) and `Cache-Control: no-store` on HTML responses.

---

## Development Stages & Chronology | مراحل التطوير والتسلسل الزمني

| Version | Milestone | Key Deliverables |
| :--- | :--- | :--- |
| **`v0.1.0`** | **Core CLI & RSS Foundation** | Lightweight Python CLI and concurrent Atom/RSS aggregator (`rss.py`, `sources.py`). |
| **`v0.2.0`** | **Pure Black Web UI & Launcher** | `#000000` single-page interface (`web/index.html`), `py -m tubelite serve`, `TubeWork.bat`. |
| **`v0.3.1`** | **Cache, Dubbing & Quality Gates** | `~/.tubework/feed_cache.json`, `النص الكامل` drawer, Web Speech API dubbing, HN/Reddit thresholds, local subscriptions. |
| **`v0.3.2`** | **Floating Subtitles & Batch Speed** | Non-blocking `#videoSubOverlay`, batch Arabic translation, port fallback, `no-store` headers. |
| **`v0.4.0`** | **Live Search, Innertube & Scripts** | `/api/search`, rotating AI discovery, `Load more`, `F` fullscreen, Android Innertube caption fix, `TubeWork.vbs`. |
| **`v0.5.0`** | **Standalone Windows App (`TubeWork.exe`)** | Compiled desktop `.exe` with custom logo (`tubework.ico`), frameless app window, real YouTube views/dates/links (`/api/video`), and clean in-app playback. |
| **`v0.5.2`** | **Playback & Keyboard Polish** | Spacebar play/pause without page scrolling, smaller center gesture area for YouTube settings click-away, reliable double-click fullscreen, and a labeled Watch Later count. |

See [CHANGELOG.md](CHANGELOG.md) for the complete release history.

---

## Vision & Roadmap | الرؤية المستقبلية وخارطة الطريق

> **Desktop App Milestone Reached (`v0.5.0`)!** TubeWork now ships as a standalone Windows desktop application (`TubeWork.exe`) with its own custom icon and dedicated frameless window—free of browser tabs and distractions. Upcoming milestones will bring offline AI knowledge indexing and neural Arabic voice dubbing.
>
> **تم إنجاز نسخة تطبيق سطح المكتب (`TubeWork.exe` — `v0.5.0`)!** يعمل المشروع الآن كتطبيق ويندوز مستقل بأيقونته الخاصة وبدون تبويبات متصفح، وما زالت التطويرات القادمة مستمرة لإضافة فهرسة الذكاء الاصطناعي دون إنترنت والدبلجة العصبية الفورية.

- **Pure Native Desktop App (Browser-Free)**: Evolving TubeWork from a local web server into a **standalone native desktop application completely independent of any web browser**, featuring an embedded native player and OS-level media controls.
- **Offline AI Knowledge & Repo Linking**: Automatic extraction of GitHub repositories mentioned in talks, local transcript search, and one-click AI study summaries.
- **Next-Gen Arabic Voice Dubbing**: Faster, natural on-device Arabic neural dubbing synchronized with technical terminology.

---

## Quick Start | خطوات التشغيل السريع

### Option 1: Windows Desktop App
1. Double-click **`TubeWork.vbs`** (runs silently with no console window) or **`TubeWork.bat`**.
2. To build a standalone single-file executable, run **`build_exe.bat`** (outputs `dist/TubeWork.exe`).

### Option 2: Python CLI
```bash
cd tubelite-cli
py -m pip install -e . --no-deps
py -m tubelite serve
```
Open `http://127.0.0.1:8765` (automatically selects the next free port if busy).

### Running Tests | تشغيل الاختبارات
```bash
py -m unittest discover -s tests -v
```

### Keyboard Shortcuts | اختصارات لوحة المفاتيح
- **`F`**: Toggle Fullscreen (keeps Arabic subtitle overlay visible)
- **`Space`**: Play or pause while watching, without scrolling the page
- **Double-click the video center**: Enter or exit fullscreen
- **`Esc`**: Close video player & stop background audio

---

## Architecture | هيكلة المشروع

```text
TubeWork/
├── TubeWork.bat              # Windows console launcher
├── TubeWork.vbs              # Silent Windows desktop app launcher
├── build_exe.bat             # PyInstaller standalone .exe builder
└── tubelite-cli/
    ├── README.md
    ├── CHANGELOG.md          # Chronological version history (v0.1.0 -> v0.4.0)
    ├── docs/
    │   └── screenshots/      # Real 1440x900 in-app UI captures
    ├── pyproject.toml
    ├── tests/
    └── tubelite/
        ├── __main__.py       # `py -m tubelite serve` entry point
        ├── server.py         # Local HTTP server, disk cache & /api/* endpoints
        ├── search.py         # Live YouTube search & rotating AI discovery
        ├── captions.py       # Android Innertube & batch Arabic/English captions
        ├── sources.py        # Curated channels & ~/.tubework/subscriptions.json
        ├── trends.py         # Hacker News & Reddit quality-gated trend hunter
        ├── rss.py            # Fast concurrent YouTube Atom/RSS parser
        └── web/index.html    # Pure #000000 single-page web UI
```
