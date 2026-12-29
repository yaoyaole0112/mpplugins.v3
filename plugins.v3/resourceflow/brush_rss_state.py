"""Helpers for detecting gaps in per-site RSS windows."""

from datetime import datetime, timezone
import json
import re


def pubdate_value(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(text.replace("T", " "), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def identity_keys(torrent):
    keys = []
    for field in ("hash", "info_hash", "torrent_hash"):
        value = str(getattr(torrent, field, "") or "").strip()
        if value:
            keys.append(f"{field}:{value.casefold()}")
    for field in ("page_url", "enclosure", "download_url"):
        value = str(getattr(torrent, field, "") or "").strip()
        if value:
            keys.append(f"{field}:{value}")
    title = re.sub(r"\s+", " ", str(getattr(torrent, "title", "") or "")).strip().casefold()
    size = str(getattr(torrent, "size", "") or "").strip().casefold()
    pubdate = pubdate_value(getattr(torrent, "pubdate", None))
    if title:
        keys.append(f"title:{title}|{size}|{pubdate.isoformat() if pubdate else ''}")
    if not keys:
        values = (
            str(getattr(torrent, "site_name", "") or ""),
            str(getattr(torrent, "title", "") or ""),
            str(getattr(torrent, "size", "") or ""),
            str(getattr(torrent, "pubdate", "") or ""),
        )
        keys.append("fallback:" + json.dumps(values, ensure_ascii=False, separators=(",", ":")))
    return tuple(dict.fromkeys(keys))


def identity_key(torrent):
    return identity_keys(torrent)[0]


def gap_reason(state, torrents):
    if not isinstance(state, dict) or not state or not torrents:
        return None
    previous_keys = state.get("newest_keys")
    if not isinstance(previous_keys, list):
        legacy_key = state.get("newest_key")
        previous_keys = [legacy_key] if legacy_key else []
    previous_time = pubdate_value(state.get("newest_pubdate"))
    current_keys = {
        key
        for torrent in torrents
        for key in identity_keys(torrent)
    }
    current_dates = [
        parsed
        for torrent in torrents
        if (parsed := pubdate_value(getattr(torrent, "pubdate", None)))
    ]
    if previous_keys and not current_keys.intersection(previous_keys) and previous_time and current_dates:
        if min(current_dates) >= previous_time:
            return "RSS 当前最旧发布时间已达到或晚于上次水位，疑似存在条数窗口漏段"
    return None


def safety_sweep_due(state, now, interval, retry_interval=0):
    if not isinstance(state, dict):
        return False
    try:
        last_success = float(state.get("last_browse_at") or 0)
        first_seen = float(state.get("first_seen_at") or 0)
        last_attempt = float(state.get("last_browse_attempt_at") or 0)
    except (TypeError, ValueError):
        return False
    if not last_success and not first_seen and not last_attempt:
        return True
    if last_attempt and now - last_attempt < retry_interval:
        return False
    if last_attempt and not last_success:
        return True
    last_sweep = last_success or first_seen
    return now - last_sweep >= interval


def sweep_retry_allowed(state, now, retry_interval):
    if not isinstance(state, dict):
        return True
    try:
        last_attempt = float(state.get("last_browse_attempt_at") or 0)
    except (TypeError, ValueError):
        return True
    return not last_attempt or now - last_attempt >= retry_interval
