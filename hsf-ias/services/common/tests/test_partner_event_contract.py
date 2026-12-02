# -*- coding: utf-8 -*-
"""WP-6 伙伴事件契约一致性测试向量（docs/05 §12.2/§12.3 验收口径的可执行版本）。

覆盖：身份/授权、跨 scope 拒绝、契约版本、重复/重放、来源可溯、媒体与凭据拒收、
控制意图拒收、载荷上限、告警投影列宽，以及 JSON Schema 与校验器的双向同步。
"""
import ast
import json
import pathlib
from datetime import datetime, timezone

import pytest

from hsf_common import partner_event as pe

SCHEMA_PATH = pathlib.Path(pe.__file__).parent / "contracts" / "partner_event_v1.0.schema.json"
NOW = pe.parse_occurred_at("2026-11-30T09:00:00+08:00").timestamp()

SPEC = pe.EventTypeSpec(name="PestDetectionCreated", rule_code="RULE_PEST_AI",
                        metric="pest_index", severities=frozenset({"LOW", "MEDIUM", "HIGH"}),
                        source_system="ai-pest-edge", review_below=0.75, requires_parcel=True)
PRINCIPAL = pe.Principal(source_system="ai-pest-edge",
                         allowed_event_types=frozenset({"PestDetectionCreated"}),
                         county_codes=frozenset({"350121"}),
                         village_codes=frozenset({"350121101"}),
                         parcel_codes=frozenset({"L350121101001"}))
EVIDENCE = [{"assetId": "evt-2026-11-30-0001-a", "sha256": "a" * 64, "mediaType": "image/jpeg"}]
DELETE = object()


def event(**over):
    base = {"contractVersion": "1.0", "eventId": "evt-0001", "sourceSystem": "ai-pest-edge",
            "eventType": "PestDetectionCreated", "occurredAt": "2026-11-30T09:00:00+08:00",
            "countyCode": "350121", "villageCode": "350121101",
            "parcelCode": "L350121101001", "severity": "HIGH", "confidence": 0.91,
            "model": {"name": "pest-yolo-cpu", "version": "1.4.2"}, "evidence": EVIDENCE,
            "payload": {"trapCount": 12}}
    for key, value in over.items():
        if value is DELETE:
            base.pop(key, None)
        else:
            base[key.replace("__", "-")] = value
    return base


def validate(raw=None, **over):
    kwargs = {"principal": over.pop("principal", PRINCIPAL), "spec_lookup": SPEC,
              "seen_keys": over.pop("seen_keys", set()), "now_epoch": NOW}
    kwargs.update(over)
    return pe.validate_envelope(raw if raw is not None else event(), **kwargs)


def code_of(fn, *args, **kwargs):
    with pytest.raises(pe.ContractError) as excinfo:
        fn(*args, **kwargs)
    return excinfo.value.code


# ── 正向 ────────────────────────────────────────────────────────────────
def test_accepted_full_envelope():
    out = validate()
    assert out["status"] == "ACCEPTED"
    assert out["review_required"] is False
    assert out["dedup_key"] == "ai-pest-edge:evt-0001"
    assert out["normalized"]["parcelCode"] == "L350121101001"
    assert out["normalized"]["model"]["version"] == "1.4.2"


def test_accepted_without_optional_fields():
    out = validate(event(payload=DELETE))
    assert out["status"] == "ACCEPTED"
    assert out["normalized"]["parcelCode"] == "L350121101001"


def test_zulu_offset_accepted():
    assert validate(event(occurredAt="2026-11-30T01:00:00Z"))["status"] == "ACCEPTED"


def test_low_confidence_requires_review():
    assert validate(event(confidence=0.40))["review_required"] is True


def test_parcel_optional_when_spec_allows():
    spec = pe.EventTypeSpec(name="PestDetectionCreated", rule_code="RULE_PEST_AI",
                            metric="pest_index", severities=SPEC.severities,
                            source_system="ai-pest-edge", requires_parcel=False)
    out = validate(event(parcelCode=""), spec_lookup=spec)
    assert out["normalized"]["parcelCode"] is None


# ── 身份 / 授权 / scope ───────────────────────────────────────────────────
def test_body_source_is_not_identity():
    assert code_of(validate, event(sourceSystem="other-tenant")) == "E_SOURCE_MISMATCH"


def test_unregistered_event_type_denied():
    assert code_of(validate, event(eventType="ErpStockChangeRecorded")) == "E_TYPE_UNREGISTERED"


