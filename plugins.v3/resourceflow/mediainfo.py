"""Read file-level video evidence from a torrent detail page."""

import re
from pathlib import PurePosixPath
from unicodedata import normalize

from .channel_dedup import parse_video_codec


_MEDIAINFO = re.compile(r"media\s*info|媒体信息|媒體資訊|媒体参数", re.I)
_TRACK = re.compile(
    r"(?P<video>video(?:\s*(?:track|stream))?|视频(?:轨道|轨)?|視訊(?:軌道|軌)?)|"
    r"general|audio(?:\s*(?:track|stream))?|text|menu|image|other|"
    r"概要|常规|音频|音訊|音轨|音軌|字幕|菜单|選單",
    re.I,
)
_FILENAME = re.compile(
    r"(?:complete\s*name|file\s*name|release\s*name|完整名称|完整名稱|文件名)\s*[:：]\s*(.+)",
    re.I,
)
_CODEC = re.compile(r"(?:format|codec\s*id|格式|编码\s*ID|編碼\s*ID)\s*[:：]\s*(.+)", re.I)
_VIDEO_CODEC = re.compile(r"(?:视频编码|視訊編碼|video\s*codec)\s*[:：]\s*(.+)", re.I)
_FPS = re.compile(r"(?:frame\s*rate|帧率|幀率|帧频)\s*[:：]\s*(\d{1,3}(?:\.\d{1,3})?)(?![\d.])", re.I)
_FIELD_NAME = re.compile(
    r"^(?:complete\s*name|file\s*name|release\s*name|format|codec\s*id|frame\s*rate|"
    r"完整名称|完整名稱|文件名|视频编码|視訊編碼|格式|帧率|幀率|帧频)\s*[:：]?$",
    re.I,
)


def media_filename(value: str) -> str:
    return PurePosixPath(normalize("NFKC", value.strip().strip('"')).replace("\\", "/")).name.casefold()


def _video_fields(text: str, labeled: bool) -> dict:
    codecs, rates, names = set(), set(), set()
    track, video_count = None, 0
    text = normalize("NFKC", text).replace("\xa0", " ")
    if re.search(r"DISC INFO:|PLAYLIST REPORT:", text, re.I):
        section = re.search(r"(?ims)^\s*VIDEO:\s*\n(.*?)(?=^\s*(?:AUDIO|SUBTITLES|FILES):|\Z)", text)
        if not section:
            return {}
        streams = [
            line for line in section[1].splitlines()
            if re.search(r"\d+(?:\.\d+)?\s*fps\b", line, re.I)
        ]
        if len(streams) != 1:
            return {}
        rate = float(re.search(r"(\d+(?:\.\d+)?)\s*fps\b", streams[0], re.I)[1])
        if not 10 <= rate <= 240:
            return {}
        result = {"fps": rate}
        if codec := parse_video_codec(streams[0]):
            result["codec"] = codec
        return result
    # Some NexusPHP summaries insert spaces inside Chinese field names.
    text = re.sub(r"(?m)(帧|幀)[ \t]+率(?=\s*[:：\n])", r"\1率", text)
    text = re.sub(r"(?m)文[ \t]*件[ \t]*名(?=\s*[:：\n])", "文件名", text)
    text = re.sub(
        r"(?i)\s+(?=(?:general|video(?:\s*(?:track|stream))?|audio(?:\s*(?:track|stream))?|"
        r"text|menu|image|other|概要|常规|音频|音訊|字幕|菜单|選單)\b)",
        "\n",
        text,
    )
    text = re.sub(
        r"(?i)\s+(?=(?:complete\s*name|file\s*name|format|codec\s*id|frame\s*rate|"
        r"视频编码|視訊編碼|格式|帧率|幀率|帧频)\s*[:：])",
        "\n",
        text,
    )
    raw_lines = [line.strip() for line in re.split(r"[\r\n;；]+", text) if line.strip()]
    lines = []
    index = 0
    while index < len(raw_lines):
        line = raw_lines[index]
        if (_FIELD_NAME.fullmatch(line) and index + 1 < len(raw_lines)
                and not _FIELD_NAME.fullmatch(raw_lines[index + 1])
                and not _TRACK.fullmatch(raw_lines[index + 1])):
            lines.append(f"{line.rstrip(':：')}: {raw_lines[index + 1]}")
            index += 2
            continue
        lines.append(line)
        index += 1
    for line in lines:
        # Rainbow Island pads English field labels with dots, e.g.
        # "Frame.Rate.....: 50.000 FPS".
        padded = re.match(r"^([A-Za-z][A-Za-z .]*?)\.+\s*[:：]\s*(.*)$", line)
        if padded:
            label = re.sub(r"[.\s]+", " ", padded[1]).strip()
            line = f"{label}: {padded[2]}"
        if re.match(r'^(?:音轨|音軌|音频|音訊|audio)\s*(?:#?\d+)?\s*:', line, re.I):
            track = 'other'
            continue
        kind = _TRACK.fullmatch(re.sub(r"\s*#?\s*\d+$", "", line).rstrip(":：").strip())
        if kind:
            track = "video" if kind["video"] else "other"
            video_count += track == "video"
            continue
        if name := _FILENAME.search(line):
            names.add(media_filename(name[1]))
        video_codec = _VIDEO_CODEC.search(line)
        if video_codec and (value := parse_video_codec(video_codec[1])):
            codecs.add(value)
        if track == "video" or (track is None and (labeled or names)):
            if not video_codec:
                codec = _CODEC.search(line)
                if codec and (value := parse_video_codec(codec[1])):
                    codecs.add(value)
            if fps := _FPS.search(line):
                rate = float(fps[1])
                if 10 <= rate <= 240:
                    rates.add(rate)
    if video_count > 1 or len(names) > 1 or (not labeled and not names):
        return {}
    result = {}
    if len(codecs) == 1:
        result["codec"] = codecs.pop()
    if len(rates) == 1:
        result["fps"] = rates.pop()
    if result and names:
        result["filename"] = names.pop()
    return result


