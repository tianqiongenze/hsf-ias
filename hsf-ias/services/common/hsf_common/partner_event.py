# -*- coding: utf-8 -*-
"""HSF 伙伴事件契约 v1.0（WP-6 受控集成层：纯校验 + 投影，零 IO）。

边界依据：docs/05 §12.1/§12.2（外部项目不得直写 HSF DB、Federation 仅内部）、
ADR-HSF-029 §4~§6（伙伴数据走版本化 adapter；媒体留在对方对象存储；外部模型结果
不得直接触发泵/农机/施药）、docs/06 §12.2 WP-6。

本模块是**契约校验器与告警投影器**，不是线上端点：不建 receiver、不写库、不开
topic、不加 Secret/port。生产启用仍受 docs/05 §12.2「Required controls」六项与
docs/06 §12.5 release gate 约束。投影目标为既有冻结契约 hsf_biz.alert_record
（docs/04/iot repo DDL），列宽与幂等键按 CONVENTIONS §2.3/§2.10 硬校验。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

CONTRACT_VERSIONS = frozenset({"1.0"})
ENVELOPE_FIELDS = ("contractVersion", "eventId", "sourceSystem", "eventType", "occurredAt",
                   "countyCode", "villageCode", "parcelCode", "severity", "confidence",
                   "model", "evidence", "payload")
OPTIONAL_FIELDS = frozenset({"parcelCode", "payload"})

MAX_BODY_BYTES = 32768
MAX_ID_LEN = 64
MAX_TEXT_LEN = 128
MAX_EVIDENCE_ITEMS = 16
MAX_PAYLOAD_DEPTH = 4
MAX_FUTURE_SKEW_S = 300.0
DEFAULT_MAX_AGE_S = 86400.0
# 长度上限单一来源：docs/05 §12 与 scripts/conformance.py 都从这里取值，脚本侧不得再写死数字
MAX_EVENT_TYPE_LEN = 64
MAX_COUNTY_CODE_LEN = 12
MAX_VILLAGE_CODE_LEN = 16

# alert_record 冻结列宽（超界必须拒绝，不得静默截断）
COLUMN_LIMITS = {"sensor_code": 20, "rule_code": 16, "metric": 16,
                 "village_code": 16, "parcel_code": 20}
TRIG_VALUE_MAX = 9_999_999.999          # DECIMAL(10,3)

SENSOR_CODE_PREFIX = "PE-"              # 合成源标识，沿用 RS-<scene> 既有口径
# alert_record.trig_time 的落库口径（DATETIME 无时区，全表按容器本地 naive）
ALERT_TRIG_TIME_CONVENTION = "local-naive(A-04-3, 容器 TZ=Asia/Shanghai)"
PARCEL_CODE_RE = re.compile(r"^L\d{9,17}$")
COUNTY_CODE_RE = re.compile(r"^\d{6}$")
VILLAGE_CODE_RE = re.compile(r"^\d{9,12}$")
ASSET_REF_RE = re.compile(r"^[A-Za-z0-9_\-:.]{8,128}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
EVENT_TYPE_RE = re.compile(r"^[A-Z][A-Za-z0-9]{2,63}$")

APPROVED_MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/tiff", "video/mp4"})
# 媒体字节与控制意图一律不得进入事件体（docs/05 §12.2 controls 3/6、ADR-029 §6）
DISALLOWED_PAYLOAD_KEYS = frozenset({
    "sql", "query", "statement", "ddl", "topic", "mqtttopic", "publish", "command", "cmd",
    "actuate", "valve", "pump", "spray", "dosage", "credential", "secret", "token",
    "password", "apikey", "rawimage", "imagebase64", "videobytes", "bytes", "blob",
    "data", "file", "path", "abspath", "localpath",
})
# 控制/发布意图键（外部模型结果不得触发执行，ADR-HSF-029 §6）——键名归一化后比对
CONTROL_INTENT_KEYS = frozenset({
    "command", "cmd", "actuate", "valve", "pump", "spray", "dosage", "topic", "mqtttopic",
    "publish", "sql", "statement", "ddl",
})


class ContractError(Exception):
    """契约校验异常（携带稳定错误码，供 adapter 映射为 4xx 与审计）。"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class EventTypeSpec:
    """已登记的 eventType 规格：HSF 侧告警语义映射 + 复核阈值。"""
    name: str
    rule_code: str
    metric: str
    severities: frozenset
    source_system: str
    review_below: float = 0.0
    requires_parcel: bool = False


