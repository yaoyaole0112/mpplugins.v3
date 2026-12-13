"""Validation and canonicalization for the local resource approval ledger."""

import base64
import hashlib
import json
import math
import re
import unicodedata
import zlib


VERSION = 1
POLICY_VERSION = 9
PRIORITY_DETAIL_FIELDS = {
    "fps", "resolution", "effects", "codec", "source", "subtitles", "audio", "3d", "custom",
}
MAX_BYTES = 192 * 1024
MAX_PARTS = 96
PART_SIZE = 2700
REQUEST_PREFIX = "RFQ1"
RESPONSE_PREFIX = "RFA1"
ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
RULE_DEFAULTS = {
    "unknown_policy": "exclude", "inflight_enabled": True, "pack_dedup_enabled": True,
    "pack_policy": "partial", "identity_policy": "defer", "prefer_2160p": True,
}


class LocalApprovalError(Exception):
    """A sanitized, user-visible error without credentials or raw RPC bodies."""


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def encode(value, request_id, response=False):
    if not ID_PATTERN.fullmatch(request_id):
        raise LocalApprovalError("无效的请求编号")
    data = canonical(value).encode()
    if len(data) > MAX_BYTES:
        raise LocalApprovalError("申请批次过大，暂不添加下载")
    body = base64.urlsafe_b64encode(zlib.compress(data)).decode("ascii")
    parts = [body[index:index + PART_SIZE] for index in range(0, len(body), PART_SIZE)]
    if not parts or len(parts) > MAX_PARTS:
        raise LocalApprovalError("申请分片数量过多")
    prefix = RESPONSE_PREFIX if response else REQUEST_PREFIX
    return [f"{prefix} {request_id} {index + 1}/{len(parts)} {part}"
            for index, part in enumerate(parts)]


def parse_part(text, response=False):
    prefix = RESPONSE_PREFIX if response else REQUEST_PREFIX
    if not isinstance(text, str) or len(text) > 3000:
        raise LocalApprovalError("无效的协议消息")
    try:
        head, request_id, position, body = text.split(" ", 3)
        index, count = map(int, position.split("/"))
    except (ValueError, TypeError):
        raise LocalApprovalError("无效的协议分片") from None
    if (head != prefix or not ID_PATTERN.fullmatch(request_id) or not 1 <= index <= count <= MAX_PARTS
            or not 0 < len(body) <= PART_SIZE or not re.fullmatch(r"[A-Za-z0-9_=-]+", body)):
        raise LocalApprovalError("无效的协议分片")
    return request_id, index, count, body


def decode(parts):
    body = "".join(parts)
    if len(body) > PART_SIZE * MAX_PARTS:
        raise LocalApprovalError("协议消息过大")
    try:
        compressed = base64.b64decode(body.encode("ascii"), altchars=b"-_", validate=True)
        inflater = zlib.decompressobj()
        raw = inflater.decompress(compressed, MAX_BYTES + 1)
        if len(raw) > MAX_BYTES or inflater.unconsumed_tail or not inflater.eof or inflater.unused_data:
            raise ValueError()
        return decode_json(raw)
    except (ValueError, TypeError, RecursionError, zlib.error):
        raise LocalApprovalError("无法解码协议消息") from None


def decode_json(raw):
    def invalid_constant(_):
        raise ValueError()

    try:
        if len(raw) > MAX_BYTES:
            raise ValueError()
        value = json.loads(raw, parse_constant=invalid_constant)
        if not isinstance(value, dict):
            raise ValueError()
        stack = [(value, 0)]
        while stack:
            item, depth = stack.pop()
            if depth > 32 or isinstance(item, float) and not math.isfinite(item):
                raise ValueError()
            if isinstance(item, dict):
                stack.extend((child, depth + 1) for child in item.values())
            elif isinstance(item, list):
                stack.extend((child, depth + 1) for child in item)
        return value
    except (ValueError, TypeError, RecursionError):
        raise LocalApprovalError("无法解码协议消息") from None


def _identity_bindings(value):
    if value is None:
        value = {}
    if not isinstance(value, dict) or len(value) > 200:
        raise LocalApprovalError("媒体身份绑定无效")
    result, normalized = {}, {}
    for raw_name, raw_id in value.items():
        if not isinstance(raw_name, str):
            raise LocalApprovalError("媒体身份绑定格式无效")
        name = str(raw_name).strip()
        key = "".join(
            character.casefold()
            for character in unicodedata.normalize("NFKC", name)
            if character.isalnum()
        )
        if (not key or len(name) > 200 or isinstance(raw_id, bool)
                or not re.fullmatch(r"[1-9]\d*", str(raw_id))):
            raise LocalApprovalError("媒体身份绑定格式无效")
        tmdb_id = int(raw_id)
        if tmdb_id >= 2**53:
            raise LocalApprovalError("媒体身份绑定 TMDB ID 超出有效范围")
        if key in normalized and normalized[key] != tmdb_id:
            raise LocalApprovalError("同一身份绑定不能指向不同 TMDB ID")
        normalized[key] = tmdb_id
        result[name] = tmdb_id

    id_aliases = {}
    for name, tmdb_id in result.items():
        match = re.fullmatch(r"(?i)(TMDB|DOUBAN)\s*[:#]?\s*([1-9]\d*)", name)
        if match:
            source, raw_source_id = match.groups()
            source_id = int(raw_source_id)
            if (len(raw_source_id) > 32 or source == "TMDB"
                    and (source_id >= 2**53 or source_id == tmdb_id)):
                raise LocalApprovalError("媒体身份映射的来源或目标 ID 无效")
            if source == "TMDB":
                id_aliases[source_id] = tmdb_id
    for source_id in id_aliases:
        visited = set()
        current = source_id
        while current in id_aliases:
            if current in visited:
                raise LocalApprovalError("TMDB 身份映射不能形成循环")
            visited.add(current)
            current = id_aliases[current]
    return result


