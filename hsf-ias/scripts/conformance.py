"""伙伴接入沙箱 conformance 自检 —— 把 `docs/00` §9.2 原则 3 的"沙箱 conformance tests"落成可运行命令。

动机（第八轮，`docs/25` §17.11 / ADR-HSF-038）：`docs/27` §6 规定伙伴接入必须过五件工具包，但第 2 件
（一致性向量）是**仓库内部**的 pytest，伙伴拿不到也跑不了——它只能证明"HSF 的校验器行为符合 HSF 自己的
期望"，不能证明"伙伴的发送器符合契约"。本脚本把同一套断言暴露成 CLI：伙伴在自己的沙箱里跑
`conformance.py selftest` 自检，再把待发的样本投递给 `conformance.py check <目录>` 得到逐条判定与证据 JSON。

**规则单一来源**：本文件不复制任何阈值或判定逻辑——长度、深度、枚举、禁用键、列宽一律从
`hsf_common.partner_event` 的常量与 `contract_manifest()` 取值（`MAX_BODY_BYTES`、`MAX_ID_LEN`、
`MAX_PAYLOAD_DEPTH`、`DISALLOWED_PAYLOAD_KEYS`、`CONTROL_INTENT_KEYS`、`COLUMN_LIMITS` …）。
因此在契约里改一个上限，本工具的行为与错误码集合会同步变化；若在脚本里写死数字，契约放宽时它会继续
拦截，形成"文档说可以发、工具说不行"的第二套事实源——这正是 ADR-HSF-035/036 收敛过的同类缺陷。

自证（防止"0 违规即通过"）：`selftest` 除了验证每条变异确实被拒，还反向核对 `ERROR_CODES` 全集——
每个错误码要么被本工具的某条变异命中，要么出现在一致性向量文件里；两处都没有的码即**契约里声明却无
可执行证据的错误码**（伙伴收到它时没有测试路径可复现），判 FAIL。

用法：
  python scripts/conformance.py manifest                     打印契约自述（供客户端离线 diff）
  python scripts/conformance.py selftest                     变异自证 + 错误码证据覆盖核对
  python scripts/conformance.py check <文件或目录>...         校验伙伴样本，出证据 JSON
      [--principal profile.json] [--spec eventtypes.json]
  python scripts/conformance.py clitest                       命令面自证：广告过的每个模式都能跑，
      退出码与输出形状与广告一致（第十轮补，起因见 ADR-HSF-038 决策 9/10）
  python scripts/conformance.py samples [目录]                生成示例语料（1 条合法 + 每条变异 1 条负样本
      + 1 条重复）与逐条预期 expected.json，然后回读磁盘核对份数——磁盘与预期不符即红（第十三轮补）
  python scripts/conformance.py verify  [目录]                整批跑 check 并逐条比对预期；缺 expected.json
      直接判红，不现场重造语料再自证（第十三轮补，见 ADR-HSF-040）
其余模式（manifest/fingerprint/selftest/clitest）不接受位置参数，多给即 exit=2——被静默忽略的
参数等于「传哪个目录都是同一个绿」，和没有门禁一样。
退出码：0=通过，1=发现契约违规，2=用法/输入错误。
"""
import ast
import contextlib
import copy
import io
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "common"))

from hsf_common import partner_event as pe            # noqa: E402  契约唯一事实源
from hsf_common.partner_event import (                # noqa: E402
    CONTROL_INTENT_KEYS, ContractError, EventTypeSpec, Principal, to_alert_projection,
    validate_envelope,
)

LOG_DIR = ROOT / "logs" / "conformance"
VECTORS = ROOT / "services" / "common" / "tests" / "test_partner_event_contract.py"
BASELINE = ROOT / "services" / "common" / "hsf_common" / "contracts" / "partner_event_v1.0.baseline.json"
NOW = 1_770_000_000.0                                  # 固定基准时刻，保证判定可复现
SANDBOX_SOURCE = "conformance-sandbox"
SANDBOX_TYPES = ("PestPressureHigh", "CanopyStressFlag", "MachineryArrival")


def sandbox_principal() -> Principal:
    return Principal(source_system=SANDBOX_SOURCE,
                     allowed_event_types=frozenset(SANDBOX_TYPES),
                     county_codes=frozenset({"330102"}),
                     village_codes=frozenset({"330102001"}),
                     parcel_codes=frozenset({"L" + "0" * 17}))


def sandbox_specs() -> dict:
    return {name: EventTypeSpec(name=name, rule_code="PE-CFR", metric="pest_pressure",
                                severities=frozenset({"HIGH", "MEDIUM"}),
                                source_system=SANDBOX_SOURCE, review_below=40.0,
                                requires_parcel=False) for name in SANDBOX_TYPES}


def load_json_arg(path_text):
    path = Path(path_text)
    if not path.is_file():
        raise SystemExit("CONFORMANCE FAIL 找不到输入文件: %s" % path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SystemExit("CONFORMANCE FAIL %s 不是合法 JSON: %s" % (path, exc))


def principal_from_profile(profile: dict) -> Principal:
    """外部 profile 只允许**收窄**沙箱默认主体，不得凭空扩权（scope 由 HSF 侧授权表决定）。"""
    base = sandbox_principal()
    allowed = set(profile.get("allowedEventTypes") or SANDBOX_TYPES)
    unknown = allowed - set(SANDBOX_TYPES)
    if unknown:
        raise SystemExit("CONFORMANCE FAIL profile.allowedEventTypes 含沙箱未登记的类型: %s"
                         % ",".join(sorted(unknown)))
    return Principal(source_system=str(profile.get("sourceSystem") or SANDBOX_SOURCE),
                     allowed_event_types=frozenset(allowed),
                     county_codes=frozenset(map(str, profile.get("countyCodes") or base.county_codes)),
                     village_codes=frozenset(map(str, profile.get("villageCodes") or base.village_codes)),
                     parcel_codes=frozenset(map(str, profile.get("parcelCodes") or base.parcel_codes)),
                     parcel_scope_open=bool(profile.get("parcelScopeOpen", False)))


def specs_from_file(spec_file: dict) -> dict:
    return {name: EventTypeSpec(name=name, rule_code=str(body["ruleCode"]),
                                metric=str(body["metric"]),
                                severities=frozenset(body.get("severities") or ("HIGH", "MEDIUM")),
                                source_system=SANDBOX_SOURCE,
                                review_below=float(body.get("reviewBelow", 0.0)),
                                requires_parcel=bool(body.get("requiresParcel", False)))
            for name, body in spec_file.items()}


def golden_event() -> dict:
    """一条按契约合法的样本：字段全部由 manifest 派生，不写死上限。"""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.gmtime(NOW))
    return {
        "contractVersion": sorted(pe.CONTRACT_VERSIONS)[-1],
        "eventId": "evt-" + "a" * (pe.MAX_ID_LEN - 4),
        "sourceSystem": SANDBOX_SOURCE,
        "eventType": SANDBOX_TYPES[0],
        "occurredAt": stamp,
        "countyCode": "330102",
        "villageCode": "330102001",
        "parcelCode": "L" + "0" * 17,
        "severity": "HIGH",
        "confidence": 0.86,
        "model": {"name": "pest-ai", "version": "2.1"},
        "evidence": [{"assetId": "asset:12345678", "sha256": "0" * 64,
                      "mediaType": sorted(pe.APPROVED_MEDIA_TYPES)[0]}],
        "payload": {"pest_pressure": 61.5},
    }


