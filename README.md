# AVR Remote

**Version:** `0.3.0`

Unofficial cross-platform remote control for network-enabled Onkyo and Pioneer AV receivers using the eISCP protocol, built with Python and [Flet](https://flet.dev/).

## Features

- **Power & Mute Control:** Toggle standby / power on, instant mute, and live receiver status sync.
- **Master Volume & Safety Limit:** Smooth slider and `-` / `+` step buttons with a configurable max-volume cap (default `55`).
- **Live Audio & Video Signal Info:** Displays the active input codec and channel layout (e.g. `Network · Stereo · 2.1 ch`).
- **Quick Scenes:** One-tap `Movie`, `Night`, and `Music` presets combining mode, dimmer, Dynamic Volume, Late Night, and channel trims.
- **Input Sources & Listening Modes:** 9-source grid (`BD/DVD`, `CBL/SAT`, `GAME`, `PC`, `AUX`, `TV/CD`, `NET`, `USB`, `TUNER`), THX / Surround modes, and dropdown for extra DSP modes.
- **Sound Tuning Tab:** Dedicated controls for Center (`CTL`), Subwoofer (`SWL`), Bass & Treble (`TFR`), Audyssey Dynamic Volume / Dynamic EQ / 2EQ, Late Night, Music Optimizer, Cinema Filter, Display Dimmer, and Sleep Timer.
- **Network Discovery & Persistent IP:** Manual IP entry or automatic eISCP broadcast scan (`Scan`), persisted locally via Flet `SharedPreferences`.
- **Desktop Keyboard Shortcuts:** `Arrow Up` / `Arrow Down` for volume and `M` for mute.

## Requirements

- Python 3.11+
- A compatible Onkyo or Pioneer AV receiver reachable over your local network (TCP/UDP port `60128`).

## Setup & Run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Optionally, you can pre-configure a default receiver IP via environment variable (used when no IP has been saved yet):

```bash
ONKYO_IP=192.168.1.50 python main.py
```

## Web Interface & Docker (`ghcr.io`)

A lightweight single-page web UI (`web/index.html`) + zero-framework Python standard library server (`web_server.py`) is included for running on any server, NAS, or Raspberry Pi in your local network.

### Run with Docker Compose

Pre-built multi-architecture images (`linux/amd64`, `linux/arm64`) are published to GitHub Container Registry via [`.github/workflows/docker.yml`](.github/workflows/docker.yml):

```bash
docker compose up -d
```

Then open `http://<your-server-ip>:8080` in any browser on your LAN.

- [`docker-compose.yml`](docker-compose.yml) uses standard port mapping (`"${PORT:-8080}:8080"`) — set `ONKYO_IP` in `environment:` or enter the receiver IP once in the Web UI. (If you want UDP broadcast auto-discovery on a Linux host without entering an IP, switch to `network_mode: host` as noted in `docker-compose.yml`.)
- Configuration (`receiver_ip`, `max_volume`) is persisted in `./data/config.json`.

### Run Web Server Directly

```bash
python web_server.py
# Open http://localhost:8080
```

### JSON / SSE Endpoints

- `GET /api/health` — Health check & version
- `GET /api/meta` — Sources, listening modes, and option definitions
- `GET /api/status` — Current receiver state (`?refresh=1` forces live poll)
- `GET /api/events` — Server-Sent Events stream for real-time updates
- `POST /api/discover` — Scan local network for eISCP receivers
- `POST /api/config` — Update `receiver_ip` and/or `max_volume`
- `POST /api/command` — Execute control command (`{"action": "...", "value": ...}`)
- Optional WebRadio proxy (enabled when `WEBRADIO_URL` is set):
  - `GET /stream.mp3` — Unbuffered MP3 relay from `${WEBRADIO_URL}/stream.mp3`
  - `GET/POST/PUT/DELETE /radio/api/*` — Proxied WebRadio REST API
  - `GET /radio/health` — Proxied WebRadio health check

### Optional WebRadio Integration (2 Containers, 1 Port)

When `WEBRADIO_URL` is set (e.g. `http://webradio:8080`), a 3rd **`Radio`** tab appears in the Web UI with inline Onkyo volume/mute controls, a 1-Tap **`Onkyo → NET`** action (`power on` → `NET` → `Music`), transport controls, playlists, YouTube search, and CSV import — all served over the single `PORT` (e.g. `8082`).

See [`docker-compose.webradio.yml`](docker-compose.webradio.yml) and [`.env.example`](.env.example):

```bash
cp .env.example .env
docker compose -f docker-compose.webradio.yml up -d
```

Without `WEBRADIO_URL`, `avr-remote` behaves identically to standalone mode (2 tabs, proxy routes return `404`).

## Packaging with Flet

App metadata is configured in `pyproject.toml`. To package for desktop or mobile using the Flet CLI:

```bash
flet build macos   # or windows, linux, apk, ipa
```

### GitHub Actions CI Builds

The workflow in [`.github/workflows/build.yml`](.github/workflows/build.yml) builds Android (`.apk`) and macOS (`.zip`) packages automatically:

- **Every push to `main` / manual dispatch:** Downloadable build artifacts (`avr-remote-android`, `avr-remote-macos`) appear under the repository's **Actions** tab.
- **Version tags (`v*`):** Pushing a tag (e.g. `git tag v0.1.0 && git push origin v0.1.0`) also creates a GitHub Release with both packages attached.

> **Note:** CI-built packages are unsigned. On Android, enable installing from unknown sources when sideloading the APK. On macOS, open via Right-Click → **Open** (or run `xattr -dr com.apple.quarantine "AVR Remote.app"`).

## Changelog

- **0.3.0** — Added optional `WEBRADIO_URL` integration: stdlib reverse proxy (`/stream.mp3`, `/radio/api/*`), 1-Tap `radio_start` command (`power on` → `NET` → `Music`), optional 3rd `Radio` tab in `web/index.html`, plus `docker-compose.webradio.yml` and `.env.example`.
- **0.2.2** — Added custom trademark-free app icons for macOS, Android (adaptive icon safe-zone), and Web/PWA (`/icon.png`, favicon, Apple Touch Icon), plus a matching dark `#0B0F19` splash screen.
- **0.2.1** — Non-blocking eISCP send commands, improved lock fairness and HTTP/1.1 SSE streaming/reconnect in the web UI, dynamic `PORT` Docker healthcheck, and standard port mapping default in `docker-compose.yml`.
- **0.2.0** — Tailored for Onkyo TX-NR609: added Mute, live Audio/Video signal info, Display Dimmer, Sleep Timer, Quick Scenes (`Movie`, `Night`, `Music`), Max Volume limit, 9-source grid, THX mode, keyboard shortcuts, and a dedicated `Sound` tab (Center/Subwoofer/Bass/Treble, Audyssey Dynamic Volume & EQ, Late Night, Music Optimizer, Cinema Filter).
- **0.1.0** — Initial release with eISCP network auto-discovery, persistent receiver IP, power control, master volume, input source selection, and listening mode controls.

## Licenses

- Project license: [MIT License](LICENSE)
- Third-party dependencies: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

## Disclaimer

This is an independent, unofficial open-source project and is not affiliated with, endorsed by, or sponsored by Onkyo, Pioneer, Premium Audio Company, Dolby Laboratories, THX, or DTS. All product names, logos, and trademarks are the property of their respective owners.
