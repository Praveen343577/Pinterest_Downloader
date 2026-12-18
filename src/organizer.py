import os
import re
import shutil
import json
import subprocess
import urllib.parse
import urllib.request
import config

_MP4_QUALITY_PRIORITY = ("V_1080P", "V_720P", "V_480P", "V_360P")
_HLS_QUALITY_PRIORITY = ("V_HLSV4", "V_HLSV3_MOBILE", "V_HLSV3")
_VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "m4v", "avi"}
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_INVALID_FILENAME_CHARS_RE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')
_MULTISPACE_RE = re.compile(r'\s+')


def sanitize_filename(name, fallback="unknown_user", max_length=80):
    """Sanitize a string so it is safe to use as a Windows/cross-platform filename stem."""
    if not isinstance(name, str):
        return fallback

    cleaned = _INVALID_FILENAME_CHARS_RE.sub("_", name)
    cleaned = _MULTISPACE_RE.sub(" ", cleaned).strip(" .")
    if max_length and len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" .")

    if not cleaned:
        return fallback

    stem = cleaned.split(".")[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        cleaned = f"{cleaned}_"

    return cleaned


def _url_path_lower(url):
    if not isinstance(url, str) or not url:
        return ""
    return urllib.parse.urlparse(url).path.lower()


def _is_mp4_url(url):
    return _url_path_lower(url).endswith(".mp4")


def _is_hls_url(url):
    return _url_path_lower(url).endswith(".m3u8")


def select_carousel_video_url(video_list):
    """Pick the highest-quality MP4 URL from video_list, or fall back to an HLS .m3u8 URL.

    Returns (url, is_hls). Never classifies an HLS playlist as a direct MP4.
    """
    if not isinstance(video_list, dict):
        return None, False

    for qual in _MP4_QUALITY_PRIORITY:
        v_obj = video_list.get(qual)
        url = v_obj.get("url") if isinstance(v_obj, dict) else None
        if _is_mp4_url(url):
            return url, False

    # Fallback: any other MP4 entry sorted by pixel area (width * height) descending
    other_mp4s = []
    for v_obj in video_list.values():
        if not isinstance(v_obj, dict):
            continue
        url = v_obj.get("url")
        if _is_mp4_url(url):
            width = v_obj.get("width") or 0
            height = v_obj.get("height") or 0
            other_mp4s.append((width * height, height, url))
    if other_mp4s:
        other_mp4s.sort(reverse=True)
        return other_mp4s[0][2], False

    for qual in _HLS_QUALITY_PRIORITY:
        v_obj = video_list.get(qual)
        url = v_obj.get("url") if isinstance(v_obj, dict) else None
        if _is_hls_url(url):
            return url, True

    for v_obj in video_list.values():
        if not isinstance(v_obj, dict):
            continue
        url = v_obj.get("url")
        if _is_hls_url(url):
            return url, True

    return None, False


def _cleanup_file(path):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _download_mp4(video_url, dest_path):
    """Stream a direct MP4 URL to dest_path atomically via a temporary file."""
    tmp_path = f"{dest_path}.part"
    try:
        req = urllib.request.Request(video_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as response, open(tmp_path, "wb") as vf:
            shutil.copyfileobj(response, vf)
        if os.path.getsize(tmp_path) == 0:
            _cleanup_file(tmp_path)
            return False
        os.replace(tmp_path, dest_path)
        return True
    except Exception:
        _cleanup_file(tmp_path)
        return False


def _get_ffmpeg_path():
    return getattr(config, "FFMPEG_PATH", None) or shutil.which("ffmpeg")


def _remux_hls_to_mp4(m3u8_url, dest_path):
    """Remux an HLS .m3u8 stream to a valid MP4 file using ffmpeg when available."""
    ffmpeg_path = _get_ffmpeg_path()
    if not ffmpeg_path:
        return False

    tmp_path = f"{dest_path}.part"
    creationflags = 0x08000000 if os.name == "nt" else 0
    cmd = [
        ffmpeg_path,
        "-y",
        "-loglevel", "error",
        "-user_agent", "Mozilla/5.0",
        "-i", m3u8_url,
        "-c", "copy",
        "-movflags", "+faststart",
        "-f", "mp4",
        tmp_path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=getattr(config, "TIMEOUT_SEC", 60),
            creationflags=creationflags,
        )
        if proc.returncode == 0 and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            os.replace(tmp_path, dest_path)
            return True
    except Exception:
        pass

    _cleanup_file(tmp_path)
    return False


def _recover_carousel_videos(json_files):
    """Download missing MP4/HLS carousel slot videos referenced by pin metadata."""
    extra_videos_downloaded = 0
    downloaded_video_ids = set()

    for filename in json_files:
        json_path = os.path.join(config.OUTPUT_BASE, filename)
        if not os.path.isfile(json_path):
            continue

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue

        carousel_data = data.get("carousel_data")
        if not isinstance(carousel_data, dict):
            continue

        for slot in carousel_data.get("carousel_slots") or []:
            videos = slot.get("videos") if isinstance(slot, dict) else None
            if not isinstance(videos, dict):
                continue

            raw_video_id = videos.get("id") or videos.get("node_id")
            if not raw_video_id:
                continue
            video_id = sanitize_filename(str(raw_video_id), fallback="")
            if not video_id or video_id in downloaded_video_ids:
                continue

            video_url, is_hls = select_carousel_video_url(videos.get("video_list"))
            if not video_url:
                continue

            media_filename = f"{video_id}.mp4"
            media_path = os.path.join(config.OUTPUT_BASE, media_filename)
            ok = _remux_hls_to_mp4(video_url, media_path) if is_hls else _download_mp4(video_url, media_path)
            if not ok:
                continue

            synthetic_json_path = os.path.join(config.OUTPUT_BASE, f"{media_filename}.json")
            with open(synthetic_json_path, "w", encoding="utf-8") as sjf:
                json.dump(data, sjf)

            downloaded_video_ids.add(video_id)
            extra_videos_downloaded += 1

    return extra_videos_downloaded


def _extract_creator_names(data):
    """Return (sanitized_account_name, full_name) from the highest-priority attribution object."""
    board = data.get("board") or {}
    entities = (
        data.get("native_creator") or {},
        data.get("closeup_attribution") or {},
        data.get("closeup_unified_attribution") or {},
        data.get("third_party_pin_owner") or {},
        data.get("origin_pinner") or {},
        data.get("pinner") or {},
        board.get("owner") or {},
    )
    for entity in entities:
        if isinstance(entity, dict) and entity.get("username"):
            raw_username = entity.get("username")
            account_name = sanitize_filename(raw_username)
            full_name = entity.get("full_name") or raw_username
            return account_name, full_name
    return "unknown_user", None


def organize_metadata():
    json_files = [f for f in os.listdir(config.OUTPUT_BASE) if f.endswith(".json")]
    extra_videos_downloaded = _recover_carousel_videos(json_files)

    extracted_metadata = []
    processed_pin_ids = set()
    os.makedirs(config.METADATA_DIR, exist_ok=True)

    used_base_names = {
        os.path.splitext(f)[0]
        for f in os.listdir(config.OUTPUT_BASE)
        if os.path.isfile(os.path.join(config.OUTPUT_BASE, f)) and not f.endswith(".json")
    }

    for filename in os.listdir(config.OUTPUT_BASE):
        if not filename.endswith(".json"):
            continue
        json_path = os.path.join(config.OUTPUT_BASE, filename)
        if not os.path.isfile(json_path):
            continue

        media_filename = filename[:-5]
        media_path = os.path.join(config.OUTPUT_BASE, media_filename)

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue

        account_name, full_name = _extract_creator_names(data)
        board = data.get("board") or {}
        ext = media_filename.rsplit(".", 1)[-1].lower() if "." in media_filename else "unknown"
        ext = sanitize_filename(ext, fallback="unknown", max_length=16)

        pin_id = data.get("id")
        new_entry = {
            "pin_id": pin_id,
            "username": full_name,
            "account_name": account_name,
            "board_name": board.get("name"),
            "board_url": board.get("url"),
            "title": data.get("grid_title") or data.get("title") or data.get("seo_title"),
            "description": data.get("description") or data.get("closeup_description"),
            "file_type": [ext],
            "repin_count": data.get("repin_count"),
            "created_at": data.get("created_at"),
        }

        existing_entry = next((entry for entry in extracted_metadata if entry.get("pin_id") == pin_id), None)
        if existing_entry:
            if ext not in existing_entry["file_type"]:
                existing_entry["file_type"].append(ext)
        else:
            extracted_metadata.append(new_entry)

        type_prefix = "v" if ext in _VIDEO_EXTENSIONS else "p"
        seq_num = 1
        new_base_name = f"{account_name} {type_prefix}{seq_num}"
        while new_base_name in used_base_names:
            seq_num += 1
            new_base_name = f"{account_name} {type_prefix}{seq_num}"

        used_base_names.add(new_base_name)
        new_media_path = os.path.join(config.OUTPUT_BASE, f"{new_base_name}.{ext}")

        if os.path.exists(media_path):
            os.replace(media_path, new_media_path)

        if pin_id and pin_id not in processed_pin_ids:
            processed_pin_ids.add(pin_id)
            safe_pin_id = sanitize_filename(str(pin_id), fallback="unknown_id")
            new_json_filename = f"{account_name} {safe_pin_id}.json"
            dst_json_path = os.path.join(config.METADATA_DIR, new_json_filename)
            shutil.move(json_path, dst_json_path)
        else:
            _cleanup_file(json_path)

    return extracted_metadata, extra_videos_downloaded
