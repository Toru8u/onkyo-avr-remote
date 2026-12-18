# Third-Party Licenses

No third-party source code is vendored in this repository; dependencies are installed via `pip` / PyPI. If you distribute compiled binaries, desktop bundles, or mobile packages (such as APKs), include this notice alongside the distribution.

## Direct Runtime Dependencies

| Package | License | Notes |
| :--- | :--- | :--- |
| `flet` (`flet-desktop`, `flet-web`) | Apache-2.0 | Cross-platform UI framework |
| `onkyo-eiscp` | MIT | Copyright (c) Will Nowak / Michael Elsdörfer |

## Notable Transitive Runtime Dependencies

| Package | License |
| :--- | :--- |
| `docopt`, `netifaces`, `xmltodict`, `fastapi`, `pydantic`, `anyio`, `h11`, `PyYAML`, `repath`, `six`, `watchfiles` | MIT |
| `uvicorn`, `starlette`, `httpx`, `httpcore`, `click`, `idna`, `oauthlib`, `python-dotenv`, `websockets` | BSD-3-Clause |
| `msgpack` | Apache-2.0 |
| `typing-extensions` | PSF-2.0 |
| `certifi` | MPL-2.0 |

## Build / CLI-Only Dependencies (via `flet-cli`)

| Package | License | Notes |
| :--- | :--- | :--- |
| `cookiecutter`, `qrcode`, `binaryornot` | BSD | Used by Flet CLI tooling / packaging |
| `requests`, `watchdog`, `arrow` | Apache-2.0 | Used by Flet CLI tooling / packaging |
| `chardet` | LGPL-2.1+ | Transitive via `flet-cli` / `binaryornot` |
| `text-unidecode` | GPL-2.0+ OR Artistic-1.0 | Transitive via `flet-cli` / `cookiecutter` / `python-slugify` |
