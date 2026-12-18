import os
import subprocess
import time
import urllib.request
import config
import sqlite3
import re

_ARCHIVE_CACHE = {"path": None, "entries": None}
_PIN_ARCHIVE_KEY_RE = re.compile(r'^(pinterest\d+)(?:_.+)?$')


def _normalize_archive_entry(entry):
    if not isinstance(entry, str):
        return entry
    m = _PIN_ARCHIVE_KEY_RE.match(entry)
    return m.group(1) if m else entry


def _get_archived_entries():
    if _ARCHIVE_CACHE["entries"] is not None and _ARCHIVE_CACHE["path"] == config.ARCHIVE_FILE:
        return _ARCHIVE_CACHE["entries"]

    entries = set()
    if os.path.exists(config.ARCHIVE_FILE):
        try:
            conn = sqlite3.connect(config.ARCHIVE_FILE)
            try:
                cursor = conn.cursor()
                entries = {_normalize_archive_entry(row[0]) for row in cursor.execute("SELECT entry FROM archive")}
            finally:
                conn.close()
        except sqlite3.Error:
            entries = set()

    _ARCHIVE_CACHE["path"] = config.ARCHIVE_FILE
    _ARCHIVE_CACHE["entries"] = entries
    return entries

def resolve_url(url):
    if "pin.it" in url.lower():
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
            resp = urllib.request.urlopen(req, timeout=15)
            resolved = resp.geturl()
            resp.close()
            return resolved
        except Exception:
            pass
    return url

def download_url(url, callback=None, force=False):
    start_time = time.time()
    
    actual_url = resolve_url(url)
    match = re.search(r'/pin/(\d+)', actual_url)
    pin_id = match.group(1) if match else None
    archive_key = f"pinterest{pin_id}" if pin_id else None
    archived_entries = _get_archived_entries()
    
    if force:
        if archive_key:
            try:
                conn = sqlite3.connect(config.ARCHIVE_FILE)
                try:
                    cursor = conn.cursor()
                    cursor.execute(
                        "DELETE FROM archive WHERE entry = ? OR entry LIKE ?",
                        (archive_key, f"{archive_key}_%"),
                    )
                    conn.commit()
                finally:
                    conn.close()
                archived_entries.discard(archive_key)
            except Exception:
                pass
    elif archive_key and archive_key in archived_entries:
        return {
            "url": url,
            "status": "EXISTS",
            "items_downloaded": 0,
            "error_message": None,
            "duration": time.time() - start_time
        }
    
    template = "{id}_{num}.{extension}"
    
    cmd = [
        config.GALLERY_DL_PATH,
        "--cookies", config.COOKIE_FILE,
        "--download-archive", config.ARCHIVE_FILE,
        "--directory", config.OUTPUT_BASE,
        "-o", "directory=[\".\"]",
        "-o", "archive-format={id}_{num}",
        "--filename", template,
        "--write-metadata",
        "--sleep-request", "1-3",
        actual_url
    ]
    
    creationflags = 0x08000000 
    
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            creationflags=creationflags
        )
    except FileNotFoundError:
        return {
            "url": url, 
            "status": "FAILED", 
            "items_downloaded": 0, 
            "error_message": f"Binary not found: {config.GALLERY_DL_PATH}", 
            "duration": time.time() - start_time
        }

    items = 0
    skipped_items = 0
    while True:
        line = process.stdout.readline()
        if not line:
            break
        stripped_line = line.strip()
        if stripped_line:
            if stripped_line.startswith('#'):
                skipped_items += 1
            else:
                items += 1
                if callback:
                    callback(items)
                
    try:
        process.wait(timeout=config.TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        return {
            "url": url, 
            "status": "TIMEOUT", 
            "items_downloaded": items, 
            "error_message": f"Timeout after {config.TIMEOUT_SEC}s", 
            "duration": time.time() - start_time
        }
        
    stderr = process.stderr.read()
    rc = process.returncode
    
    if rc == 0:
        if items > 0:
            status = "FORCED" if force else "SUCCESS"
            if archive_key:
                archived_entries.add(archive_key)
        elif skipped_items > 0:
            status = "EXISTS"
            if archive_key:
                archived_entries.add(archive_key)
        else:
            status = "EMPTY"
        error_message = None
    else:
        stderr_lower = stderr.lower()
        if "403" in stderr_lower or "forbidden" in stderr_lower:
            status = "HTTP_403"
        elif "404" in stderr_lower or "not found" in stderr_lower or "notfound" in stderr_lower or "not be found" in stderr_lower:
            status = "DEADLINK"
        else:
            status = "FAILED"
        error_message = stderr.strip() if stderr.strip() else f"Process exited with code {rc}"
        
    return {
        "url": url,
        "status": status,
        "items_downloaded": items,
        "error_message": error_message,
        "duration": time.time() - start_time
    }