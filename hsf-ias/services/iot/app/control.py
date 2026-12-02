# -*- coding: utf-8 -*-
"""水肥执行控制（WP-5 受控增量预案层：纯函数 + 显式注入，无网络/MQTT 依赖）。

对齐：ADR-HSF-030（状态机/联锁/审计/回退口径）、docs/07 §11~§12、docs/06 §12.2 WP-5、
docs/00 §9（受控增量边界）。本模块只产生"候选命令 + 联锁判定 + 哈希链审计"。

安全不变量（单测逐条断言）：
1. 不导入 paho/任何 socket；`hsf/cmd` 仅以常量形式出现在禁止发布的说明里。
2. `ACTUATION_ACCEPTED` 恒为 False；`CONTROL_MODE=live` 时 dispatch 抛错而非下发。
3. 任一联锁输入缺失/过期/矛盾 → fail-safe 阻断（BLOCKED），绝不默认放行。
"""
from __future__ import annotations

import hashlib
import math
import os

# ADR-HSF-030 未转 Accepted 前禁止修改；转 Accepted 须新 ADR + 现场 HAZOP 签署证据。
ACTUATION_ACCEPTED = False

# 下行 topic 仅作为文档常量，本模块不向任何 broker 发布（docs/07 §2.4 ACL 保持关闭）。
CMD_TOPIC_PATTERN = "hsf/cmd/{deviceCode}/{action}"

ORDER_STATES = ("ADVICE_OPEN", "APPROVED", "REJECTED", "VALIDATED", "BLOCKED",
                "QUEUED", "SENT", "ACKED", "VERIFIED", "FAILED", "CANCELLED")

# ADR-HSF-030 §2 候选生命周期：ADVICE_OPEN→APPROVED/REJECTED→VALIDATED/BLOCKED→
# QUEUED→SENT→ACKED→VERIFIED/FAILED/CANCELLED
TRANSITIONS = {
    "ADVICE_OPEN": frozenset({"APPROVED", "REJECTED", "CANCELLED"}),
    "APPROVED": frozenset({"VALIDATED", "BLOCKED", "CANCELLED"}),
    "VALIDATED": frozenset({"QUEUED", "BLOCKED", "CANCELLED"}),
    "QUEUED": frozenset({"SENT", "ACKED", "BLOCKED", "CANCELLED"}),
    "SENT": frozenset({"ACKED", "FAILED", "CANCELLED"}),
    "ACKED": frozenset({"VERIFIED", "FAILED"}),
    "REJECTED": frozenset(),
    "BLOCKED": frozenset(),
    "VERIFIED": frozenset(),
    "FAILED": frozenset(),
    "CANCELLED": frozenset(),
}

# 联锁码（缺失/过期/矛盾一律阻断）
INTERLOCK_CODES = (
    "BINDING_INVALID", "CLOCK_UNSYNCHRONISED", "COMMAND_TTL_EXPIRED", "COMMAND_REPLAY",
    "DEVICE_OFFLINE", "DEVICE_UNAVAILABLE", "FLOW_OUT_OF_RANGE", "PRESSURE_OUT_OF_RANGE",
    "WATER_QUOTA_EXCEEDED", "FROST_RISK", "RUNTIME_LIMIT_EXCEEDED", "ESTOP_ACTIVE",
    "MANUAL_OVERRIDE", "SENSOR_STALE", "SENSOR_QUALITY_REJECTED", "SENSOR_CONFLICT",
)

HUMAN_PRINCIPALS = frozenset({"admin", "county", "town", "village", "keeper", "coop"})
# 高风险场景须双人复核（ADR-HSF-030 §3）
HIGH_RISK_ROLES = frozenset({"county", "town", "admin"})