def policy(attributes, tolerance, rules=None, identity_aliases=None, movie_identity_aliases=None,
           priority_groups=None, priority_group_fingerprints=None, priority_modes=None,
           priority_detail_fields=None):
    fields = sorted(set(attributes))
    selected_groups = _priority_group_bindings(priority_groups)
    selected_modes = _priority_mode_bindings(priority_groups, priority_modes)
    if priority_detail_fields is None:
        priority_detail_fields = []
    if (not isinstance(priority_detail_fields, (list, tuple))
            or any(not isinstance(field, str) or field not in PRIORITY_DETAIL_FIELDS
                   for field in priority_detail_fields)):
        raise LocalApprovalError("优先级详情补查字段无效")
    detail_fields = sorted(set(priority_detail_fields))
    if len(detail_fields) > len(PRIORITY_DETAIL_FIELDS):
        raise LocalApprovalError("优先级详情补查字段无效")
    if not selected_groups and detail_fields:
        raise LocalApprovalError("未选择优先级规则组时不能配置详情补查字段")
    if not fields and not selected_groups:
        raise LocalApprovalError("共享去重必须选择规格字段或 MoviePilot 优先级规则组")
    if any(field not in {"resolution", "effects", "codec", "source", "fps", "size"}
           for field in fields):
        raise LocalApprovalError("共享去重包含无效规格字段")
    tolerance = float(tolerance)
    if not 0 <= tolerance <= 20:
        raise LocalApprovalError("文件大小容差必须在 0 至 20 之间")
    value = {
        "version": POLICY_VERSION, "attributes": fields, "size_tolerance_pct": tolerance,
        "priority_authority": "local",
        "identity_aliases": _identity_bindings(identity_aliases),
        "movie_identity_aliases": _identity_bindings(movie_identity_aliases),
        "priority_groups": selected_groups,
        "priority_modes": selected_modes,
        "priority_group_fingerprints": _priority_fingerprint_bindings(
            priority_groups, priority_group_fingerprints,
        ),
        "priority_detail_fields": detail_fields,
    }
    if rules is not None:
        if not isinstance(rules, dict) or set(rules) != set(RULE_DEFAULTS):
            raise LocalApprovalError("本机规则资源规则字段不完整，请更新双方插件")
        for field in ("inflight_enabled", "pack_dedup_enabled", "prefer_2160p"):
            if type(rules[field]) is not bool:
                raise LocalApprovalError("本机规则资源规则无效")
        for field, choices in {
            "unknown_policy": ("exclude", "allow"), "pack_policy": ("partial", "exclude"),
            "identity_policy": ("defer", "allow"),
        }.items():
            if rules[field] not in choices:
                raise LocalApprovalError("本机规则资源规则无效")
        value["rules"] = dict(rules)
    return {**value, "revision": digest(value)}


def _priority_group_bindings(value):
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 100:
        raise LocalApprovalError("优先级规则组配置无效")
    result = {}
    for key, name in value.items():
        if (not isinstance(key, str) or not 1 <= len(key) <= 160
                or not isinstance(name, str) or not 1 <= len(name.strip()) <= 100):
            raise LocalApprovalError("优先级规则组配置无效")
        selected_name = name.strip()
        result[selected_name] = selected_name
    return result


def _priority_fingerprint_bindings(groups, value):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise LocalApprovalError("优先级规则组指纹与选择列表不一致")
    if any(not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", str(item))
           for key, item in value.items()):
        raise LocalApprovalError("优先级规则组指纹无效")
    result = {}
    for key, name in (groups or {}).items():
        selected_name = str(name).strip()
        fingerprint = value.get(selected_name) or value.get(key)
        if not isinstance(fingerprint, str):
            raise LocalApprovalError("优先级规则组指纹与选择列表不一致")
        if selected_name in result:
            raise LocalApprovalError("优先级规则组名称重复")
        result[selected_name] = fingerprint
    return result


def _priority_mode_bindings(groups, value):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise LocalApprovalError("优先级仲裁模式与选择列表不一致")
    result = {}
    for key, name in (groups or {}).items():
        selected_name = str(name).strip()
        mode = value.get(selected_name) or value.get(key) or "strict_upgrade"
        if mode not in {"strict_upgrade", "parallel_tiers"}:
            raise LocalApprovalError("优先级仲裁模式无效")
        if selected_name in result and result[selected_name] != mode:
            raise LocalApprovalError("同一优先级规则组不能配置多个仲裁模式")
        result[selected_name] = mode
    for key, mode in value.items():
        if not isinstance(key, str) or not isinstance(mode, str):
            raise LocalApprovalError("优先级仲裁模式无效")
        if mode not in {"strict_upgrade", "parallel_tiers"}:
            raise LocalApprovalError("优先级仲裁模式无效")
        if key not in result and key not in set((groups or {}).values()):
            continue
    return result