def _video_reports(html: str) -> list[dict]:
    """Read independent reports, retaining file identity for multi-file torrents."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup((html or "")[:1_000_000], "html.parser")
    for tag in soup.select("script, style, noscript"):
        tag.decompose()

    # Normalize table fields before extracting reports. Otherwise key/value cells
    # become separate lines and the original table structure is already lost.
    for row in reversed(soup.select("tr")):
        cells = row.find_all(["th", "td"], recursive=False)
        key = cells[0].get_text(" ", strip=True).rstrip(":：") if len(cells) == 2 else ""
        if (_FIELD_NAME.fullmatch(key) and cells[1].get_text(strip=True)
                and not cells[0].find(["table", "tr"])
                and not cells[1].find(["table", "tr"])):
            cells[0].string = f"{key}: {cells[1].get_text(' ', strip=True)}"
            cells[1].decompose()

    labeled = list(soup.select(
        '[id*="mediainfo" i], [class*="mediainfo" i], '
        '[id*="media-info" i], [class*="media-info" i], [data-mediainfo]'
    ))
    # HDFans and similar NexusPHP sites put the visible MediaInfo summary in
    # the cell following a label cell. The label can be wrapped in a heading
    # element, and some layouts use more than two cells in the same row.
    for row in soup.select("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        for index, cell in enumerate(cells[:-1]):
            if not _MEDIAINFO.search(cell.get_text(" ", strip=True)):
                continue
            summary = next(
                (
                    candidate for candidate in cells[index + 1:]
                    if re.search(
                        r"帧\s*率|幀\s*率|帧频|frame\s*rate|视频编码|格式",
                        candidate.get_text(" ", strip=True),
                        re.I,
                    )
                ),
                None,
            )
            if summary is not None:
                labeled.append((summary.get_text("\n", strip=True), True))
    for label in soup.find_all(string=_MEDIAINFO):
        node = label.parent
        # NexusPHP puts the summary in the cell next to MediaInfo/BDInfo.
        cell = label.find_parent(['td', 'th'])
        if cell and _MEDIAINFO.search(cell.get_text(' ', strip=True)):
            summary = cell.find_next_sibling(['td', 'th'])
            if summary and re.search(r'帧\s*率|幀\s*率|帧频|frame\s*rate|视频编码|格式',
                                     summary.get_text(' ', strip=True), re.I):
                labeled.append((summary.get_text("\n", strip=True), True))
                continue
        for _ in range(6):
            if not node:
                break
            text = node.get_text("\n", strip=True)
            has_video_track = re.search(r"(?i)(?:^|\n)(?:video|视频|視訊)\b", text)
            has_video_codec = re.search(r"(?i)(?:视频编码|視訊編碼|video codec)", text)
            has_quality_field = re.search(
                r"(?i)(?:codec|format|frame\s*rate|编码|幀\s*率|帧\s*率)", text
            )
            has_summary = (re.search(r'分辨率|位深|档次|解析度', text)
                           and re.search(r'帧\s*率|幀\s*率|帧频|frame\s*rate', text, re.I))
            if has_quality_field and (has_video_track or has_video_codec or has_summary):
                labeled.append(node)
                break
            node = node.parent
    reports = [
        item if isinstance(item, tuple) else (item.get_text("\n", strip=True), True)
        for item in labeled
    ]
    reports.extend(
        (node.get_text("\n", strip=True), False)
        for node in soup.select(
            "pre, code, textarea, fieldset, details, blockquote, .codemain, "
            ".mi-card__raw, .quote, .quotecontent, .quote-content, .quote-body, "
            ".bbcode_quote, .bbcode_quote_body, .bbcode-blockquote, "
            ".spoiler, .spoiler-content"
        )
    )
    # A single <pre> may contain several complete per-file MediaInfo reports.
    reports = [
        (part, labeled)
        for text, labeled in reports
        for part in re.split(r"(?im)(?=^(?:General|概要|常规)\s*\r?$)", text)
        if part.strip()
    ]
    matches = {
        tuple(sorted(values.items()))
        for text, is_labeled in reports
        if (values := _video_fields(text, is_labeled))
    }
    return [dict(report) for report in sorted(matches, key=repr)]


def parse_mediainfo_video(html: str) -> dict:
    """Return video evidence only when the extracted reports agree."""
    # The visible summary and the hidden original can describe the same file.
    result = {}
    for report in _video_reports(html):
        for key, value in report.items():
            if key in result and result[key] != value:
                return {}
            result[key] = value
    return result


def parse_mediainfo_evidence(html: str) -> dict:
    """Keep separate named file reports when a page describes multiple videos."""
    reports = _video_reports(html)
    merged, conflicts, files = {}, set(), {}
    for report in reports:
        for key, value in report.items():
            if key in merged and merged[key] != value:
                conflicts.add(key)
            merged[key] = value
        if name := report.get("filename"):
            previous = files.get(name)
            if previous is None:
                files[name] = dict(report)
            elif previous:
                if any(key in previous and previous[key] != value for key, value in report.items()):
                    files[name] = {}
                else:
                    previous.update(report)
    if not conflicts:
        return merged
    named = [value for value in files.values() if value]
    return {"files": named} if named else {}