DEFAULTS = {
    "mode": "off",                # CONTROL_MODE: off|shadow|live（live 恒被门禁拒绝）
    "max_clock_skew_s": 5,        # CTRL_MAX_CLOCK_SKEW_S
    "sensor_max_age_s": 3600,     # CTRL_SENSOR_MAX_AGE_S
    "command_ttl_s": 300,         # CTRL_CMD_TTL_S
    "max_runtime_s": 3600,        # CTRL_MAX_RUNTIME_S 单次最长连续运行
    "max_volume_m3": 500.0,       # CTRL_MAX_VOLUME_M3 单命令水量硬上限
    "dual_approval_volume_m3": 100.0,  # CTRL_DUAL_APPROVAL_M3 达到即需双人
    "min_flow_m3h": 0.5,          # CTRL_MIN_FLOW_M3H
    "max_flow_m3h": 120.0,        # CTRL_MAX_FLOW_M3H
    "min_pressure_mpa": 0.05,      # CTRL_MIN_PRESSURE_MPA
    "max_pressure_mpa": 0.60,     # CTRL_MAX_PRESSURE_MPA
    "frost_limit_c": 2.0,         # CTRL_FROST_LIMIT_C 低于此温度禁止灌溉
    "sensor_conflict_delta": 15.0,  # CTRL_SENSOR_CONFLICT 同地块多探针墒情极差阈值（%）
    "policy_version": "ctrl-policy-1.0",  # CTRL_POLICY_VERSION
}

ACCEPTED_QUALITY = frozenset({"OK", "GOOD"})


class ControlGateError(RuntimeError):
    """控制门禁拒绝（未获批准、越权、非法状态迁移）。"""


def load_policy() -> dict:
    """启动读 env（缺省冻结值），显式传入纯函数便于单测构造。"""
    p = {
        "mode": (os.environ.get("CONTROL_MODE") or DEFAULTS["mode"]).strip().lower(),
        "max_clock_skew_s": float(os.environ.get("CTRL_MAX_CLOCK_SKEW_S", DEFAULTS["max_clock_skew_s"])),
        "sensor_max_age_s": float(os.environ.get("CTRL_SENSOR_MAX_AGE_S", DEFAULTS["sensor_max_age_s"])),
        "command_ttl_s": float(os.environ.get("CTRL_CMD_TTL_S", DEFAULTS["command_ttl_s"])),
        "max_runtime_s": float(os.environ.get("CTRL_MAX_RUNTIME_S", DEFAULTS["max_runtime_s"])),
        "max_volume_m3": float(os.environ.get("CTRL_MAX_VOLUME_M3", DEFAULTS["max_volume_m3"])),
        "dual_approval_volume_m3": float(os.environ.get("CTRL_DUAL_APPROVAL_M3", DEFAULTS["dual_approval_volume_m3"])),
        "min_flow_m3h": float(os.environ.get("CTRL_MIN_FLOW_M3H", DEFAULTS["min_flow_m3h"])),
        "max_flow_m3h": float(os.environ.get("CTRL_MAX_FLOW_M3H", DEFAULTS["max_flow_m3h"])),
        "min_pressure_mpa": float(os.environ.get("CTRL_MIN_PRESSURE_MPA", DEFAULTS["min_pressure_mpa"])),
        "max_pressure_mpa": float(os.environ.get("CTRL_MAX_PRESSURE_MPA", DEFAULTS["max_pressure_mpa"])),
        "frost_limit_c": float(os.environ.get("CTRL_FROST_LIMIT_C", DEFAULTS["frost_limit_c"])),
        "sensor_conflict_delta": float(os.environ.get("CTRL_SENSOR_CONFLICT", DEFAULTS["sensor_conflict_delta"])),
        "policy_version": os.environ.get("CTRL_POLICY_VERSION") or DEFAULTS["policy_version"],
    }
    if p["mode"] not in ("off", "shadow", "live"):
        p["mode"] = "off"
    return p