def test_foreign_spec_denied():
    foreign = pe.EventTypeSpec(name="PestDetectionCreated", rule_code="RULE_X", metric="pest_index",
                               severities=SPEC.severities, source_system="video-edge-2",
                               requires_parcel=False)
    assert code_of(validate, spec_lookup=foreign) == "E_TYPE_FOREIGN"


@pytest.mark.parametrize("field,expected", [
    ("countyCode", "E_SCOPE_COUNTY"), ("villageCode", "E_SCOPE_VILLAGE"),
    ("parcelCode", "E_SCOPE_PARCEL")])
def test_cross_scope_denied(field, expected):
    bad = {"countyCode": "350122", "villageCode": "350121102", "parcelCode": "L350121101999"}
    assert code_of(validate, event(**{field: bad[field]})) == expected


def test_open_parcel_scope_allows_unlisted_parcel():
    principal = pe.Principal(source_system="ai-pest-edge",
                             allowed_event_types=PRINCIPAL.allowed_event_types,
                             county_codes=PRINCIPAL.county_codes,
                             village_codes=PRINCIPAL.village_codes,
                             parcel_codes=frozenset(), parcel_scope_open=True)
    assert validate(event(), principal=principal)["status"] == "ACCEPTED"


def test_missing_parcel_when_required():
    assert code_of(validate, event(parcelCode="")) == "E_SCOPE_PARCEL"


def test_malformed_codes_rejected():
    for field, value, expected in (
            ("countyCode", "35-01", "E_CODE_COUNTY"), ("villageCode", "350", "E_CODE_VILLAGE"),
            ("parcelCode", "P350121101001", "E_CODE_PARCEL")):
        assert code_of(validate, event(**{field: value})) == expected


# ── 版本 / 结构 ───────────────────────────────────────────────────────────
def test_unknown_field_rejected():
    assert code_of(validate, event(extraField="x")) == "E_UNKNOWN_FIELD"


def test_contract_version_negotiation():
    assert code_of(validate, event(contractVersion="2.0")) == "E_VERSION"


def test_missing_and_wrong_type_fields():
    assert code_of(validate, event(eventId=DELETE)) == "E_TYPE_eventId"
    assert code_of(validate, event(eventId="   ")) == "E_LEN_eventId"
    assert code_of(validate, event(eventType="pest_created")) == "E_TYPE_FORMAT"
    assert code_of(validate, raw="not-an-object") == "E_BODY_SHAPE"


def test_body_size_and_depth_limits():
    assert code_of(validate, event(payload={"blob": "x" * (pe.MAX_BODY_BYTES + 10)})) \
        == "E_BODY_TOO_LARGE"
    deep = {"a": {"b": {"c": {"d": {"e": 1}}}}}
    assert code_of(validate, event(payload=deep)) == "E_PAYLOAD_DEPTH"
    assert validate(event(payload={"a": {"b": {"c": {"d": 1}}}}))["status"] == "ACCEPTED"


# ── 时间 ────────────────────────────────────────────────────────────────
def test_naive_and_unparsable_time_rejected():
    assert code_of(validate, event(occurredAt="2026-11-30T09:00:00")) == "E_TIME_FORMAT"
    assert code_of(validate, event(occurredAt="昨天")) == "E_TIME_FORMAT"
    assert code_of(validate, event(occurredAt="")) == "E_TIME_FORMAT"


def test_future_and_stale_windows():
    assert code_of(validate, event(occurredAt="2026-11-30T09:20:00+08:00")) == "E_TIME_FUTURE"
    assert code_of(validate, event(occurredAt="2026-01-01T09:00:00+08:00")) == "E_TIME_STALE"
    assert code_of(validate, event(occurredAt="2026-11-30T09:20:00+08:00"),
                   max_age_s=pe.DEFAULT_MAX_AGE_S) == "E_TIME_FUTURE"


# ── 模型 / 置信度 ─────────────────────────────────────────────────────────
def test_confidence_domain():
    assert code_of(validate, event(confidence=True)) == "E_CONFIDENCE_TYPE"
    assert code_of(validate, event(confidence="high")) == "E_CONFIDENCE_TYPE"
    assert code_of(validate, event(confidence=1.5)) == "E_CONFIDENCE_RANGE"
    assert code_of(validate, event(confidence=float("nan"))) == "E_CONFIDENCE_RANGE"


def test_mutable_model_version_denied():
    assert code_of(validate, event(model={"name": "m", "version": "latest"})) == "E_MODEL_MUTABLE"
    assert code_of(validate, event(model="pest-yolo")) == "E_MODEL"


def test_severity_enum_from_spec():
    assert code_of(validate, event(severity="CRITICAL")) == "E_SEVERITY"


