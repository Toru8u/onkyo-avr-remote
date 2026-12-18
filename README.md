# AVR Remote

**Version:** `0.1.0`

Unofficial cross-platform remote control for network-enabled Onkyo and Pioneer AV receivers using the eISCP protocol, built with Python and [Flet](https://flet.dev/).

## Features

- **Power Control:** Toggle standby / power on and monitor live power state.
- **Master Volume:** Smooth slider and `-` / `+` step buttons with live receiver sync.
- **Input Source Selection:** Quick grid for common inputs (`GAME`, `AUX`, `PC`, `TV/CD`, `NET`, `USB`).
- **Listening Modes:** Quick-select grid for popular modes plus dropdown for additional DSP/surround modes.
- **Network Discovery & Persistent IP:** Manual IP entry or eISCP broadcast scan (`Scan`), persisted locally via Flet `SharedPreferences`.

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

- **0.1.0** — Initial release with eISCP network auto-discovery, persistent receiver IP, power control, master volume, input source selection, and listening mode controls.

## Licenses

- Project license: [MIT License](LICENSE)
- Third-party dependencies: [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)

## Disclaimer

This is an independent, unofficial open-source project and is not affiliated with, endorsed by, or sponsored by Onkyo, Pioneer, Premium Audio Company, Dolby Laboratories, THX, or DTS. All product names, logos, and trademarks are the property of their respective owners.