# ── 审计哈希链（不可篡改留痕：actor/时间/输入/模型/参数/策略版本）─────────────────
def audit_digest(prev: str, entry: dict) -> str:
    payload = "|".join([prev, str(entry.get("seq")), entry["action"], entry["actor"],
                        entry["at"], entry.get("from_state") or "-", entry.get("to_state") or "-",
                        entry.get("evidence_hash") or "-"])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def append_audit(order: dict, action: str, actor: str, at: str, *,
                 from_state: str | None = None, to_state: str | None = None,
                 detail: dict | None = None) -> dict:
    """返回新 order（原对象不改），审计条目按 seq 链式哈希。"""
    audit = list(order.get("audit") or [])
    prev = audit[-1]["digest"] if audit else "GENESIS"
    entry = {"seq": len(audit), "action": action, "actor": actor, "at": at,
             "from_state": from_state, "to_state": to_state,
             "model": order.get("model"), "params_version": order.get("params_version"),
             "policy_version": order.get("policy_version"),
             "evidence_hash": evidence_hash(detail) if detail else None,
             "detail": detail or {}}
    entry["digest"] = audit_digest(prev, entry)
    audit.append(entry)
    new = dict(order)
    new["audit"] = audit
    return new


def evidence_hash(detail: dict) -> str:
    canonical = "|".join(f"{k}={detail[k]}" for k in sorted(detail))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def verify_chain(order: dict) -> bool:
    audit = order.get("audit") or []
    prev = "GENESIS"
    for index, entry in enumerate(audit):
        if entry.get("seq") != index:
            return False
        if audit_digest(prev, entry) != entry.get("digest"):
            return False
        prev = entry["digest"]
    return True


# ── 建单 ────────────────────────────────────────────────────────────────
def create_order(*, advice_id: str, parcel_code: str, device_code: str, scope: dict,
                 volume_m3: float, runtime_s: float, model: dict, params_version: str,
                 policy: dict, created_at: str) -> dict:
    """由灌溉建议建控制工单（状态 ADVICE_OPEN）。volume/runtime 非法即拒绝。"""
    if not (isinstance(volume_m3, (int, float)) and math.isfinite(volume_m3) and 0 < volume_m3):
        raise ControlGateError("volume_m3 必须是正的有限数")
    if not (isinstance(runtime_s, (int, float)) and math.isfinite(runtime_s) and 0 < runtime_s):
        raise ControlGateError("runtime_s 必须是正的有限数")
    if volume_m3 > policy["max_volume_m3"]:
        raise ControlGateError(f"单命令水量超硬上限 {policy['max_volume_m3']}m³")
    if runtime_s > policy["max_runtime_s"]:
        raise ControlGateError(f"连续运行时长超硬上限 {policy['max_runtime_s']}s")
    for key in ("county_code", "village_code"):
        if not str(scope.get(key) or "").strip():
            raise ControlGateError(f"scope.{key} 缺失（控制主体必须按最小范围授权）")
    order = {
        "order_id": _digest(f"{advice_id}|{parcel_code}|{device_code}|{created_at}")[:24],
        "advice_id": advice_id, "parcel_code": parcel_code.strip(), "device_code": device_code.strip(),
        "scope": dict(scope), "volume_m3": round(float(volume_m3), 2),
        "runtime_s": round(float(runtime_s), 2), "model": dict(model),
        "params_version": params_version, "policy_version": policy["policy_version"],
        "state": "ADVICE_OPEN", "approvals": [], "audit": [], "created_at": created_at,
        "command_id": None,
    }
    return append_audit(order, "CREATED", "system:iot", created_at, to_state="ADVICE_OPEN",
                        detail={"advice_id": advice_id, "volume_m3": order["volume_m3"],
                                "runtime_s": order["runtime_s"]})


def is_high_risk(order: dict, policy: dict) -> bool:
    return float(order["volume_m3"]) >= float(policy["dual_approval_volume_m3"])