# ── 证据引用（媒体不进 HSF） ───────────────────────────────────────────────
@pytest.mark.parametrize("item,expected", [
    ({"assetId": "https://partner-vendor.example.com/a.jpg", "sha256": "a" * 64,
      "mediaType": "image/jpeg"},
     "E_EVIDENCE_REF"),
    ({"assetId": "../../etc/passwd", "sha256": "a" * 64, "mediaType": "image/jpeg"},
     "E_EVIDENCE_REF"),
    ({"assetId": "evt-0001-a", "sha256": "A" * 64, "mediaType": "image/jpeg"}, "E_EVIDENCE_DIGEST"),
    ({"assetId": "evt-0001-a", "sha256": "abc", "mediaType": "image/jpeg"}, "E_EVIDENCE_DIGEST"),
    ({"assetId": "evt-0001-a", "sha256": "a" * 64, "mediaType": "application/octet-stream"},
     "E_MEDIA_TYPE"),
    ({"assetId": "evt-0001-a", "sha256": "a" * 64, "mediaType": "image/jpeg", "url": "http://x"},
     "E_EVIDENCE_FIELDS"),
    ({"assetId": "evt-0001-a", "sha256": "a" * 64, "mediaType": "image/jpeg", "bytes": "AA=="},
     "E_EVIDENCE_FIELDS"),
])
def test_evidence_rejections(item, expected):
    assert code_of(validate, event(evidence=[item])) == expected


def test_evidence_type_and_count():
    assert code_of(validate, event(evidence="one")) == "E_EVIDENCE_TYPE"
    assert code_of(validate, event(evidence=[EVIDENCE[0]] * (pe.MAX_EVIDENCE_ITEMS + 1))) \
        == "E_EVIDENCE_COUNT"


# ── 控制意图（外部模型结果不得触发执行） ─────────────────────────────────────
@pytest.mark.parametrize("key", ["command", "cmd", "actuate", "valve", "pump", "spray",
                                 "topic", "mqtt_topic", "publish", "sql", "statement", "ddl"])
def test_control_intent_rejected(key):
    assert code_of(validate, event(payload={key: "open"})) == "E_CONTROL_INTENT"


@pytest.mark.parametrize("key", ["imageBase64", "videoBytes", "rawImage", "blob", "token",
                                 "apiKey", "password", "localPath"])
def test_media_and_credential_payload_rejected(key):
    assert code_of(validate, event(payload={key: "x"})) == "E_PAYLOAD_KEY_FORBIDDEN"


def test_nested_control_intent_rejected():
    assert code_of(validate, event(payload={"obs": {"inner": {"valve": 1}}})) == "E_CONTROL_INTENT"


# ── 重放 / 幂等 ──────────────────────────────────────────────────────────
def test_duplicate_event_id_is_replay_safe():
    seen = set()
    first = validate(seen_keys=seen)
    assert first["status"] == "ACCEPTED"
    second = validate(seen_keys=seen)
    assert second["status"] == "DUPLICATE"
    assert len(seen) == 1
    third = validate(event(eventId="evt-0002"), seen_keys=seen)
    assert third["status"] == "ACCEPTED" and len(seen) == 2


def test_same_event_id_from_other_principal_is_other_key():
    other = pe.Principal(source_system="ai-pest-edge-2",
                         allowed_event_types=PRINCIPAL.allowed_event_types,
                         county_codes=PRINCIPAL.county_codes,
                         village_codes=PRINCIPAL.village_codes,
                         parcel_codes=PRINCIPAL.parcel_codes)
    spec2 = pe.EventTypeSpec(name=SPEC.name, rule_code=SPEC.rule_code, metric=SPEC.metric,
                             severities=SPEC.severities, source_system="ai-pest-edge-2",
                             requires_parcel=True)
    seen = set()
    first = validate(seen_keys=seen)
    second = validate(event(sourceSystem="ai-pest-edge-2"), principal=other, spec_lookup=spec2,
                      seen_keys=seen)
    assert first["status"] == second["status"] == "ACCEPTED"
    assert first["dedup_key"] != second["dedup_key"]
    assert len(seen) == 2
    replay = validate(event(sourceSystem="ai-pest-edge-2"), principal=other, spec_lookup=spec2,
                      seen_keys=seen)
    assert replay["status"] == "DUPLICATE"


