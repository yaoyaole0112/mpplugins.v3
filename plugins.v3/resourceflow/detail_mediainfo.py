"""Site-specific MediaInfo transport helpers without MoviePilot side effects."""

from html import escape
import re
from urllib.parse import urlparse


def mteam_detail_request(site: dict, page_url: str):
    """The M-Team web frontend is a shell. Read its authenticated detail API."""
    parsed = urlparse(page_url)
    host = (parsed.hostname or "").lower()
    root = next((root for root in ("m-team.cc", "m-team.io")
                 if host == root or host.endswith("." + root)), None)
    if not root:
        return None
    match = re.fullmatch(r"/detail/(\d+)/?", parsed.path)
    if not match:
        raise ValueError("馒头详情页缺少种子 ID")
    key = site.get("apikey")
    if not key:
        raise ValueError("馒头站点未配置 API 密钥")
    api = str(site.get("api_domain") or site.get("api_host") or f"api.{root}")
    api_host = urlparse(api if "://" in api else f"//{api}").hostname or ""
    if not (api_host == root or api_host.endswith("." + root)):
        raise ValueError("馒头 API 域名与站点不一致")
    return f"https://{api_host}/api/torrent/detail", {"x-api-key": key}, {"id": match[1]}


def mteam_mediainfo_html(payload: dict) -> str:
    """Extract the API's report without mixing in the torrent description."""
    if not isinstance(payload, dict) or str(payload.get("code")) != "0":
        return ""
    data = payload.get("data")
    if not isinstance(data, dict):
        return ""
    report = data.get("mediainfo")
    if not isinstance(report, str) or not report.strip():
        return ""
    return ('<section><h3>MediaInfo</h3><pre class="mediainfo">'
            + escape(report[:1_000_000]) + "</pre></section>")