# ── 授权与复核 ────────────────────────────────────────────────────────────
def can_approve(actor: dict, order: dict, policy: dict) -> tuple[bool, str]:
    """人类主体 + 范围覆盖（县/村/设备/地块最小范围）。外部 AI/视频/service 主体恒拒绝。

    高风险（大水量）场景的"至少一名 senior + 双人"要求在 approve() 收敛时校验，
    现场授权人（village/keeper）可参与复核，但不能单独构成高风险放行。"""
    kind = str(actor.get("kind") or "")
    if kind != "human":
        return False, "NON_HUMAN_PRINCIPAL"
    role = str(actor.get("role") or "")
    if role not in HUMAN_PRINCIPALS:
        return False, "UNKNOWN_ROLE"
    scope = order["scope"]
    for key in ("county_code", "village_code"):
        wanted = str(scope.get(key) or "")
        granted = str(actor.get("scope", {}).get(key) or "")
        if granted and granted != wanted:
            return False, f"SCOPE_MISMATCH:{key}"
        if not granted:
            return False, f"SCOPE_MISSING:{key}"
    if actor.get("device_code") and actor["device_code"] != order["device_code"]:
        return False, "SCOPE_MISMATCH:device_code"
    if actor.get("parcel_code") and actor["parcel_code"] != order["parcel_code"]:
        return False, "SCOPE_MISMATCH:parcel_code"
    return True, "OK"


def approve(order: dict, actor: dict, policy: dict, *, decision: str, reason: str, at: str) -> dict:
    """人工复核：APPROVED/REJECTED。高风险需两名不同人类主体且含一名 senior。"""
    if decision not in ("APPROVED", "REJECTED"):
        raise ControlGateError("decision 必须是 APPROVED 或 REJECTED")
    ok, why = can_approve(actor, order, policy)
    if not ok:
        raise ControlGateError(f"审批越权拒绝：{why}")
    if order["state"] != "ADVICE_OPEN":
        raise ControlGateError(f"非法状态迁移：{order['state']}→{decision}")
    approvals = list(order["approvals"])
    principal = str(actor["principal_id"])
    if any(a["principal_id"] == principal for a in approvals):
        raise ControlGateError("同一主体重复审批不计为双人复核")
    approvals.append({"principal_id": principal, "role": actor["role"], "decision": decision,
                      "reason": reason, "at": at})
    new = dict(order)
    new["approvals"] = approvals
    new = append_audit(new, "APPROVAL_RECORDED", principal, at, detail={
        "decision": decision, "approvals": len(approvals), "high_risk": is_high_risk(order, policy)})
    if decision == "REJECTED":
        return _set_state(new, "REJECTED", principal, at, detail={"reason": reason})
    senior = [a for a in approvals if a["role"] in HIGH_RISK_ROLES]
    if is_high_risk(order, policy) and (len(approvals) < 2 or not senior):
        return new  # 复核未齐，保持 ADVICE_OPEN
    return _set_state(new, "APPROVED", principal, at, detail={"approvals": len(approvals)})


def _set_state(order: dict, to_state: str, actor: str, at: str, *, detail: dict | None = None) -> dict:
    if to_state not in ORDER_STATES:
        raise ControlGateError(f"未知状态 {to_state}")
    if to_state not in TRANSITIONS[order["state"]]:
        raise ControlGateError(f"非法状态迁移：{order['state']}→{to_state}")
    new = dict(order)
    from_state = new["state"]
    new["state"] = to_state
    return append_audit(new, f"STATE_{to_state}", actor, at, from_state=from_state,
                        to_state=to_state, detail=detail)