# ── 告警投影（既有冻结契约） ────────────────────────────────────────────────
def test_projection_maps_to_alert_record_columns():
    out = validate()
    projection = pe.to_alert_projection(out["normalized"], SPEC)
    assert set(projection) == {"sensor_code", "rule_code", "metric", "trig_value",
                               "trig_time", "village_code", "parcel_code", "state"}
    assert projection["sensor_code"] == "PE-ai-pest-edge"
    assert projection["rule_code"] == "RULE_PEST_AI"
    assert projection["metric"] == "pest_index"
    assert projection["trig_value"] == 0.91
    # trig_time 与同表既有行同口径：本地 naive（A-04-3，容器 TZ=Asia/Shanghai，等同 iot repo._naive）。
    # 反向按本地时区解释必须落回原时刻——写成 UTC-naive 会在全表产生 8 小时混编，此处即失败。
    naive = datetime.fromisoformat(projection["trig_time"])
    assert naive.tzinfo is None and "T" not in projection["trig_time"]
    assert naive.astimezone(timezone.utc) == datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
    assert projection["state"] == "OPEN"
    assert pe.alert_insert_tuple(projection) == (
        projection["sensor_code"], projection["rule_code"], projection["metric"],
        projection["trig_value"], projection["trig_time"], projection["village_code"],
        projection["parcel_code"])


def test_projection_respects_column_widths_for_long_source():
    long_source = "x" * 64
    principal = pe.Principal(source_system=long_source,
                             allowed_event_types=PRINCIPAL.allowed_event_types,
                             county_codes=PRINCIPAL.county_codes,
                             village_codes=PRINCIPAL.village_codes,
                             parcel_codes=PRINCIPAL.parcel_codes)
    spec = pe.EventTypeSpec(name=SPEC.name, rule_code=SPEC.rule_code, metric=SPEC.metric,
                            severities=SPEC.severities, source_system=long_source,
                            requires_parcel=True)
    out = validate(event(sourceSystem=long_source), principal=principal, spec_lookup=spec)
    projection = pe.to_alert_projection(out["normalized"], spec)
    assert len(projection["sensor_code"]) <= pe.COLUMN_LIMITS["sensor_code"]
    assert all(len(str(projection[k])) <= pe.COLUMN_LIMITS[k]
               for k in ("rule_code", "metric", "village_code"))


def test_projection_rejects_overwidth_rule_code():
    spec = pe.EventTypeSpec(name=SPEC.name, rule_code="RULE_" + "Y" * 20, metric="pest_index",
                            severities=SPEC.severities, source_system="ai-pest-edge",
                            requires_parcel=False)
    out = validate(spec_lookup=spec)
    assert code_of(pe.to_alert_projection, out["normalized"], spec) == "E_PROJ_WIDTH"


# ── Schema 与校验器同步 ────────────────────────────────────────────────────
def test_schema_required_optional_match_validator():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert set(schema["required"]) | set(pe.OPTIONAL_FIELDS) == set(pe.ENVELOPE_FIELDS)
    assert set(schema["properties"]) == set(pe.ENVELOPE_FIELDS)
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]["contractVersion"]["enum"]) == set(pe.CONTRACT_VERSIONS)
    assert (set(schema["properties"]["evidence"]["items"]["properties"]["mediaType"]["enum"])
            == set(pe.APPROVED_MEDIA_TYPES))
    assert schema["x-contract"]["columnLimits"] == pe.COLUMN_LIMITS
    assert schema["x-contract"]["maxBodyBytes"] == pe.MAX_BODY_BYTES
    assert schema["x-contract"]["sensorCodePrefix"] == pe.SENSOR_CODE_PREFIX
    disallowed = set(schema["properties"]["payload"]["x-disallowedKeys"])
    assert {d.lower().replace("_", "") for d in disallowed} == set(pe.DISALLOWED_PAYLOAD_KEYS)
    assert schema["properties"]["payload"]["x-maxDepth"] == pe.MAX_PAYLOAD_DEPTH
    assert (set(schema["x-contract"]["columnLimits"]) == set(pe.COLUMN_LIMITS))
    assert schema["x-contract"]["trigTimeZone"] == pe.ALERT_TRIG_TIME_CONVENTION
    assert pe.contract_manifest()["trigTimeZone"] == pe.ALERT_TRIG_TIME_CONVENTION


def test_error_codes_are_unique_and_declared():
    manifest = pe.contract_manifest()
    assert len(pe.ERROR_CODES) == len(set(pe.ERROR_CODES))
    assert manifest["errorCodes"] == sorted(pe.ERROR_CODES)
    assert "payload" in manifest["optionalFields"]


def test_schema_file_parses_as_json():
    assert json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))["$schema"].startswith(
        "https://json-schema.org/")


def test_contract_module_has_no_io_dependency():
    tree = ast.parse(pathlib.Path(inspect_file()).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "json", "re", "dataclasses", "datetime"}, imported


def inspect_file():
    return pe.__file__
