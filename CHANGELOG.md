# Changelog

All notable changes to **TubeWork** (`tubelite-cli`) are documented chronologically below.

## [0.4.0] - 2026-12-14
### Added
- **Live YouTube Search (`/api/search`)**: Search any AI topic, model, repository, or creator across YouTube directly from the top bar (filtering out Shorts clutter), merged with local curated matches.
- **Rotating AI Discovery (`tubelite/search.py`)**: Expands the home feed beyond subscribed RSS channels with rotating high-signal AI & GitHub discovery queries.
- **Refresh & Pagination**: Added `↻ Refresh` button, Home re-sync on repeat click, and `Load more videos` pagination for browsing 50+ videos smoothly.
- **Fullscreen Controls**: Added dedicated floating `⛶` button inside the player, top-bar `⛶ Fullscreen`, `F` keyboard shortcut, and `:fullscreen` styling keeping the Arabic subtitle overlay visible in fullscreen.
- **Desktop Packaging**: Added `TubeWork.vbs` (silent no-console Windows launcher) and `build_exe.bat` (PyInstaller standalone `.exe` builder).
- **Deep-Link Watch URLs**: Support `?watch=<video_id>` to open a specific video directly.
### Fixed
- **YouTube Caption Fetching (`tubelite/captions.py`)**: Resolved empty `baseUrl` responses caused by web PO Token gating by querying YouTube's `ANDROID` Innertube `/youtubei/v1/player` endpoint and supporting `<p t="..." d="...">` XML format=3 parsing.

## [0.3.2] - 2026-12-14
### Added
- **Floating Non-Blocking Arabic Subtitles**: Added `#videoSubOverlay` (`pointer-events: none`) above the YouTube control bar so Arabic subtitles appear directly on the video without blocking player clicks.
### Fixed
- **Batch Arabic Translation (`captions.py`)**: Replaced 24 sequential translation calls with YouTube `tlang=ar` direct fetch and single-request batch translation.
- **Port Collision & Cache Control (`server.py`)**: Automatically falls back to the next free port (`8765+`) if an older instance is running, and sets `Cache-Control: no-store` on HTML responses.

## [0.3.1] - 2026-12-14
### Added
- **Startup Disk Cache & Skeleton UI**: Persistent `~/.tubework/feed_cache.json` with stale-while-revalidate background refresh for instant startup.
- **Full Arabic Script Drawer & Voice Dubbing**: Added `النص الكامل` transcript drawer, `‹`/`›` cue stepping, and `Audio · AR Dub` / `EN Dub` auto-chaining via Web Speech API.
- **Quality Gates (`trends.py`)**: Enforced minimum Hacker News (`25+` points) and Reddit (`40+` score) thresholds and filtered out `#shorts` and fake `0`/`1` like counts.
- **Persistent Local Subscriptions**: Zero-login `~/.tubework/subscriptions.json` management with `+ Subscribe` bar and 10th curated channel (`bycloud`).

## [0.2.0] - 2026-12-14
### Added
- **TubeWork Pure `#000000` Interface**: Redesigned `tubelite/web/index.html` into a pure black YouTube-inspired workspace for AI builders.
- **Windows Launcher**: Added `TubeWork.bat` and `tubelite/__main__.py` (`py -m tubelite serve`).

## [0.1.0] - Initial Release
- **tubelite-cli**: Lightweight Python CLI and RSS aggregator for curated YouTube AI channels.