# ── 硬联锁（fail-safe）────────────────────────────────────────────────────
def _num(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def evaluate_interlocks(order: dict, signals: dict, policy: dict, *, now_epoch: float,
                        seen_command_ids: frozenset | set = frozenset()) -> dict:
    """返回 {"blocked": [码...], "observed": {...}}；输入缺失/过期/矛盾一律计入 blocked。"""
    blocked: list[str] = []
    observed: dict = {}
    binding = signals.get("device_parcel_binding")
    observed["binding"] = binding
    if str(binding or "").strip() != order["parcel_code"]:
        blocked.append("BINDING_INVALID")

    skew = _num(signals.get("clock_skew_s"))
    observed["clock_skew_s"] = skew
    if skew is None or abs(skew) > policy["max_clock_skew_s"]:
        blocked.append("CLOCK_UNSYNCHRONISED")

    issued = _num(signals.get("command_issued_at_epoch"))
    if issued is None or (now_epoch - issued) > policy["command_ttl_s"]:
        blocked.append("COMMAND_TTL_EXPIRED")
    if str(signals.get("command_id") or "") in set(seen_command_ids) or not str(
            signals.get("command_id") or "").strip():
        blocked.append("COMMAND_REPLAY")

    for flag, code in (("device_online", "DEVICE_OFFLINE"),
                       ("estop_active", "ESTOP_ACTIVE"),
                       ("manual_override", "MANUAL_OVERRIDE")):
        value = signals.get(flag)
        observed[flag] = value
        if flag == "device_online":
            if value is not True:
                blocked.append(code)
        elif value is not False:
            blocked.append(code)

    avail = signals.get("device_available")
    observed["device_available"] = avail
    if avail is not True:
        blocked.append("DEVICE_UNAVAILABLE")

    flow = _num(signals.get("flow_m3h"))
    observed["flow_m3h"] = flow
    if flow is None or not (policy["min_flow_m3h"] <= flow <= policy["max_flow_m3h"]):
        blocked.append("FLOW_OUT_OF_RANGE")

    pressure = _num(signals.get("pressure_mpa"))
    observed["pressure_mpa"] = pressure
    if pressure is None or not (policy["min_pressure_mpa"] <= pressure <= policy["max_pressure_mpa"]):
        blocked.append("PRESSURE_OUT_OF_RANGE")

    remaining = _num(signals.get("water_quota_remaining_m3"))
    observed["water_quota_remaining_m3"] = remaining
    if remaining is None or float(remaining) < float(order["volume_m3"]):
        blocked.append("WATER_QUOTA_EXCEEDED")

    temp_min = _num(signals.get("air_temp_min_c"))
    observed["air_temp_min_c"] = temp_min
    if temp_min is None or temp_min <= policy["frost_limit_c"]:
        blocked.append("FROST_RISK")

    if float(order["runtime_s"]) > float(policy["max_runtime_s"]):
        blocked.append("RUNTIME_LIMIT_EXCEEDED")

    readings = signals.get("soil_readings") or []
    fresh = []
    for r in readings:
        age = _num(r.get("age_s"))
        if age is None or age > policy["sensor_max_age_s"]:
            blocked.append("SENSOR_STALE")
            break
        if str(r.get("quality") or "").upper() not in ACCEPTED_QUALITY:
            blocked.append("SENSOR_QUALITY_REJECTED")
            break
        fresh.append(_num(r.get("theta_pct")))
    else:
        observed["sensor_count"] = len(fresh)
        if not fresh or any(v is None for v in fresh):
            blocked.append("SENSOR_STALE")
        elif (max(fresh) - min(fresh)) > policy["sensor_conflict_delta"]:
            blocked.append("SENSOR_CONFLICT")
    return {"blocked": sorted(set(blocked)), "observed": observed,
            "passed": not blocked}


def validate(order: dict, signals: dict, policy: dict, *, actor: str, now_epoch: float,
             at: str, seen_command_ids: frozenset | set = frozenset()) -> dict:
    """APPROVED→VALIDATED/BLOCKED；联锁不过即 fail-safe 阻断并落审计。"""
    verdict = evaluate_interlocks(order, signals, policy, now_epoch=now_epoch,
                                  seen_command_ids=seen_command_ids)
    detail = {"blocked": verdict["blocked"], "observed": _hashable_observed(verdict["observed"]),
              "interlock_set": sorted(INTERLOCK_CODES)}
    if verdict["passed"]:
        new = dict(order)
        new["interlocks"] = verdict["observed"]
        return _set_state(new, "VALIDATED", actor, at, detail=detail)
    return _set_state(order, "BLOCKED", actor, at, detail=detail)


def _hashable_observed(observed: dict) -> dict:
    return {k: v for k, v in observed.items() if isinstance(v, (str, int, float, bool, type(None)))}


# ── 命令构造与"永不发布"派发 ───────────────────────────────────────────────
def build_command(order: dict, *, actor: str, at: str, nonce: str) -> dict:
    """VALIDATED→QUEUED，产出候选命令（幂等 command_id + TTL + nonce），不含任何发布动作。"""
    if order["state"] != "VALIDATED":
        raise ControlGateError(f"仅 VALIDATED 可排队，当前 {order['state']}")
    if not str(nonce or "").strip():
        raise ControlGateError("nonce 缺失（重放保护前置条件）")
    command_id = _digest(f"{order['order_id']}|{order['device_code']}|{nonce}")[:32]
    new = dict(order)
    new["command_id"] = command_id
    new = _set_state(new, "QUEUED", actor, at, detail={"command_id": command_id, "nonce": nonce})
    return {"command": {"command_id": command_id, "device_code": order["device_code"],
                        "action": "IRRIGATE", "volume_m3": order["volume_m3"],
                        "runtime_s": order["runtime_s"], "nonce": nonce,
                        "issued_at": at, "policy_version": order["policy_version"],
                        "model": order["model"]},
            "order": new,
            "topic_template": CMD_TOPIC_PATTERN.format(deviceCode=order["device_code"],
                                                        action="IRRIGATE")}


def dispatch(command: dict, order: dict, policy: dict, *, transport=None,
             actor: str = "system:iot", at: str) -> dict:
    """派发闸门：off/shadow 恒不触碰 transport；live 在 ADR-030 未 Accepted 前抛错。"""
    mode = policy["mode"]
    if mode in ("off", "shadow"):
        return {"sent": False, "reason": f"MODE_{mode.upper()}", "order": order}
    if not ACTUATION_ACCEPTED:
        raise ControlGateError("ACTUATION_GATE_CLOSED：ADR-HSF-030 仍为 Proposed，禁止下发真实命令")
    if transport is None:
        raise ControlGateError("live 模式必须显式注入经批准的 transport")
    if order["state"] != "QUEUED":
        raise ControlGateError(f"仅 QUEUED 可派发，当前 {order['state']}")
    transport(command)
    return {"sent": True, "reason": "DISPATCHED",
            "order": _set_state(order, "SENT", actor, at, detail={"command_id": command["command_id"]})}


def reconcile(order: dict, receipt: dict, *, actor: str, at: str, policy: dict,
              channel: str = "device") -> dict:
    """SENT→ACKED→VERIFIED/FAILED：Broker QoS1 ACK 不等于水阀物理动作成功（ADR-HSF-030 §5）。

    channel="manual" 时走 QUEUED→ACKED，仅用于 shadow/人工执行回报（无命令下发），
    必须以现场实测水量作为核验输入；channel="device" 要求状态为 SENT。"""
    if channel not in ("device", "manual"):
        raise ControlGateError("channel 必须是 device 或 manual")
    required = "SENT" if channel == "device" else "QUEUED"
    if order["state"] != required:
        raise ControlGateError(f"{channel} 通道仅 {required} 可对账，当前 {order['state']}")
    if receipt.get("command_id") != order["command_id"]:
        raise ControlGateError("回执 command_id 与命令不一致（重放/串单）")
    new = _set_state(order, "ACKED", actor, at,
                     detail={"ack": bool(receipt.get("ack")), "channel": channel})
    delivered = _num(receipt.get("delivered_volume_m3"))
    expected = float(order["volume_m3"])
    tolerance = max(0.05 * expected, 0.5)
    if not receipt.get("ack") or delivered is None or abs(delivered - expected) > tolerance:
        return _set_state(new, "FAILED", actor, at, detail={
            "ack": bool(receipt.get("ack")), "delivered_volume_m3": delivered,
            "expected_volume_m3": expected, "tolerance": tolerance, "channel": channel})
    return _set_state(new, "VERIFIED", actor, at, detail={
        "delivered_volume_m3": delivered, "expected_volume_m3": expected, "channel": channel})


def cancel(order: dict, *, actor: str, at: str, reason: str) -> dict:
    """人工 override：仅 CANCELLED 可达的状态可取消（终态不可复活）。"""
    if "CANCELLED" not in TRANSITIONS[order["state"]]:
        raise ControlGateError(f"{order['state']} 为终态，不可取消")
    return _set_state(order, "CANCELLED", actor, at, detail={"reason": reason})


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
