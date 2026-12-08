# Pinterest Downloader

A Python CLI tool for bulk-downloading Pinterest pins, boards, profiles, and `pin.it` short-links. It wraps `gallery-dl` with a live `rich` terminal dashboard, offline SQLite deduplication, carousel video recovery, sequential media renaming, automatic retry passes, and network-outage pause/resume.

## Features

- **Flexible Input (`Links.txt`)**: Supports direct pin URLs, board/profile URLs, and `pin.it` short-links across Pinterest regional domains. Ignores blank lines and `#` comments.
- **Automatic Board & Profile Expansion**: Expands board and profile URLs into individual pin links via `gallery-dl` so every pin retains original creator metadata and obeys per-pin rate limits. Direct `/pin/<id>` URLs skip this step.
- **Offline SQLite Deduplication (`DownloadArchive.sqlite3`)**: Standardizes archive keys (`pinterest<pin_id>`) across direct pins and board-extracted pins. Pre-loads the archive into memory to skip already-downloaded direct pins offline without spawning `gallery-dl.exe` or contacting Pinterest.
- **Force Re-download**: Prefix any URL with `!` or `[FORCE]` (e.g., `!https://...` or `[FORCE] https://...`) to clear its archive entry and re-download it.
- **Carousel Video Recovery**: Inspects downloaded pin metadata (`carousel_data`) and fetches mixed-media carousel `.mp4` videos that `gallery-dl` misses.
- **Sequential File Organization**: Saves media into `Pinterest/YYYY_MM_DD/` renamed as `<account_name> p<n>.<ext>` (images/other) or `<account_name> v<n>.<ext>` (videos), using globally unique base names per session directory, with one deduplicated JSON file per pin under `Metadata/`.
- **Rate Limiting & Session Cooldowns**: Sleeps `1.0–3.0s` between downloads (plus `gallery-dl` `--sleep-request 1-3`) and takes a `50–100s` cooldown every `75` links. Skips delays for `EXISTS` entries.
- **Multi-Pass Retries & Deadlink Filtering**: Automatically retries `FAILED`, `TIMEOUT`, and `HTTP_403` links for up to `3` passes while skipping permanent `404` errors (`DEADLINK`).
- **Auto-Pause on Network Loss**: Detects offline states on failures (`FAILED`, `TIMEOUT`, `HTTP_403`), polls with exponential backoff (up to `300s`), and resumes automatically when connectivity returns.
- **Live Terminal Dashboard & JSON Logs**: Displays overall progress, status counters (`SUCCESS`, `FAILED`, `EXISTS`, `EMPTY`, `DEADLINK`, `FORCED`), ETA, and a rolling 20-row results table, and writes detailed session logs to `Pinterest/YYYY_MM_DD/Logs/Log <N> YYYY_MM_DD.json`.
- **Browser Helper (`BoardExtractor.js`)**: DevTools console script to auto-scroll a Pinterest board and copy all `/pin/<id>/` URLs to the clipboard.

## Project Structure

```text
Pinterest_Downloader/
├── src/
│   ├── main.py          # Entry point, multi-pass orchestration, delays & cooldowns
│   ├── config.py        # Paths, rate limits, retry counts, and timeout settings
│   ├── preflight.py     # Startup validation (gallery-dl.exe, Links.txt, Cookie.txt)
│   ├── parser.py        # Links.txt parsing, force flags, board/profile expansion & deduplication
│   ├── downloader.py    # Offline archive pre-check, pin.it resolution, gallery-dl runner
│   ├── organizer.py     # Carousel video recovery, sequential renaming, metadata deduplication
│   ├── network.py       # Connectivity checks and exponential-backoff pause/resume
│   ├── dashboard.py     # Live Rich terminal UI and summary output
│   └── logger.py        # Numbered JSON session logging
├── resources/
│   └── gallery-dl.exe   # Required gallery-dl binary
├── BoardExtractor.js    # Browser console script to extract pin URLs from a board
├── build.bat            # PyInstaller build script for standalone Downloader.exe
├── requirements.txt     # Python dependencies (rich, pyinstaller)
├── Links.txt            # Input URLs (one per line)
├── Cookie.txt           # Netscape-format Pinterest cookies
└── DownloadArchive.sqlite3
```

## Prerequisites

- **Python 3** (tested with Python 3.12 bytecode present)
- **`gallery-dl.exe`** placed at `resources/gallery-dl.exe`
- **Python packages** from `requirements.txt`:
  ```bash
  pip install -r requirements.txt
  ```

## Setup & Usage

1. **Add Pinterest Cookies (`Cookie.txt`)**
   - Export your logged-in Pinterest cookies in Netscape format (e.g., using a browser extension such as *Get cookies.txt LOCALLY*).
   - Paste them into `Cookie.txt` in the project root. The first line must be `# Netscape HTTP Cookie File` and the file must contain at least one `pinterest.com` cookie entry.

2. **Add Links (`Links.txt`)**
   - Add one URL per line (pins, boards, profiles, or `pin.it` short-links).
   - Lines starting with `#` are treated as comments.
   - Prefix a line with `!` or `[FORCE]` to force re-downloading an already-archived link:
     ```text
     # Direct pin and board examples
     https://www.pinterest.com/pin/123456789/
     https://www.pinterest.com/username/board-name/

     # Force re-download
     !https://www.pinterest.com/pin/987654321/
     [FORCE] https://pin.it/example
     ```
   - *Optional*: To extract all pin URLs directly from a board in your browser, open the board page, paste the contents of `BoardExtractor.js` into the DevTools Console (`F12`), and paste the copied URLs into `Links.txt`.

3. **Run the Downloader**
   ```bash
   python src/main.py
   ```

## Output Layout

Downloaded files for each day are stored under `Pinterest/<YYYY_MM_DD>/`:

```text
Pinterest/
└── YYYY_MM_DD/
    ├── <account_name> p1.jpg
    ├── <account_name> v1.mp4
    ├── Metadata/
    │   └── <account_name> <pin_id>.json
    └── Logs/
        └── Log 1 YYYY_MM_DD.json
```

## Link Statuses

| Status | Meaning |
| --- | --- |
| `SUCCESS` | New media downloaded for the pin. |
| `FORCED` | Archived pin was force-re-downloaded via `!` or `[FORCE]`. |
| `EXISTS` | Already recorded in `DownloadArchive.sqlite3` (skipped offline when pin ID is known, or skipped by `gallery-dl`). |
| `EMPTY` | Valid link returned `0` downloadable items. |
| `DEADLINK` | `404` / not found; excluded from retry passes. |
| `FAILED` / `TIMEOUT` / `HTTP_403` | Transient or access error; triggers connectivity check and retry passes. |

## Configuration

Settings can be adjusted in `src/config.py`:

| Setting | Default | Description |
| --- | --- | --- |
| `SESSION_SIZE` | `75` | Number of links before triggering a session cooldown |
| `MIN_DELAY` / `MAX_DELAY` | `1.0` / `3.0` | Random delay (seconds) between links |
| `MIN_COOLDOWN` / `MAX_COOLDOWN` | `50` / `100` | Random session cooldown duration (seconds) |
| `TIMEOUT_SEC` | `60` | Per-pin `gallery-dl` subprocess timeout (seconds) |
| `MAX_RETRIES` | `3` | Total passes (1 initial pass + retries for failed links) |