def _deepen(value, depth):
    node = value
    for _ in range(depth):
        node = {"n": node}
    return node


def mutations() -> list:
    """(名称, 变异函数, 期望错误码)；上限全部取自契约常量，改契约即改本表行为。"""
    out = [
        ("non-object body", lambda e: "not-a-dict", "E_BODY_SHAPE"),
        ("body over maxBodyBytes",
         lambda e: e.update(payload={"blob": "x" * (pe.MAX_BODY_BYTES + 16)}) or e, "E_BODY_TOO_LARGE"),
        ("unknown field", lambda e: e.update({"operatorPhone": "13800000000"}) or e, "E_UNKNOWN_FIELD"),
        ("unsupported contractVersion", lambda e: e.update(contractVersion="0.9") or e, "E_VERSION"),
        ("sourceSystem 与已认证主体不符",
         lambda e: e.update(sourceSystem="someone-else") or e, "E_SOURCE_MISMATCH"),
        ("eventType 未登记", lambda e: e.update(eventType="SoilMoistureLow") or e, "E_TYPE_UNREGISTERED"),
        ("eventType 命名非法", lambda e: e.update(eventType="pest_high") or e, "E_TYPE_FORMAT"),
        ("naive 时间（无偏移）", lambda e: e.update(occurredAt="2026-02-02T10:00:00") or e, "E_TIME_FORMAT"),
        ("时间超前", lambda e: e.update(occurredAt=time.strftime(
            "%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(NOW + pe.MAX_FUTURE_SKEW_S + 120))) or e, "E_TIME_FUTURE"),
        ("时间过期", lambda e: e.update(occurredAt=time.strftime(
            "%Y-%m-%dT%H:%M:%S+00:00",
            time.gmtime(NOW - pe.DEFAULT_MAX_AGE_S - 120))) or e, "E_TIME_STALE"),
        ("countyCode 越权", lambda e: e.update(countyCode="330103") or e, "E_SCOPE_COUNTY"),
        ("parcelCode 形状非法", lambda e: e.update(parcelCode="L123") or e, "E_CODE_PARCEL"),
        ("severity 不在枚举", lambda e: e.update(severity="CRITICAL") or e, "E_SEVERITY"),
        ("confidence 越界", lambda e: e.update(confidence=1.7) or e, "E_CONFIDENCE_RANGE"),
        ("evidence 条数超限",
         lambda e: e.update(evidence=[dict(golden_event()["evidence"][0], assetId="asset:%09d" % i)
                                      for i in range(pe.MAX_EVIDENCE_ITEMS + 1)]) or e,
         "E_EVIDENCE_COUNT"),
        ("evidence 媒体类型未批准",
         lambda e: e.update(evidence=[dict(e["evidence"][0], mediaType="application/x-msdownload")]) or e,
         "E_MEDIA_TYPE"),
        ("evidence 引用可猜测",
         lambda e: e.update(evidence=[dict(e["evidence"][0], assetId="1")]) or e, "E_EVIDENCE_REF"),
        ("payload 深度超限",
         lambda e: e.update(payload=_deepen({"v": 1}, pe.MAX_PAYLOAD_DEPTH)) or e, "E_PAYLOAD_DEPTH"),
        ("payload 携带禁用键",
         lambda e: e.update(payload={sorted(pe.DISALLOWED_PAYLOAD_KEYS)[0]: "raw-frames"}) or e,
         "E_PAYLOAD_KEY_FORBIDDEN"),
        ("payload 夹带控制意图",
         lambda e: e.update(payload={sorted(pe.CONTROL_INTENT_KEYS)[0]: True}) or e, "E_CONTROL_INTENT"),
    ]
    for field, limit in (("eventId", pe.MAX_ID_LEN), ("sourceSystem", pe.MAX_ID_LEN),
                         ("severity", pe.MAX_TEXT_LEN)):
        out.append(("%s 超长" % field,
                    (lambda f, n: (lambda e: e.update({f: "z" * (n + 1)}) or e))(field, limit),
                    "E_LEN_%s" % field))
    for field in ("countyCode", "villageCode", "sourceSystem", "eventType", "severity"):
        out.append(("%s 类型非字符串" % field,
                    (lambda f: (lambda e: e.update({f: 12345}) or e))(field), "E_TYPE_%s" % field))
    out.append(("confidence 非数值", lambda e: e.update(confidence="0.86") or e, "E_CONFIDENCE_TYPE"))
    out.append(("model 非对象", lambda e: e.update(model="pest-ai:2.1") or e, "E_MODEL"))
    out.append(("model.version 用可变引用",
                lambda e: e.update(model=dict(e["model"], version="latest")) or e, "E_MODEL_MUTABLE"))
    for field in ("name", "version"):
        out.append(("model.%s 类型非字符串" % field,
                    (lambda f: (lambda e: e.update(model=dict(e["model"], **{f: 7})) or e))(field),
                    "E_TYPE_model.%s" % field))
    out.append(("evidence 非数组", lambda e: e.update(evidence={"assetId": "asset:12345678"}) or e,
                "E_EVIDENCE_TYPE"))
    out.append(("evidence 元素非对象", lambda e: e.update(evidence=["asset:12345678"]) or e,
                "E_EVIDENCE_ITEM"))
    out.append(("evidence 元素带未知字段",
                lambda e: e.update(evidence=[dict(e["evidence"][0], ossUrl="https://x/y.jpg")]) or e,
                "E_EVIDENCE_FIELDS"))
    for field in ("assetId", "sha256", "mediaType"):
        out.append(("evidence[0].%s 类型非字符串" % field,
                    (lambda f: (lambda e: e.update(
                        evidence=[dict(e["evidence"][0], **{f: 7})]) or e))(field),
                    "E_TYPE_%s" % field))
    for field in ("assetId", "sha256", "mediaType"):
        out.append(("evidence[0].%s 超长" % field,
                    (lambda f: (lambda e: e.update(
                        evidence=[dict(e["evidence"][0],
                                       **{f: "a" * (pe.MAX_TEXT_LEN + 1)})]) or e))(field),
                    "E_LEN_%s" % field))
    out.append(("sha256 非 64 位十六进制",
                lambda e: e.update(evidence=[dict(e["evidence"][0], sha256="g" * 64)]) or e,
                "E_EVIDENCE_DIGEST"))
    out.append(("villageCode 位数非法", lambda e: e.update(villageCode="33010200") or e,
                "E_CODE_VILLAGE"))
    out.append(("villageCode 越权", lambda e: e.update(villageCode="330102002") or e,
                "E_SCOPE_VILLAGE"))
    out.append(("parcelCode 越权", lambda e: e.update(parcelCode="L" + "1" * 12) or e,
                "E_SCOPE_PARCEL"))
    out.append(("parcelCode 超列宽",
                lambda e: e.update(
                    parcelCode="L" + "0" * (pe.COLUMN_LIMITS["parcel_code"])) or e,
                "E_LEN_parcel_code"))
    for field, limit in (("countyCode", pe.MAX_COUNTY_CODE_LEN),
                         ("villageCode", pe.MAX_VILLAGE_CODE_LEN),
                         ("eventType", pe.MAX_EVENT_TYPE_LEN)):
        out.append(("%s 超上限" % field,
                    (lambda f, n: (lambda e: e.update({f: "9" * (n + 1)}) or e))(field, limit),
                    "E_LEN_%s" % field))
    for field in ("name", "version"):
        out.append(("model.%s 超长" % field,
                    (lambda f: (lambda e: e.update(
                        model=dict(e["model"], **{f: "m" * (pe.MAX_TEXT_LEN + 1)})) or e))(field),
                    "E_LEN_model.%s" % field))
    out.append(("payload 非对象", lambda e: e.update(payload="pest=61") or e, "E_PAYLOAD_TYPE"))
    return out


def _run(event, principal, specs, seen=None):
    return validate_envelope(event, principal=principal, spec_lookup=specs, seen_keys=seen,
                             now_epoch=NOW)


def _spec(source_system, **overrides):
    base = sandbox_specs()[SANDBOX_TYPES[0]]
    fields = {"name": base.name, "rule_code": base.rule_code, "metric": base.metric,
              "severities": base.severities, "source_system": source_system,
              "review_below": base.review_below, "requires_parcel": base.requires_parcel}
    fields.update(overrides)
    return EventTypeSpec(**fields)


def projection_width_probe(principal, specs) -> list:
    """投影层的列宽断言必须真的可达：宽值从 normalized/spec 两侧注入，命中 E_PROJ_WIDTH 才算数。

    sensor_code 不在此列——它在断言前已被 `[:limit]` 截断，宽度断言按构造不可达，
    由 sensor_code_collision_probe() 单独出证（见 KNOWN_LIMITATIONS）。"""
    failures = []
    normalized = _run(copy.deepcopy(golden_event()), principal, specs)["normalized"]
    cases = (("villageCode", normalized, lambda: specs[SANDBOX_TYPES[0]],
              pe.COLUMN_LIMITS["village_code"]),
             ("parcelCode", normalized, lambda: specs[SANDBOX_TYPES[0]],
              pe.COLUMN_LIMITS["parcel_code"]))
    for key, base, spec_get, limit in cases:
        wide = dict(base, **{key: "x" * (limit + 1)})
        failures.extend(_expect_projection_rejected("projection-width:%s" % key, wide, spec_get()))
    for field, width in (("rule_code", pe.COLUMN_LIMITS["rule_code"]),
                         ("metric", pe.COLUMN_LIMITS["metric"])):
        failures.extend(_expect_projection_rejected(
            "projection-width:%s" % field, normalized,
            _spec(SANDBOX_SOURCE, **{field: "w" * (width + 1)})))
    return failures


def _expect_projection_rejected(case, normalized, spec) -> list:
    try:
        to_alert_projection(normalized, spec)
    except ContractError as exc:
        return [] if exc.code == "E_PROJ_WIDTH" else [
            {"case": case, "expect": "E_PROJ_WIDTH", "got": exc.code}]
    return [{"case": case, "expect": "超过列宽必须 E_PROJ_WIDTH", "got": "ACCEPTED"}]


def error_code_inventory() -> list:
    """发布面与可达面必须互为子集：`ERROR_CODES` 里每个码都要能在源码里找到命中路径。

    校验器的错误码是伙伴客户端的分支依据。发布一个永不产生的码，等于让伙伴写出无法测试的死分支；
    漏发布一个会产生的码，则 `contract_manifest()` 自述不完整。两边都判 FAIL。
    `_TYPE_<field>`/`_LEN_<field>` 是 f-string 拼出来的，因此按 `_bounded_text` 的实参字段名展开。"""
    import ast
    source = Path(pe.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    fields = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_bounded_text" \
                and len(node.args) >= 2:
            value = node.args[1]
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                if value.value not in fields:
                    fields.append(value.value)
    reachable, templates = set(), []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", "")
        if name not in ("_require", "ContractError") or not node.args:
            continue
        slot = node.args[1] if name == "_require" and len(node.args) > 1 else node.args[0]
        for candidate in ([slot] if not isinstance(slot, ast.IfExp) else [slot.body, slot.orelse]):
            if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
                reachable.add(candidate.value)
            elif isinstance(candidate, ast.JoinedStr):
                templates.append("".join(str(v.value) for v in candidate.values
                                         if isinstance(v, ast.Constant)))
    for template in set(templates):
        for field in fields:
            reachable.add("%s%s" % (template, field))
    published = set(pe.ERROR_CODES)
    failures = []
    dead = sorted(published - reachable)
    unpublished = sorted(reachable - published)
    if dead:
        failures.append({"case": "error-code-publishing:dead",
                         "expect": "已发布的码必须在源码可达集合内",
                         "got": dead})
    if unpublished:
        failures.append({"case": "error-code-publishing:unlisted",
                         "expect": "源码可达的码必须进入 contract_manifest()",
                         "got": unpublished})
    return failures, {"published": len(published), "reachable": len(reachable),
                      "reachable_codes": sorted(reachable)}


def sensor_code_collision_probe() -> list:
    """两条合法伙伴流是否可能被投影成同一个 sensor_code（告警源不可区分 + 幂等键互吃）。

    `to_alert_projection` 用 `前缀 + sourceSystem` 截断到列宽，因此名长超过 `列宽 - 前缀长`
    且共享前若干字符的主体必然碰撞。行为由一致性向量钉住，属已登记限制；本探针负责证明限制仍在，
    一旦修好（不再碰撞）就报错，逼文档同步。"""
    head = pe.COLUMN_LIMITS["sensor_code"] - len(pe.SENSOR_CODE_PREFIX)
    shared = "n" * head
    left = _spec(SANDBOX_SOURCE + shared + "-left")
    right = _spec(SANDBOX_SOURCE + shared + "-right")
    normalized = {k: v for k, v in _run(copy.deepcopy(golden_event()), sandbox_principal(),
                                       sandbox_specs())["normalized"].items()}
    codes = set()
    for spec in (left, right):
        try:
            codes.add(to_alert_projection(normalized, spec)["sensor_code"])
        except ContractError as exc:
            codes.add("rejected:%s" % exc.code)
    if len(codes) == 1 and not any(c.startswith("rejected:") for c in codes):
        return [{"case": "sensor-code-collision", "severity": "known-limitation",
                 "id": KNOWN_LIMITATIONS[0]["id"],
                 "detail": "两个不同主体（名长 %d/%d，允许 %d）投影为同一 sensor_code=%s"
                           % (len(left.source_system), len(right.source_system),
                              pe.MAX_ID_LEN, next(iter(codes)))}]
    return [{"case": "sensor-code-collision",
             "expect": "已登记的碰撞限制已不成立，请删除 KNOWN_LIMITATIONS 条目并回写文档",
             "got": sorted(codes)}]


def fingerprint_baseline() -> dict:
    """契约指纹：把生效阈值固化成一份带版本的基线工件。

    必要性由红-绿取证 RED-D 证明——本工具的探针全部从契约常量派生（规则单一来源），因此契约放宽时
    探针会跟着放宽、selftest 依旧绿。指纹把"当前值"变成"已承诺值"：任何阈值/错误码/枚举变化都必须
    显式 `fingerprint --update` 并随 PR 评审，否则判 FAIL。"""
    import hashlib
    manifest = pe.contract_manifest()
    digest = hashlib.sha256(json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"fingerprint": digest, "manifest": manifest}


def fingerprint_check(report: dict) -> dict:
    stored = BASELINE
    if not stored.is_file():
        return {"status": "FAIL", "detail": "缺少基线工件 %s（用 fingerprint --update 生成并提交）" % stored}
    try:
        baseline = json.loads(stored.read_text(encoding="utf-8"))
    except ValueError as exc:
        return {"status": "FAIL", "detail": "基线工件不是合法 JSON: %s" % exc}
    drift = sorted({k for k in set(baseline.get("manifest", {})) | set(report["manifest"])
                    if baseline.get("manifest", {}).get(k) != report["manifest"].get(k)})
    same_digest = baseline.get("fingerprint") == report["fingerprint"]
    return {"status": "PASS" if same_digest and not drift else "FAIL",
            "baseline_fingerprint": baseline.get("fingerprint"), "drift_fields": drift,
            "detail": None if same_digest else "契约阈值/清单与已提交基线不一致"}


KNOWN_LIMITATIONS = [
    {"id": "HSF-LIMIT-01",
     "summary": "sensor_code 由前缀+sourceSystem 截断到列宽，长同名主体会碰撞；宽度断言按构造不可达。"
                "行为由一致性向量钉住，收紧需 ADR 裁定。",
     "codes": ["E_PROJ_WIDTH"],
     "track": "docs/28 AB-22 / ADR-HSF-038"},
    {"id": "HSF-LIMIT-02",
     "summary": "trig_value 只取契约域内的 confidence（|x| ≤ 1），远小于 DECIMAL(10,3) 上限，"
                "因此 E_PROJ_RANGE 是纵深防御断言，任何合法输入都命中不了它。",
     "codes": ["E_PROJ_RANGE"],
     "track": "docs/28 AB-22 / ADR-HSF-038"},
]
WAIVED_CODES = {code for item in KNOWN_LIMITATIONS for code in item["codes"]}


def trig_value_domain_probe() -> list:
    """证明 HSF-LIMIT-02 仍然成立：契约允许的最大 |confidence| 是否仍远低于列值域上限。"""
    limits = []
    for value in (1.0, -0.0):
        event = dict(golden_event(), confidence=value)
        normalized = _run(event, sandbox_principal(), sandbox_specs())["normalized"]
        try:
            projection = to_alert_projection(normalized, sandbox_specs()[SANDBOX_TYPES[0]])
        except ContractError as exc:
            return [{"case": "trig-value-domain",
                     "expect": "HSF-LIMIT-02 豁免不再成立，请撤销豁免并补变异",
                     "got": "投影被拒绝: %s" % exc.code}]
        limits.append(abs(projection["trig_value"]))
    ceiling = max(limits)
    if ceiling <= pe.TRIG_VALUE_MAX:
        return [{"case": "trig-value-domain", "severity": "known-limitation",
                 "id": "HSF-LIMIT-02",
                 "detail": "合法 confidence 投影后 |trig_value| 最大 %.3f，值域上限 %.3f"
                           % (ceiling, pe.TRIG_VALUE_MAX)}]
    return [{"case": "trig-value-domain",
             "expect": "HSF-LIMIT-02 豁免不再成立，请撤销豁免并补变异", "got": ceiling}]


def selftest() -> dict:
    principal, specs = sandbox_principal(), sandbox_specs()
    failures, limitations, cases = [], [], 0

    accepted = _run(golden_event(), principal, specs)
    cases += 1
    if accepted["status"] != "ACCEPTED":
        failures.append({"case": "golden-accept", "expect": "ACCEPTED", "got": accepted["status"]})

    seen = set()
    _run(copy.deepcopy(golden_event()), principal, specs, seen)
    replay = _run(copy.deepcopy(golden_event()), principal, specs, seen)
    cases += 1
    if replay["status"] != "DUPLICATE":
        failures.append({"case": "replay-idempotency", "expect": "DUPLICATE", "got": replay["status"]})

    for name, mutate, expect in mutations():
        cases += 1
        event = copy.deepcopy(golden_event())
        mutated = mutate(event)
        try:
            _run(mutated, principal, specs)
        except ContractError as exc:
            if exc.code != expect:
                failures.append({"case": name, "expect": expect, "got": exc.code})
            elif exc.code not in pe.ERROR_CODES:
                failures.append({"case": name, "expect": "错误码必须在 ERROR_CODES 全集内",
                                 "got": exc.code})
        else:
            failures.append({"case": name, "expect": "必须被拒绝（%s）" % expect, "got": "ACCEPTED"})

    width_failures = projection_width_probe(principal, specs)
    cases += 4
    failures.extend(width_failures)
    inventory_failures, inventory = error_code_inventory()
    cases += 1
    failures.extend(inventory_failures)
    known = {item["id"] for item in KNOWN_LIMITATIONS}
    for probe in sensor_code_collision_probe() + trig_value_domain_probe():
        cases += 1
        if probe.get("severity") == "known-limitation":
            if probe["id"] not in known:
                failures.append({"case": probe["case"],
                                 "expect": "碰撞限制必须先登记（KNOWN_LIMITATIONS）",
                                 "got": probe["detail"]})
            else:
                limitations.append(probe)
        else:
            failures.append(probe)

    vector_text = VECTORS.read_text(encoding="utf-8") if VECTORS.is_file() else ""
    exercised = {expect for _, _, expect in mutations()} | {"E_PROJ_WIDTH"}
    unproven = sorted(code for code in pe.ERROR_CODES
                      if code not in exercised and code not in vector_text
                      and code not in WAIVED_CODES)
    cases += 1
    if unproven:
        failures.append({"case": "error-code-evidence",
                         "expect": "每个已发布错误码都要有可执行证据（本工具变异或一致性向量）",
                         "got": unproven})

    manifest = pe.contract_manifest()
    fp = fingerprint_check(fingerprint_baseline())
    cases += 1
    if fp["status"] != "PASS":
        failures.append({"case": "contract-fingerprint",
                        "expect": "生效契约必须与已提交基线一致（改动需 fingerprint --update）",
                        "got": fp})
    cases += 1
    if manifest["maxBodyBytes"] != pe.MAX_BODY_BYTES or not manifest["disallowedPayloadKeys"]:
        failures.append({"case": "manifest-shape", "expect": "契约自述字段完整"})
    cases += 1
    if manifest["errorCodes"] != sorted(inventory["reachable_codes"]):
        failures.append({"case": "manifest-error-codes",
                         "expect": "契约自述的错误码清单必须等于源码可达清单",
                         "got": {"manifest": len(manifest["errorCodes"]),
                                 "reachable": inventory["reachable"]}})
    for key in sorted(CONTROL_INTENT_KEYS):
        if key not in manifest["disallowedPayloadKeys"]:
            cases += 1
            failures.append({"case": "manifest-control-keys:%s" % key,
                             "expect": "控制意图键必须同时出现在禁用键清单里"})

    return {"status": "PASS" if not failures else "FAIL", "cases": cases,
            "violations": len(failures), "findings": failures,
            "codes": {"published": len(pe.ERROR_CODES), "exercised": len(exercised),
                      "reachable": inventory["reachable"], "unproven": unproven},
            "known_limitations": KNOWN_LIMITATIONS,
            "limitations_confirmed": [item["case"] for item in limitations],
            "note": "自检只验证校验器命中能力与错误码证据面，不代表伙伴样本已通过（那是 check 的职责）"}


def collect_payloads(paths: list) -> list:
    files = []
    for text in paths:
        path = Path(text)
        if path.is_dir():
            files.extend(sorted(path.glob("*.json")))
        elif path.is_file():
            files.append(path)
        else:
            raise SystemExit("CONFORMANCE FAIL 输入不存在: %s" % path)
    if not files:
        raise SystemExit("CONFORMANCE FAIL 没有 .json 样本可校验（目录为空或后缀不对）")
    out = []
    for f in files:
        body = load_json_arg(str(f))
        items = body if isinstance(body, list) else [body]
        out.extend((str(f), item) for item in items)
    return out


def check(paths: list, principal, specs) -> dict:
    seen, verdicts = set(), []
    for origin, item in collect_payloads(paths):
        try:
            result = _run(item, principal, specs, seen)
            verdicts.append({"file": origin, "eventId": item.get("eventId"),
                             "status": result["status"],
                             "review_required": result["review_required"]})
        except ContractError as exc:
            verdicts.append({"file": origin, "eventId": item.get("eventId") if isinstance(item, dict) else None,
                             "status": "REJECTED", "code": exc.code, "detail": exc.detail[:200]})
    rejected = [v for v in verdicts if v["status"] == "REJECTED"]
    duplicates = [v for v in verdicts if v["status"] == "DUPLICATE"]
    return {"status": "PASS" if not rejected else "FAIL", "events": len(verdicts),
            "accepted": sum(1 for v in verdicts if v["status"] == "ACCEPTED"),
            "duplicates": len(duplicates), "rejected": len(rejected),
            "codes": sorted({v["code"] for v in rejected}), "findings": rejected,
            "verdicts": verdicts,
            "contract": pe.contract_manifest(),
            "note": "本工具在沙箱内离线运行，不落库、不发 MQTT、不触达任何线上通道"}


CORPUS_DIRNAME = "events"


def sample_corpus(directory: Path) -> dict:
    """把"一条合法样本 + 每条变异各一条负样本 + 一条重复样本"落成目录，并写下逐条预期。

    `check` 是伙伴拿到的唯一入口命令，但它自己此前没有任何执行面覆盖：命令写错、判定顺序变了，
    `selftest` 仍是绿的。语料由 `mutations()` 现场生成而非提交进仓库——上限、枚举、深度全取自契约常量，
    契约一改语料即改，避免 `docs/05` §12 之外再长出第二份写死数字的样本清单（ADR-HSF-035/036 同类教训）。
    时间戳钉在 `NOW`，所以语料不会随日期变成全红。
    """
    events_dir = directory / CORPUS_DIRNAME
    events_dir.mkdir(parents=True, exist_ok=True)
    golden = golden_event()
    base_id = golden["eventId"]
    expected = {}

    def dump(name, body):
        (events_dir / name).write_text(
            json.dumps(body, ensure_ascii=False, indent=2) + os.linesep, encoding="utf-8")

    def unique_event_id(idx):
        head = "evt-n%02d" % idx
        return head + "0" * max(0, pe.MAX_ID_LEN - len(head))

    dump("01_accepted.json", golden)
    expected["01_accepted.json"] = {"status": "ACCEPTED"}
    dump("02_duplicate_of_01.json", copy.deepcopy(golden))
    expected["02_duplicate_of_01.json"] = {"status": "DUPLICATE", "case": "同 eventId 重放（幂等键命中）"}
    for idx, (label, mutate, code) in enumerate(mutations(), start=1):
        body = mutate(copy.deepcopy(golden))
        # 除刻意重复的那条，其余样本各自换用唯一 eventId：否则先落地的样本会占住幂等键，
        # 让后面的负样本被判成 DUPLICATE 而不是它本该命中的错误码。
        if isinstance(body, dict) and body.get("eventId") == base_id:
            body["eventId"] = unique_event_id(idx)
        name = "neg-%02d.json" % idx
        dump(name, body)
        expected[name] = {"status": "REJECTED", "code": code, "case": label}
    corpus = {
        "note": "由 `conformance.py samples` 现场生成；字段全取自契约常量，改契约即改语料。"
                "这些是 HSF 侧的示例语料，不是伙伴真实样本，不能替代 `docs/28` G-18 的 pilot 验证。",
        "sandbox": {"sourceSystem": SANDBOX_SOURCE, "eventTypes": list(SANDBOX_TYPES), "nowEpoch": NOW},
        "counts": {"accepted": 1, "duplicates": 1, "rejected": len(mutations())},
        "files": expected,
    }
    (directory / "expected.json").write_text(
        json.dumps(corpus, ensure_ascii=False, indent=2, sort_keys=True) + os.linesep, encoding="utf-8")
    return corpus


def verify_corpus(directory: Path) -> dict:
    """整批跑一次 `check`，逐条比对预期判定/错误码并核对总数——把 check 路径变成有证据的门禁。"""
    corpus = load_json_arg(str(directory / "expected.json"))
    report = check([str(directory / CORPUS_DIRNAME)], sandbox_principal(), sandbox_specs())
    findings, cases = [], 0
    verdicts = {}
    for verdict in report["verdicts"]:
        verdicts.setdefault(Path(verdict["file"]).name, verdict)
    for name, want in sorted(corpus["files"].items()):
        cases += 1
        got = verdicts.get(name)
        if got is None:
            findings.append({"sample": name, "expect": want, "got": "MISSING_VERDICT"})
            continue
        mismatched = got["status"] != want["status"] or (
            want["status"] == "REJECTED" and got.get("code") != want.get("code"))
        if mismatched:
            findings.append({"sample": name, "expect": want,
                             "got": {key: got.get(key) for key in ("status", "code", "detail")}})
    counts = {"accepted": report["accepted"], "duplicates": report["duplicates"],
              "rejected": report["rejected"], "events": report["events"]}
    cases += 1
    want_counts = dict(corpus["counts"], events=len(corpus["files"]))
    if counts != want_counts:
        findings.append({"sample": "<corpus>", "expect": want_counts, "got": counts})
    return {"status": "PASS" if not findings else "FAIL", "cases": cases,
            "violations": len(findings), "findings": findings, "counts": counts,
            "note": "verify 只证明 check 命令与语料预期自洽；伙伴真实样本仍需 pilot（docs/28 G-18）"}


def write_evidence(name: str, payload: dict) -> str:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    target = LOG_DIR / ("%s-%s.json" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), name))
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(target)


# ---------------------------------------------------------------------------
# 命令面自证（第十轮，ADR-HSF-038 决策 10）
# 第九轮的教训：`check` 广告过、写进过文档，却一次都没被执行，带着 UnboundLocalError 出厂。
# 本段把同一把尺子（发布面必须等于可达面）从判定面移到命令面：用法串里广告过的每个模式必须真的
# 跑得起来，退出码与输出形状必须与广告一致；反过来 main() 实现的每个模式也必须在用法里广告过。

USAGE_MODES = ("manifest", "fingerprint", "selftest", "clitest", "samples", "verify", "check")
ARG_HINTS = {"fingerprint": " [--update]", "samples": " [目录]", "verify": " [目录]",
             "check": " <文件或目录>... [--principal p.json] [--spec s.json]"}
# 第十九轮（G-21 第二批，ADR-HSF-046）：结构化参数界。`check` 首次启用**下界**——
# 缺路径本来就在 main() 里 exit=2，广告形状 `<文件或目录>...` 至少 1 个是显式契约（min=1）。
# 上界按「min + 文案广告的可选位置参数数」写：check 文案里两个方括号都是 `--` 旗标，
# 可选位置参数为 0，故 (1, 1)；`...` 的可重复面是运行时行为不是文案承诺，不进 ARG_SPEC——
# 想广告它就在 ARG_HINTS 里加无旗标方括号并同步放宽 max。clitest 断言
# max−min == 文案可选数，结构与文案互相对账。
# `samples`/`verify` 的下界保持 0（第二十轮 ADR-HSF-047 裁定，不再是悬而未决）：省略目录时
# 落在 `default_corpus()`——证据目录下，是语料唯一允许写进仓库内的位置（见 `_corpus_target`）；
# 强制显式目录等于把操作者推去手敲路径，正好把语料写进被审计的工作树（第十三轮事故同型）。
ARG_SPEC = {"manifest": (0, 0), "fingerprint": (0, 0), "selftest": (0, 0), "clitest": (0, 0),
            "samples": (0, 1), "verify": (0, 1), "check": (1, 1)}
USAGE = "用法: conformance.py " + " | ".join(
    mode + ARG_HINTS.get(mode, "") for mode in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**必给位置参数**的个数：方括号里不以 `--` 开头的是可选位置参数（不计），
    `<形状>...` 的无括号位置参数按 1 个计（`...` 是"可重复"不是"可选"）。"""
    if "<" in ARG_HINTS.get(mode, ""):
        return 1
    return 0


def implemented_modes() -> set:
    """从本文件 main() 的 AST 里取 `mode == "..."` 字面量，不另写一份清单。"""
    tree = ast.parse(Path(__file__).resolve().read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    found = set()
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Compare) and isinstance(node.left, ast.Name)
                and node.left.id == "mode"):
            continue
        for op, comp in zip(node.ops, node.comparators):
            if (isinstance(op, ast.Eq) and isinstance(comp, ast.Constant)
                    and isinstance(comp.value, str)):
                found.add(comp.value)
    return found


def _cli_call(argv_tail) -> tuple:
    """在进程内跑一次 main()，捕获退出码与两个输出流；SystemExit 记为 'EXIT' 并留文本。
    崩溃也当成一种判定结果记下来（第七/九轮同类教训：未捕获异常不是判定）。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            return main(["conformance.py"] + list(argv_tail)), out.getvalue(), err.getvalue()
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else "EXIT"
            return code, out.getvalue(), (err.getvalue() + " " + str(exc.code or ""))
        except Exception as exc:                                # noqa: BLE001
            return ("CRASH", out.getvalue(),
                    "%s: %s" % (type(exc).__name__, exc))


def clitest() -> dict:
    findings, cases = [], 0
    declared = list(USAGE_MODES)
    implemented = implemented_modes()
    undocumented = sorted(implemented - set(declared))
    unimplemented = sorted(set(declared) - implemented)
    if undocumented or unimplemented:
        findings.append({"case": "命令广告面 vs 实现面", "expect": "两侧相等",
                         "got": "未实现=%s 未广告=%s" % (unimplemented, undocumented)})
    cases += 1
    stray_hints = sorted(set(ARG_HINTS) - set(declared))
    if stray_hints:
        cases += 1
        findings.append({"case": "参数提示挂在了未广告的模式上", "expect": "无孤儿提示",
                         "got": ",".join(stray_hints)})
    cases += 1
    if set(ARG_SPEC) != set(declared):
        findings.append({"case": "ARG_SPEC 与 USAGE_MODES 同源", "expect": "键集合相等",
                         "got": {"spec": sorted(ARG_SPEC), "modes": sorted(declared)}})
    else:
        for mode in declared:
            lo, hi = ARG_SPEC[mode]
            adv = advertised_positional(mode)
            if lo > hi or lo != adv:
                findings.append({"case": "ARG_SPEC 与用法文案对账:%s" % mode,
                                 "expect": "必给位置参数 %d 个、界=%s" % (adv, (lo, hi)),
                                 "got": "漂移"})
                break
    cases += 1
    if ARG_SPEC["check"][0] < 1:
        findings.append({"case": "ARG_SPEC 下界（ADR-HSF-046 首次启用）",
                         "expect": "check 至少 1 个必给参数", "got": ARG_SPEC["check"]})
    missing_in_usage = [m for m in declared if m not in USAGE]
    if missing_in_usage:
        cases += 1
        findings.append({"case": "用法串包含全部广告模式", "expect": "全部出现",
                         "got": ",".join(missing_in_usage)})
    corpus_files = 1 + 1 + len(mutations())          # 合法 + 重复 + 每条变异一份负样本
    with tempfile.TemporaryDirectory(prefix="conformance-clitest-") as raw:
        tmp = Path(raw)
        old_log, old_baseline = globals()["LOG_DIR"], globals()["BASELINE"]
        globals()["LOG_DIR"] = tmp / "evidence"
        (tmp / "empty").mkdir(parents=True, exist_ok=True)
        try:
            cases += _expect(findings, "--help 打印与 USAGE 同源的用法并 exit=0", ["--help"], 0, "用法:")
            cases += _expect(findings, "manifest 打印契约自述", ["manifest"], 0,
                             '"errorCodes"',
                             extra=lambda text: (
                                 set(json.loads(text).get("errorCodes") or [])
                                 == set(pe.ERROR_CODES)) or "errorCodes 与 ERROR_CODES 全集不等")
            cases += _expect(findings, "fingerprint 与已提交基线一致", ["fingerprint"], 0,
                             "fingerprint=PASS")
            cases += _expect(findings, "selftest 全绿（含证据写入临时目录）", ["selftest"], 0,
                             "selftest=PASS")
            cases += _expect(findings, "samples 生成语料", ["samples", str(tmp / "corpus")], 0,
                             "samples=PASS",
                             extra=lambda text: ("files=%d" % corpus_files in text)
                             or "语料份数不是 %d" % corpus_files)
            cases += _expect(findings, "verify 逐条比对语料", ["verify", str(tmp / "corpus")], 0,
                             "verify=PASS")
            cases += _expect(findings, "verify 语料缺失必红（不得现场自造语料自证）",
                             ["verify", str(tmp / "no-corpus")], 1, "verify=FAIL")
            stray = tmp / "stray"
            _cli_call(["samples", str(stray)])
            (stray / CORPUS_DIRNAME / "zz_stray.json").write_text("{}", encoding="utf-8")
            cases += _expect(findings, "samples 磁盘上有孤儿文件必红（份数必须来自实测）",
                             ["samples", str(stray)], 1, "samples=FAIL")
            cases += _expect(findings, "samples 多余参数 exit=2（不接受被忽略的参数）",
                             ["samples", str(tmp / "c1"), str(tmp / "c2")], 2, "用法")
            cases += _expect(findings, "samples 落在被审计仓库内 exit=2（证据不得写进扫描面）",
                             ["samples", str(ROOT / "leak-probe")], 2, "语料不得写进门禁自己扫描的面")
            cases += _expect(findings, "verify 落在被审计仓库内 exit=2（同一条边界）",
                             ["verify", str(ROOT / "leak-probe")], 2, "语料不得写进门禁自己扫描的面")
            # ADR-HSF-047 裁定：默认语料目录保留，所以下界是 0；改下界必须先改这条裁定。
            # 后两条实跑证明「裸跑 samples 写的目录」就是「裸跑 verify 读的目录」——两处若不同源，
            # verify 会因缺 expected.json 当场红。
            if ARG_SPEC["samples"] != (0, 1) or ARG_SPEC["verify"] != (0, 1):
                findings.append({"case": "默认语料目录裁定（ADR-HSF-047）",
                                 "expect": "samples/verify 的界为 (0, 1)：目录可省",
                                 "got": {"samples": list(ARG_SPEC["samples"]),
                                         "verify": list(ARG_SPEC["verify"])}})
            cases += 1
            # 目录名本身也是文档口径（docs/00 §9.17、docs/05 §12、docs/25 §17.19 写的都是
            # `logs/conformance/samples/`）：只钉「在证据目录下」的话，改名成 corpus/ 自证照样绿
            # （第二十轮反证 D8 首跑即如此）。这里独立再写一遍文档里的名字，两处必须相等。
            if default_corpus() != LOG_DIR / "samples":
                findings.append({"case": "默认语料目录 = 证据目录下的 samples/（文档原文口径）",
                                 "expect": str(LOG_DIR / "samples"), "got": str(default_corpus())})
            cases += 1
            cases += _expect(findings, "samples 裸跑落在默认语料目录（证据目录下）", ["samples"], 0,
                             "samples=PASS",
                             extra=lambda text: ("dir=%s" % default_corpus()) in text
                             or "dir= 不是默认语料目录 %s" % default_corpus())
            cases += _expect(findings, "verify 裸跑读的就是 samples 裸跑写的那个目录", ["verify"], 0,
                             "verify=PASS")
            cases += _expect(findings, "fingerprint 传目录 exit=2（该模式不接受参数）",
                             ["fingerprint", str(tmp / "corpus")], 2, "用法")
            cases += _expect(findings, "selftest 传参数 exit=2（该模式不接受参数）",
                             ["selftest", str(tmp / "corpus")], 2, "用法")
            events = tmp / "corpus" / CORPUS_DIRNAME
            cases += _expect(findings, "check 合法样本 exit=0",
                             ["check", str(events / "01_accepted.json")], 0, "check=PASS")
            cases += _expect(findings, "check 负样本 exit=1 并给出错误码",
                             ["check", str(events / "neg-01.json")], 1, "E_BODY_SHAPE")
            cases += _expect(findings, "check 缺路径 exit=2（用法而非崩溃）", ["check"], 2, "用法")
            cases += _expect(findings, "未广告模式 exit=2", ["not-a-mode"], 2, "用法")
            cases += _expect(findings, "check 输入不存在被拒",
                             ["check", str(tmp / "nope.json")], "EXIT", "输入不存在")
            cases += _expect(findings, "check 空目录被拒",
                             ["check", str(tmp / "empty")], "EXIT", "没有 .json 样本")
            cases += _expect(findings, "check 选项缺取值 exit=2（不得抛 IndexError）",
                             ["check", "x.json", "--principal"], 2, "用法")
            (tmp / "empty").mkdir(parents=True, exist_ok=True)
            profile = tmp / "profile.json"
            profile.write_text(json.dumps({"allowedEventTypes": ["NotRegisteredAnywhere"]}),
                               encoding="utf-8")
            cases += _expect(findings, "外部 profile 不得扩权",
                             ["check", "--principal", str(profile), str(events / "01_accepted.json")],
                             "EXIT", "未登记")
            specs = tmp / "eventtypes.json"
            specs.write_text(json.dumps({
                name: {"ruleCode": s.rule_code, "metric": s.metric,
                       "severities": sorted(s.severities), "reviewBelow": s.review_below,
                       "requiresParcel": s.requires_parcel}
                for name, s in sandbox_specs().items()}), encoding="utf-8")
            cases += _expect(findings, "check --spec 读外部事件类型表",
                             ["check", "--spec", str(specs), str(events / "01_accepted.json")],
                             0, "check=PASS")
            narrow = tmp / "narrow.json"
            narrow.write_text(json.dumps({"allowedEventTypes": [SANDBOX_TYPES[0]]}), encoding="utf-8")
            cases += _expect(findings, "check --principal 允许收窄授权",
                             ["check", "--principal", str(narrow), str(events / "01_accepted.json")],
                             0, "accepted=1")
            baseline = tmp / "baseline.json"
            globals()["BASELINE"] = baseline
            cases += _expect(findings, "fingerprint --update 写出可回读的基线",
                             ["fingerprint", "--update"], 0, "baseline=")
            if baseline.is_file():
                cases += 1
                try:
                    rep = fingerprint_check(json.loads(baseline.read_text(encoding="utf-8")))
                    ok = rep["status"] == "PASS"
                except Exception as exc:                        # noqa: BLE001
                    ok, rep = False, "读取失败: %s" % exc
                if not ok:
                    findings.append({"case": "fingerprint --update 的产物自洽",
                                     "expect": "PASS", "got": str(rep)})
            else:
                cases += 1
                findings.append({"case": "fingerprint --update 的产物自洽",
                                 "expect": "写出基线文件", "got": "未写出"})
        finally:
            globals()["LOG_DIR"], globals()["BASELINE"] = old_log, old_baseline
    return {"status": "PASS" if not findings else "FAIL", "modes": {"declared": declared,
                    "implemented": sorted(implemented)}, "cases": cases,
            "violations": len(findings), "findings": findings,
            "note": "clitest 只证明命令面（模式、退出码、输出形状）与广告一致；判定面仍由 selftest/verify 负责"}


def _expect(findings, case, argv_tail, want_rc, fragment, extra=None) -> int:
    rc, out, err = _cli_call(argv_tail)
    ok = rc == want_rc and fragment in (out + err)
    detail = None
    if ok and extra is not None:
        detail = extra(out)
        ok = detail is True or detail is None
    if not ok:
        tail = (err.strip() or out.strip()).replace("\n", " / ")[-260:]
        findings.append({"case": case, "expect": "rc=%s 含 %r" % (want_rc, fragment),
                         "got": "rc=%s | %s%s" % (rc, "缺 " + fragment + " | "
                                                  if fragment not in (out + err) else "",
                                                  detail if isinstance(detail, str) else tail)})
    return 1


def _corpus_target(mode: str, raw: str):
    """语料目录只能落在仓库之外，或落在证据目录 `logs/conformance/` 里。

    起因（第十三轮现测）：clitest 用相对参数 `samples a b` 探多余参数，旧实现按 `rest[0]` 取目录，
    于是往被审计的工作树里写了 56 个语料文件，`static_gate` 的 `files` 当场从 226 涨到 282。
    门禁把证据写进自己扫描的面，等于让取证动作改变被取证对象——指标漂移只是表面，
    真正的问题是它能在仓库里造出看起来像交付物的文件。
    """
    target = Path(raw).resolve()
    inside_repo = target == ROOT or ROOT in target.parents
    inside_evidence = target == LOG_DIR or LOG_DIR in target.parents
    if inside_repo and not inside_evidence:
        print("用法: conformance.py %s 的目录落在被审计的仓库内（%s）且不在证据目录 %s 下 —— "
              "语料不得写进门禁自己扫描的面" % (mode, target, LOG_DIR), file=sys.stderr)
        return None
    return target


def default_corpus() -> Path:
    """`samples`/`verify` 省略目录参数时的语料目录：证据目录下的 `samples/`（ADR-HSF-047 裁定保留）。

    每次调用现取 `LOG_DIR`：clitest 会把证据目录换到临时目录，裸跑必须跟着落到那里，
    不能在导入时算死一个指向真实仓库的路径。
    """
    return LOG_DIR / "samples"


def main(argv) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    rest = argv[2:]
    if mode in ("-h", "--help"):
        print(USAGE)
        return 0
    if mode in ("manifest", "selftest", "clitest") and rest:
        print("用法: conformance.py %s 不接受参数，多给的 %s 会被忽略——被忽略的参数等于「传什么都绿」"
              % (mode, " ".join(rest)), file=sys.stderr)
        return 2
    if mode == "manifest":
        print(json.dumps(pe.contract_manifest(), ensure_ascii=False, indent=2))
        return 0
    if mode == "fingerprint":
        stray = [a for a in rest if a != "--update"]
        if stray:
            print("用法: conformance.py fingerprint [--update]，不接受目录参数：%s" % " ".join(stray),
                  file=sys.stderr)
            return 2
        report = fingerprint_baseline()
        if "--update" in rest:
            BASELINE.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
                                + os.linesep, encoding="utf-8")
            print("CONFORMANCE baseline=%s fingerprint=%s" % (BASELINE, report["fingerprint"]))
            return 0
        fp = fingerprint_check(report)
        print("CONFORMANCE fingerprint=%s %s drift=%s"
              % (fp["status"], report["fingerprint"], ",".join(fp["drift_fields"]) or "-"))
        return 0 if fp["status"] == "PASS" else 1
    if mode == "selftest":
        report = selftest()
        path = write_evidence("selftest", report)
        for f in report["findings"]:
            print("FINDING | %s expect=%s got=%s" % (f["case"], f.get("expect"), f.get("got", "")))
        for item in report["limitations_confirmed"]:
            print("KNOWN-LIMITATION | %s（详见 KNOWN_LIMITATIONS 与跟踪条目）" % item)
        print("CONFORMANCE selftest=%s cases=%d violations=%d codes=%d/%d reachable=%d "
              "known_limitations=%d evidence=%s"
              % (report["status"], report["cases"], report["violations"],
                 report["codes"]["exercised"], report["codes"]["published"],
                 report["codes"]["reachable"], len(report["limitations_confirmed"]), path))
        return 0 if report["status"] == "PASS" else 1
    if mode == "clitest":
        report = clitest()
        path = write_evidence("clitest", report)
        for f in report["findings"]:
            print("FINDING | %s expect=%s got=%s" % (f["case"], f.get("expect"), f.get("got", "")))
        print("CONFORMANCE clitest=%s cases=%d violations=%d modes=%d/%d evidence=%s"
              % (report["status"], report["cases"], report["violations"],
                 len(report["modes"]["declared"]), len(report["modes"]["implemented"]), path))
        return 0 if report["status"] == "PASS" else 1
    if mode == "samples":
        if len(rest) > 1:
            print("用法: conformance.py samples%s（目录参数只接受一个）" % ARG_HINTS["samples"],
                  file=sys.stderr)
            return 2
        target = _corpus_target("samples", rest[0]) if rest else default_corpus()
        if target is None:
            return 2
        corpus = sample_corpus(target)
        events = target / CORPUS_DIRNAME
        written = sorted(p.name for p in events.glob("*.json")) if events.is_dir() else []
        want = sorted(corpus["files"])
        ok = bool(written) and len(written) == len(want) and set(written) == set(want)
        print("CONFORMANCE samples=%s dir=%s files=%d on_disk=%d accepted=%d duplicates=%d rejected=%d"
              % ("PASS" if ok else "FAIL", target, len(want), len(written),
                 corpus["counts"]["accepted"], corpus["counts"]["duplicates"],
                 corpus["counts"]["rejected"]))
        for name in sorted(set(want) - set(written)):
            print("  MISSING | 语料预期有 %s，磁盘上没有（生成的文件没落地？）" % name, file=sys.stderr)
        for name in sorted(set(written) - set(want)):
            print("  ORPHAN | 磁盘上有 %s，语料预期里没有（谁往门禁目录塞的文件？）" % name, file=sys.stderr)
        return 0 if ok else 1
    if mode == "verify":
        if len(rest) > 1:
            print("用法: conformance.py verify%s（目录参数只接受一个）" % ARG_HINTS["verify"],
                  file=sys.stderr)
            return 2
        target = _corpus_target("verify", rest[0]) if rest else default_corpus()
        if target is None:
            return 2
        if not (target / "expected.json").is_file():
            print("CONFORMANCE verify=FAIL dir=%s 缺 expected.json —— verify 不现场重造语料再自证："
                  "自造的证据只能证明工具没崩，证明不了契约没漂。先显式跑 `conformance.py samples %s`"
                  % (target, target), file=sys.stderr)
            return 1
        report = verify_corpus(target)
        path = write_evidence("verify", report)
        for f in report["findings"]:
            print("FINDING | %s expect=%s got=%s" % (f["sample"], f["expect"], f["got"]))
        print("CONFORMANCE verify=%s cases=%d violations=%d accepted=%d duplicates=%d rejected=%d "
              "evidence=%s" % (report["status"], report["cases"], report["violations"],
                               report["counts"]["accepted"], report["counts"]["duplicates"],
                               report["counts"]["rejected"], path))
        return 0 if report["status"] == "PASS" else 1
    if mode == "check":
        principal, specs = sandbox_principal(), sandbox_specs()
        paths = []
        i = 0
        while i < len(rest):
            arg = rest[i]
            if arg in ("--principal", "--spec"):
                if i + 1 >= len(rest):
                    print("用法: conformance.py check" + ARG_HINTS["check"]
                          + "（%s 缺文件名）" % arg, file=sys.stderr)
                    return 2
                i += 1
                payload = load_json_arg(rest[i])
                if arg == "--principal":
                    principal = principal_from_profile(payload)
                else:
                    specs = specs_from_file(payload)
            else:
                paths.append(arg)
            i += 1
        if not paths:
            print("用法: conformance.py check" + ARG_HINTS["check"], file=sys.stderr)
            return 2
        report = check(paths, principal, specs)
        out = write_evidence("check", report)
        for v in report["findings"]:
            print("REJECT | %s event=%s code=%s %s"
                  % (v["file"], v["eventId"], v["code"], v["detail"]))
        print("CONFORMANCE check=%s events=%d accepted=%d duplicates=%d rejected=%d codes=%s evidence=%s"
              % (report["status"], report["events"], report["accepted"], report["duplicates"],
                 report["rejected"], ",".join(report["codes"]) or "-", out))
        return 0 if report["status"] == "PASS" else 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main(sys.argv))