@dataclass(frozen=True)
class Principal:
    """已核准的非人类主体：body 里的 sourceSystem 只是声明，授权以此为准。"""
    source_system: str
    allowed_event_types: frozenset
    county_codes: frozenset = field(default_factory=frozenset)
    village_codes: frozenset = field(default_factory=frozenset)
    parcel_codes: frozenset = field(default_factory=frozenset)
    parcel_scope_open: bool = False


def parse_occurred_at(text) -> datetime:
    """ISO-8601 且必须带显式偏移；naive 时间与不可解析文本一律拒绝（controls 2）。"""
    if not isinstance(text, str) or not text.strip():
        raise ContractError("E_TIME_FORMAT", "occurredAt 缺失或非字符串")
    normalized = text.strip()
    if normalized.endswith(("z", "Z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(normalized)
    except ValueError:
        raise ContractError("E_TIME_FORMAT", f"occurredAt 不可解析: {text}") from None
    if moment.tzinfo is None or moment.tzinfo.utcoffset(moment) is None:
        raise ContractError("E_TIME_FORMAT", "occurredAt 必须带显式时区偏移")
    return moment.astimezone(timezone.utc)


def _require(condition: bool, code: str, detail: str = "") -> None:
    if not condition:
        raise ContractError(code, detail)


def _check_unknown_fields(raw: dict) -> None:
    unknown = sorted(set(raw) - set(ENVELOPE_FIELDS))
    _require(not unknown, "E_UNKNOWN_FIELD", ",".join(unknown))


def _depth(value: object) -> int:
    if isinstance(value, dict):
        return 1 + max([_depth(v) for v in value.values()] or [0])
    if isinstance(value, list):
        return 1 + max([_depth(v) for v in value] or [0])
    return 0


def _scan_payload_keys(node: object) -> list:
    hits = []
    if isinstance(node, dict):
        for key, value in node.items():
            if str(key).lower().replace("_", "") in DISALLOWED_PAYLOAD_KEYS:
                hits.append(str(key))
            hits.extend(_scan_payload_keys(value))
    elif isinstance(node, list):
        for item in node:
            hits.extend(_scan_payload_keys(item))
    return hits


def _bounded_text(value, field_name: str, limit: int = MAX_TEXT_LEN) -> str:
    _require(isinstance(value, str), f"E_TYPE_{field_name}", f"{field_name} 必须是字符串")
    text = value.strip()
    _require(0 < len(text) <= limit, f"E_LEN_{field_name}", f"{field_name} 长度须 1~{limit}")
    return text


def validate_envelope(raw, *, principal: Principal, spec_lookup=None, seen_keys=None,
                      now_epoch: float, max_age_s: float = DEFAULT_MAX_AGE_S,
                      max_body_bytes: int = MAX_BODY_BYTES) -> dict:
    """校验一条伙伴事件并返回可审计的规范化结果。

    返回 {"status": ACCEPTED|DUPLICATE, "review_required": bool, "normalized": {...},
          "dedup_key": str, "spec": EventTypeSpec}；任何不合规抛 ContractError。
    seen_keys 为可变集合（(principal,eventId) 幂等），命中即 DUPLICATE 且不重复入库。"""
    _require(isinstance(raw, dict), "E_BODY_SHAPE", "事件体必须是 JSON object")
    encoded = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _require(len(encoded) <= max_body_bytes, "E_BODY_TOO_LARGE",
             f"{len(encoded)} > {max_body_bytes}")
    _check_unknown_fields(raw)
    _require(str(raw.get("contractVersion")) in CONTRACT_VERSIONS, "E_VERSION",
             f"contractVersion 必须是 {sorted(CONTRACT_VERSIONS)}")

    event_id = _bounded_text(raw.get("eventId"), "eventId", MAX_ID_LEN)
    declared_source = _bounded_text(raw.get("sourceSystem"), "sourceSystem", MAX_ID_LEN)
    _require(declared_source == principal.source_system, "E_SOURCE_MISMATCH",
             f"body sourceSystem={declared_source} 与已认证主体 "
             f"{principal.source_system} 不一致（body 不作为身份来源）")

    event_type = _bounded_text(raw.get("eventType"), "eventType", MAX_EVENT_TYPE_LEN)
    _require(EVENT_TYPE_RE.match(event_type) is not None, "E_TYPE_FORMAT", event_type)
    dedup_key = f"{principal.source_system}:{event_id}"
    if seen_keys is not None and dedup_key in seen_keys:
        return {"status": "DUPLICATE", "review_required": False, "dedup_key": dedup_key,
                "normalized": {"eventId": event_id, "sourceSystem": principal.source_system},
                "spec": None}
    _require(event_type in principal.allowed_event_types, "E_TYPE_UNREGISTERED", event_type)
    spec = (spec_lookup or {}).get(event_type) if isinstance(spec_lookup, dict) else spec_lookup
    _require(isinstance(spec, EventTypeSpec), "E_TYPE_UNREGISTERED",
             f"{event_type} 无已登记规格")
    _require(spec.source_system == principal.source_system, "E_TYPE_FOREIGN",
             f"{event_type} 不属于该主体")

    moment = parse_occurred_at(raw.get("occurredAt"))
    moment_epoch = moment.timestamp()
    _require(moment_epoch - now_epoch <= MAX_FUTURE_SKEW_S, "E_TIME_FUTURE",
             f"occurredAt 超出未来容忍 {MAX_FUTURE_SKEW_S}s")
    _require(now_epoch - moment_epoch <= max_age_s, "E_TIME_STALE",
             f"occurredAt 超过新鲜度窗口 {max_age_s}s")

    county = _bounded_text(raw.get("countyCode"), "countyCode", MAX_COUNTY_CODE_LEN)
    village = _bounded_text(raw.get("villageCode"), "villageCode", MAX_VILLAGE_CODE_LEN)
    _require(COUNTY_CODE_RE.match(county) is not None, "E_CODE_COUNTY", county)
    _require(VILLAGE_CODE_RE.match(village) is not None, "E_CODE_VILLAGE", village)
    _require(not principal.county_codes or county in principal.county_codes, "E_SCOPE_COUNTY",
             county)
    _require(not principal.village_codes or village in principal.village_codes, "E_SCOPE_VILLAGE",
             village)

    parcel = str(raw.get("parcelCode") or "").strip()
    _require(len(parcel) <= COLUMN_LIMITS["parcel_code"], "E_LEN_parcel_code", parcel)
    if parcel:
        _require(PARCEL_CODE_RE.match(parcel) is not None, "E_CODE_PARCEL", parcel)
        _require(principal.parcel_scope_open or not principal.parcel_codes
                 or parcel in principal.parcel_codes, "E_SCOPE_PARCEL", parcel)
    else:
        _require(not spec.requires_parcel, "E_SCOPE_PARCEL", f"{spec.name} 必须带地块编码")

    severity = _bounded_text(raw.get("severity"), "severity", 16)
    _require(severity in spec.severities, "E_SEVERITY", f"{severity} 不在 {sorted(spec.severities)}")

    confidence = raw.get("confidence")
    _require(isinstance(confidence, (int, float)) and not isinstance(confidence, bool),
             "E_CONFIDENCE_TYPE", "confidence 必须是数值")
    _require(confidence == confidence and -1e-9 <= float(confidence) <= 1.0 + 1e-9,
             "E_CONFIDENCE_RANGE", str(confidence))

    model = raw.get("model")
    _require(isinstance(model, dict), "E_MODEL", "model 必须是对象")
    model_name = _bounded_text(model.get("name"), "model.name", MAX_TEXT_LEN)
    model_version = _bounded_text(model.get("version"), "model.version", MAX_TEXT_LEN)
    _require(model_version not in ("latest", "master", "main", "dev"), "E_MODEL_MUTABLE",
             f"model.version 必须是不可变版本，收到 {model_version}")

    evidence = raw.get("evidence")
    _require(isinstance(evidence, list), "E_EVIDENCE_TYPE", "evidence 必须是数组")
    _require(len(evidence) <= MAX_EVIDENCE_ITEMS, "E_EVIDENCE_COUNT", str(len(evidence)))
    checked_evidence = []
    for item in evidence:
        _require(isinstance(item, dict), "E_EVIDENCE_ITEM", "evidence 元素必须是对象")
        _require(not (set(item) - {"assetId", "sha256", "mediaType"}), "E_EVIDENCE_FIELDS",
                 ",".join(sorted(set(item) - {"assetId", "sha256", "mediaType"})))
        asset_id = _bounded_text(item.get("assetId"), "assetId", 128)
        _require(ASSET_REF_RE.match(asset_id) is not None, "E_EVIDENCE_REF",
                 f"assetId 必须是不透明引用（禁 URL/路径/空格）：{asset_id}")
        digest = _bounded_text(item.get("sha256"), "sha256", 64)
        _require(SHA256_RE.match(digest) is not None, "E_EVIDENCE_DIGEST", digest)
        media = _bounded_text(item.get("mediaType"), "mediaType", 64)
        _require(media in APPROVED_MEDIA_TYPES, "E_MEDIA_TYPE", media)
        checked_evidence.append({"assetId": asset_id, "sha256": digest, "mediaType": media})

    payload = raw.get("payload") or {}
    _require(isinstance(payload, dict), "E_PAYLOAD_TYPE", "payload 必须是对象")
    _require(_depth(payload) <= MAX_PAYLOAD_DEPTH, "E_PAYLOAD_DEPTH", str(_depth(payload)))
    hits = _scan_payload_keys(payload)
    normalized_hits = {h.lower().replace("_", "") for h in hits}
    _require(not normalized_hits,
             "E_CONTROL_INTENT" if normalized_hits & CONTROL_INTENT_KEYS
             else "E_PAYLOAD_KEY_FORBIDDEN", ",".join(sorted(set(hits))))

    normalized = {
        "contractVersion": str(raw["contractVersion"]), "eventId": event_id,
        "sourceSystem": principal.source_system, "eventType": spec.name,
        "occurredAt": moment.isoformat(), "occurredAtEpoch": moment_epoch,
        "countyCode": county, "villageCode": village, "parcelCode": parcel or None,
        "severity": severity, "confidence": round(float(confidence), 4),
        "model": {"name": model_name, "version": model_version},
        "evidence": checked_evidence, "payload": payload,
    }
    if seen_keys is not None:
        seen_keys.add(dedup_key)
    return {"status": "ACCEPTED", "review_required": float(confidence) < spec.review_below,
            "dedup_key": dedup_key, "normalized": normalized, "spec": spec}


def trig_time_text(moment_utc: datetime) -> str:
    """alert_record.trig_time 的落库形态：本地 naive（A-04-3，容器 TZ=Asia/Shanghai）。

    与 iot `repo._naive()` 同一规则——表内既有行全部是"容器本地 naive"，投影若写
    UTC naive 会在全表内造成 8 小时混编，破坏 `uk_rule_reading` 去重窗与告警时序视图。
    TiDB DATETIME 无时区，因此这里输出的不是"绝对时刻"，而是与写入进程 TZ 绑定的口径。"""
    return moment_utc.astimezone().replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")


def to_alert_projection(normalized: dict, spec: EventTypeSpec) -> dict:
    """投影到既有冻结告警契约 hsf_biz.alert_record（幂等键 uk_rule_reading）。

    只做字段映射与列宽/值域硬校验：外部事件不会因为投影而自动触发任何控制。
    trig_value 取 confidence（0~1）；现场量纲由具体 adapter 合同另行约定。
    trig_time 按 `trig_time_text()` 的本地 naive 口径，与同表既有行一致。"""
    sensor_code = f"{SENSOR_CODE_PREFIX}{spec.source_system}"[:COLUMN_LIMITS["sensor_code"]]
    projection = {
        "sensor_code": sensor_code, "rule_code": spec.rule_code, "metric": spec.metric,
        "trig_value": round(float(normalized["confidence"]), 3),
        "trig_time": trig_time_text(parse_occurred_at(normalized["occurredAt"])),
        "village_code": normalized["villageCode"], "parcel_code": normalized["parcelCode"],
        "state": "OPEN",
    }
    _require(len(projection["sensor_code"]) <= COLUMN_LIMITS["sensor_code"], "E_PROJ_WIDTH",
             "sensor_code")
    _require(len(projection["rule_code"]) <= COLUMN_LIMITS["rule_code"], "E_PROJ_WIDTH",
             "rule_code")
    _require(len(projection["metric"]) <= COLUMN_LIMITS["metric"], "E_PROJ_WIDTH", "metric")
    _require(len(projection["village_code"]) <= COLUMN_LIMITS["village_code"], "E_PROJ_WIDTH",
             "village_code")
    _require(projection["parcel_code"] is None
             or len(projection["parcel_code"]) <= COLUMN_LIMITS["parcel_code"],
             "E_PROJ_WIDTH", "parcel_code")
    _require(abs(projection["trig_value"]) <= TRIG_VALUE_MAX, "E_PROJ_RANGE", "trig_value")
    return projection


def alert_insert_tuple(projection: dict) -> tuple:
    """与 insert_alerts 同列序的元组（供 adapter 侧复用既有 INSERT IGNORE 语句）。"""
    return (projection["sensor_code"], projection["rule_code"], projection["metric"],
            projection["trig_value"], projection["trig_time"], projection["village_code"],
            projection["parcel_code"])


def contract_manifest() -> dict:
    """契约自述（供 docs/05 §12 与外部团队离线自检，与 JSON Schema 双向核对）。

    这里列出的每个数字都是校验器的实际生效值，也是 `contracts/partner_event_v1.0.baseline.json`
    指纹的输入：放宽任一上限都会改变指纹，从而被 `scripts/conformance.py fingerprint` 拦住。
    只在此处发布常量，脚本侧不得复制数字（否则又造出第二套事实源）。"""
    return {
        "contractVersion": sorted(CONTRACT_VERSIONS), "fields": list(ENVELOPE_FIELDS),
        "optionalFields": sorted(OPTIONAL_FIELDS), "maxBodyBytes": MAX_BODY_BYTES,
        "maxEvidenceItems": MAX_EVIDENCE_ITEMS, "maxPayloadDepth": MAX_PAYLOAD_DEPTH,
        "lengthLimits": {"identifier": MAX_ID_LEN, "text": MAX_TEXT_LEN,
                         "eventType": MAX_EVENT_TYPE_LEN, "countyCode": MAX_COUNTY_CODE_LEN,
                         "villageCode": MAX_VILLAGE_CODE_LEN},
        "maxFutureSkewSeconds": MAX_FUTURE_SKEW_S, "defaultMaxAgeSeconds": DEFAULT_MAX_AGE_S,
        "trigValueMax": TRIG_VALUE_MAX, "sensorCodePrefix": SENSOR_CODE_PREFIX,
        "approvedMediaTypes": sorted(APPROVED_MEDIA_TYPES),
        "disallowedPayloadKeys": sorted(DISALLOWED_PAYLOAD_KEYS),
        "controlIntentKeys": sorted(CONTROL_INTENT_KEYS),
        "columnLimits": dict(COLUMN_LIMITS), "errorCodes": sorted(ERROR_CODES),
        "trigTimeZone": ALERT_TRIG_TIME_CONVENTION,
    }


ERROR_CODES = frozenset({
    "E_BODY_SHAPE", "E_BODY_TOO_LARGE", "E_UNKNOWN_FIELD", "E_VERSION", "E_TYPE_eventId",
    "E_LEN_eventId", "E_TYPE_sourceSystem", "E_LEN_sourceSystem", "E_SOURCE_MISMATCH",
    "E_TYPE_eventType", "E_LEN_eventType", "E_TYPE_FORMAT", "E_TYPE_UNREGISTERED",
    "E_TYPE_FOREIGN", "E_TIME_FORMAT", "E_TIME_FUTURE", "E_TIME_STALE",
    "E_TYPE_countyCode", "E_LEN_countyCode", "E_TYPE_villageCode", "E_LEN_villageCode",
    "E_CODE_COUNTY", "E_CODE_VILLAGE", "E_CODE_PARCEL",
    "E_SCOPE_COUNTY", "E_SCOPE_VILLAGE", "E_SCOPE_PARCEL", "E_LEN_parcel_code",
    "E_SEVERITY", "E_TYPE_severity", "E_LEN_severity", "E_CONFIDENCE_TYPE",
    "E_CONFIDENCE_RANGE", "E_MODEL", "E_MODEL_MUTABLE",
    "E_EVIDENCE_COUNT", "E_EVIDENCE_ITEM", "E_EVIDENCE_FIELDS", "E_EVIDENCE_TYPE",
    "E_EVIDENCE_REF", "E_EVIDENCE_DIGEST", "E_MEDIA_TYPE", "E_TYPE_assetId", "E_LEN_assetId",
    "E_TYPE_sha256", "E_LEN_sha256", "E_TYPE_mediaType", "E_LEN_mediaType",
    "E_TYPE_model.name", "E_LEN_model.name", "E_TYPE_model.version", "E_LEN_model.version",
    "E_PAYLOAD_TYPE", "E_PAYLOAD_DEPTH", "E_PAYLOAD_KEY_FORBIDDEN", "E_CONTROL_INTENT",
    "E_PROJ_WIDTH", "E_PROJ_RANGE",
})
