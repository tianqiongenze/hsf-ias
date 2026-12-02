# -*- coding: utf-8 -*-
"""WP-5 水肥执行控制预案单测（ADR-HSF-030 不变量逐条取证）。

覆盖：状态机合法/非法迁移、人工复核与越权拒绝、硬联锁 fail-safe（缺输入即阻断）、
重放/TTL、shadow 永不发布、live 门禁、现场/设备对账、哈希链审计防篡改。
"""
import ast
import inspect
import pathlib

import pytest

from app import control as c

PARCEL = "L350121101001 "
DEVICE = "S3501210001"
NOW = 1_770_000_000.0
AT = "2026-11-30T09:00:00+08:00"
POLICY = dict(c.DEFAULTS)


def policy(**over):
    return {**POLICY, **over}


def actor(pid, role="county", kind="human", **over):
    return {"principal_id": pid, "kind": kind, "role": role,
            "scope": {"county_code": "350121", "village_code": "350121101"}, **over}


def order(volume=80.0, runtime=1800.0, **over):
    return c.create_order(advice_id="ADV-0001", parcel_code=PARCEL, device_code=DEVICE,
                          scope={"county_code": "350121", "village_code": "350121101"},
                          volume_m3=volume, runtime_s=runtime,
                          model={"name": "soil-moisture-irr", "version": "1.0"},
                          params_version="irr-1.0", policy=POLICY, created_at=AT, **over)


def signals(**over):
    base = {"device_parcel_binding": PARCEL.strip(), "clock_skew_s": 0.0,
            "command_issued_at_epoch": NOW, "command_id": "cmd-0001",
            "device_online": True, "device_available": True,
            "flow_m3h": 20.0, "pressure_mpa": 0.30, "water_quota_remaining_m3": 1000.0,
            "air_temp_min_c": 15.0, "estop_active": False, "manual_override": False,
            "soil_readings": [{"age_s": 600.0, "quality": "OK", "theta_pct": 38.0}]}
    return {**base, **over}


def approved(vol=80.0):
    o = order(volume=vol)
    o = c.approve(o, actor("u-county-1"), POLICY, decision="APPROVED", reason="墒情 38% 低于起灌线", at=AT)
    if vol >= POLICY["dual_approval_volume_m3"]:
        o = c.approve(o, actor("u-village-1", role="village"), POLICY, decision="APPROVED",
                      reason="现场授权人确认", at=AT)
    return o


def queued(vol=80.0):
    o = c.validate(approved(vol), signals(), POLICY, actor="u-county-1", now_epoch=NOW, at=AT)
    return c.build_command(o, actor="u-county-1", at=AT, nonce="n-1")


# ── 建单校验 ────────────────────────────────────────────────────────────
def test_create_order_rejects_bad_inputs():
    for kwargs in ({"volume_m3": 0}, {"volume_m3": -5}, {"volume_m3": float("nan")},
                   {"volume_m3": float("inf")}, {"runtime_s": 0}, {"runtime_s": float("nan")}):
        base = dict(advice_id="A", parcel_code=PARCEL, device_code=DEVICE,
                    scope={"county_code": "350121", "village_code": "350121101"},
                    volume_m3=80.0, runtime_s=1800.0, model={"name": "m", "version": "1"},
                    params_version="p", policy=POLICY, created_at=AT)
        base.update(kwargs)
        with pytest.raises(c.ControlGateError):
            c.create_order(**base)


def test_create_order_rejects_hard_limits_and_missing_scope():
    with pytest.raises(c.ControlGateError, match="硬上限"):
        order(volume=POLICY["max_volume_m3"] + 1)
    with pytest.raises(c.ControlGateError, match="硬上限"):
        order(runtime=POLICY["max_runtime_s"] + 1)
    with pytest.raises(c.ControlGateError, match="scope"):
        c.create_order(advice_id="A", parcel_code=PARCEL, device_code=DEVICE,
                       scope={"county_code": "350121"}, volume_m3=80.0, runtime_s=1800.0,
                       model={"name": "m", "version": "1"}, params_version="p",
                       policy=POLICY, created_at=AT)


def test_create_order_strips_char_padding_and_opens_state():
    o = order()
    assert o["state"] == "ADVICE_OPEN"
    assert o["parcel_code"] == PARCEL.strip()          # §2.3 CHAR 列宽尾部空格
    assert o["device_code"] == DEVICE
    assert c.verify_chain(o)


# ── 状态机 ──────────────────────────────────────────────────────────────
def test_full_lifecycle_happy_path():
    bundle = queued()
    o = bundle["order"]
    assert o["state"] == "QUEUED"
    o = c.dispatch(bundle["command"], o, policy(mode="shadow"), actor="u-county-1", at=AT)["order"]
    assert o["state"] == "QUEUED"                        # shadow 不推进、不发布
    o = c.reconcile(o, {"command_id": o["command_id"], "ack": True,
                        "delivered_volume_m3": 80.0}, actor="u-village-1", at=AT,
                    policy=POLICY, channel="manual")
    assert o["state"] == "VERIFIED"
    states = [e["to_state"] for e in o["audit"] if e["to_state"]]
    assert states == ["ADVICE_OPEN", "APPROVED", "VALIDATED", "QUEUED", "ACKED", "VERIFIED"]
    assert c.verify_chain(o)


def test_illegal_transitions_rejected():
    o = order()
    for target in ("VALIDATED", "QUEUED", "SENT", "VERIFIED", "ACKED"):
        with pytest.raises(c.ControlGateError, match="非法状态迁移"):
            c._set_state(o, target, "u", AT)


def test_terminal_states_have_no_exit():
    for terminal in ("REJECTED", "BLOCKED", "VERIFIED", "FAILED", "CANCELLED"):
        assert c.TRANSITIONS[terminal] == frozenset()
    o = c.approve(order(), actor("u-1"), POLICY, decision="REJECTED", reason="无需灌溉", at=AT)
    assert o["state"] == "REJECTED"
    with pytest.raises(c.ControlGateError):
        c.approve(o, actor("u-2"), POLICY, decision="APPROVED", reason="x", at=AT)


def test_cancel_only_from_reachable_states():
    for state_case in ("ADVICE_OPEN", "APPROVED", "VALIDATED", "QUEUED"):
        o = order()
        if state_case != "ADVICE_OPEN":
            o = approved()
        if state_case in ("VALIDATED", "QUEUED"):
            o = c.validate(o, signals(), POLICY, actor="u-county-1", now_epoch=NOW, at=AT)
        if state_case == "QUEUED":
            o = c.build_command(o, actor="u-county-1", at=AT, nonce="n-x")["order"]
        assert o["state"] == state_case
        assert c.cancel(o, actor="u-county-1", at=AT, reason="人工接管")["state"] == "CANCELLED"
    done = c.reconcile(queued()["order"], {"command_id": queued()["order"]["command_id"],
                                           "ack": True, "delivered_volume_m3": 80.0},
                       actor="u-1", at=AT, policy=POLICY, channel="manual")
    with pytest.raises(c.ControlGateError, match="终态"):
        c.cancel(done, actor="u-1", at=AT, reason="晚了")


# ── 人工复核与越权 ────────────────────────────────────────────────────────
def test_non_human_principal_cannot_approve():
    for kind, role in (("service", "ai-video"), ("system", "admin"), ("human", "unknown_role")):
        ok, why = c.can_approve(actor("ext-1", role=role, kind=kind), order(), POLICY)
        assert ok is False
        assert why in ("NON_HUMAN_PRINCIPAL", "UNKNOWN_ROLE")
        with pytest.raises(c.ControlGateError, match="越权"):
            c.approve(order(), actor("ext-1", role=role, kind=kind), POLICY,
                      decision="APPROVED", reason="x", at=AT)


def test_cross_scope_approval_denied():
    o = order()
    wrong_county = {"principal_id": "u-2", "kind": "human", "role": "county",
                    "scope": {"county_code": "350122", "village_code": "350121101"}}
    assert c.can_approve(wrong_county, o, POLICY)[0] is False
    missing = {"principal_id": "u-3", "kind": "human", "role": "county", "scope": {}}
    assert c.can_approve(missing, o, POLICY)[1] == "SCOPE_MISSING:county_code"
    dev = actor("u-4", device_code="S9999")
    assert c.can_approve(dev, o, POLICY)[1] == "SCOPE_MISMATCH:device_code"


def test_high_volume_requires_two_incl_senior():
    o = order(volume=200.0)
    assert c.is_high_risk(o, POLICY) is True
    senior_only = c.approve(o, actor("u-county-1"), POLICY, decision="APPROVED", reason="x", at=AT)
    assert senior_only["state"] == "ADVICE_OPEN"         # 复核未齐不得放行
    both = c.approve(senior_only, actor("u-village-1", role="village"), POLICY,
                     decision="APPROVED", reason="现场确认", at=AT)
    assert both["state"] == "APPROVED"
    assert len(both["approvals"]) == 2


def test_duplicate_principal_is_not_dual_approval():
    o = order(volume=200.0)
    o = c.approve(o, actor("u-county-1"), POLICY, decision="APPROVED", reason="x", at=AT)
    with pytest.raises(c.ControlGateError, match="重复审批"):
        c.approve(o, actor("u-county-1"), POLICY, decision="APPROVED", reason="再签", at=AT)


def test_low_volume_single_approver_ok():
    assert approved(vol=50.0)["state"] == "APPROVED"


# ── 硬联锁 fail-safe ─────────────────────────────────────────────────────
@pytest.mark.parametrize("mutation,expected", [
    ({"device_parcel_binding": "L999"}, "BINDING_INVALID"),
    ({"device_parcel_binding": None}, "BINDING_INVALID"),
    ({"clock_skew_s": 60.0}, "CLOCK_UNSYNCHRONISED"),
    ({"clock_skew_s": None}, "CLOCK_UNSYNCHRONISED"),
    ({"command_issued_at_epoch": NOW - 400}, "COMMAND_TTL_EXPIRED"),
    ({"command_issued_at_epoch": None}, "COMMAND_TTL_EXPIRED"),
    ({"command_id": ""}, "COMMAND_REPLAY"),
    ({"device_online": False}, "DEVICE_OFFLINE"),
    ({"device_online": None}, "DEVICE_OFFLINE"),
    ({"device_available": False}, "DEVICE_UNAVAILABLE"),
    ({"flow_m3h": 0.1}, "FLOW_OUT_OF_RANGE"),
    ({"flow_m3h": None}, "FLOW_OUT_OF_RANGE"),
    ({"pressure_mpa": 1.2}, "PRESSURE_OUT_OF_RANGE"),
    ({"pressure_mpa": float("nan")}, "PRESSURE_OUT_OF_RANGE"),
    ({"water_quota_remaining_m3": 10.0}, "WATER_QUOTA_EXCEEDED"),
    ({"water_quota_remaining_m3": None}, "WATER_QUOTA_EXCEEDED"),
    ({"air_temp_min_c": 1.0}, "FROST_RISK"),
    ({"air_temp_min_c": None}, "FROST_RISK"),
    ({"estop_active": True}, "ESTOP_ACTIVE"),
    ({"manual_override": True}, "MANUAL_OVERRIDE"),
    ({"soil_readings": [{"age_s": 7200.0, "quality": "OK", "theta_pct": 38.0}]}, "SENSOR_STALE"),
    ({"soil_readings": [{"age_s": 60.0, "quality": "SUSPECT", "theta_pct": 38.0}]}, "SENSOR_QUALITY_REJECTED"),
    ({"soil_readings": []}, "SENSOR_STALE"),
    ({"soil_readings": [{"age_s": 60.0, "quality": "OK", "theta_pct": 30.0},
                        {"age_s": 60.0, "quality": "OK", "theta_pct": 60.0}]}, "SENSOR_CONFLICT"),
])
def test_each_interlock_blocks_independently(mutation, expected):
    verdict = c.evaluate_interlocks(order(), signals(**mutation), POLICY, now_epoch=NOW)
    assert verdict["passed"] is False
    assert expected in verdict["blocked"], (expected, verdict["blocked"])


def test_healthy_signals_pass():
    verdict = c.evaluate_interlocks(order(), signals(), POLICY, now_epoch=NOW)
    assert verdict["passed"] is True and verdict["blocked"] == []


def test_replay_seen_command_id_blocks():
    verdict = c.evaluate_interlocks(order(), signals(), POLICY, now_epoch=NOW,
                                    seen_command_ids={"cmd-0001"})
    assert "COMMAND_REPLAY" in verdict["blocked"]


def test_validate_blocks_and_is_terminal():
    o = approved()
    blocked = c.validate(o, signals(estop_active=True), POLICY, actor="u-county-1",
                         now_epoch=NOW, at=AT)
    assert blocked["state"] == "BLOCKED"
    entry = [e for e in blocked["audit"] if e["to_state"] == "BLOCKED"][0]
    assert "ESTOP_ACTIVE" in entry["detail"]["blocked"]
    with pytest.raises(c.ControlGateError):
        c.build_command(blocked, actor="u-county-1", at=AT, nonce="n")


def test_validate_requires_approved_state():
    with pytest.raises(c.ControlGateError, match="非法状态迁移"):
        c.validate(order(), signals(), POLICY, actor="u-1", now_epoch=NOW, at=AT)


def test_build_command_guards():
    o = approved()
    with pytest.raises(c.ControlGateError, match="仅 VALIDATED"):
        c.build_command(o, actor="u-1", at=AT, nonce="n")
    val = c.validate(o, signals(), POLICY, actor="u-1", now_epoch=NOW, at=AT)
    with pytest.raises(c.ControlGateError, match="nonce"):
        c.build_command(val, actor="u-1", at=AT, nonce="  ")
    first = c.build_command(val, actor="u-1", at=AT, nonce="n-1")
    second = c.build_command(val, actor="u-1", at=AT, nonce="n-1")
    assert first["command"]["command_id"] == second["command"]["command_id"]   # 幂等
    assert first["topic_template"] == f"hsf/cmd/{DEVICE}/IRRIGATE"
    assert first["order"]["state"] == "QUEUED"


# ── 永不发布 / live 门禁 ─────────────────────────────────────────────────
def test_module_has_no_transport_or_broker_dependency():
    """AST 级取证：控制预案层零 broker/socket/HTTP 依赖，零发布调用。

    不用源码子串匹配——文档字符串里的说明性文字会误命中，AST 才反映真实依赖面。"""
    src = pathlib.Path(inspect.getfile(c)).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "hashlib", "math", "os"}, imported
    forbidden_calls = ("publish", "send_message", "connect", "urlopen")
    offenders = [n.attr for n in ast.walk(tree)
                 if isinstance(n, (ast.Attribute,)) and n.attr in forbidden_calls]
    assert offenders == []


def test_actuation_gate_is_closed():
    assert c.ACTUATION_ACCEPTED is False


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_off_and_shadow_never_touch_transport(mode):
    calls = []

    class Boom:
        def __call__(self, command):
            calls.append(command)
            raise AssertionError("shadow/off 模式不得调用 transport")

    bundle = queued()
    out = c.dispatch(bundle["command"], bundle["order"], policy(mode=mode),
                     transport=Boom(), actor="u-county-1", at=AT)
    assert out["sent"] is False
    assert out["reason"] == f"MODE_{mode.upper()}"
    assert calls == []
    assert out["order"]["state"] == "QUEUED"


def test_live_mode_refused_until_adr_accepted():
    bundle = queued()
    with pytest.raises(c.ControlGateError, match="ACTUATION_GATE_CLOSED"):
        c.dispatch(bundle["command"], bundle["order"], policy(mode="live"),
                   transport=lambda cmd: None, actor="u-county-1", at=AT)


def test_live_mode_requires_injected_transport():
    bundle = queued()
    monkeypatched = monkeypatch_gate()
    try:
        with pytest.raises(c.ControlGateError, match="必须显式注入"):
            c.dispatch(bundle["command"], bundle["order"], policy(mode="live"),
                       transport=None, actor="u-county-1", at=AT)
        calls = []
        out = c.dispatch(bundle["command"], bundle["order"], policy(mode="live"),
                         transport=calls.append, actor="u-county-1", at=AT)
        assert out["sent"] is True and out["order"]["state"] == "SENT"
        assert calls == [bundle["command"]]
    finally:
        monkeypatched()


def monkeypatch_gate():
    original = c.ACTUATION_ACCEPTED
    c.ACTUATION_ACCEPTED = True
    return lambda: setattr(c, "ACTUATION_ACCEPTED", original)


# ── 对账 ────────────────────────────────────────────────────────────────
def test_reconcile_channels_and_verification():
    bundle = queued()
    o = bundle["order"]
    with pytest.raises(c.ControlGateError, match="device"):
        c.reconcile(o, {"command_id": o["command_id"], "ack": True,
                        "delivered_volume_m3": 80.0}, actor="u-1", at=AT, policy=POLICY)
    ok = c.reconcile(o, {"command_id": o["command_id"], "ack": True,
                         "delivered_volume_m3": 80.0}, actor="u-1", at=AT, policy=POLICY,
                     channel="manual")
    assert ok["state"] == "VERIFIED"
    no_ack = c.reconcile(o, {"command_id": o["command_id"], "ack": False,
                             "delivered_volume_m3": 80.0}, actor="u-1", at=AT, policy=POLICY,
                         channel="manual")
    assert no_ack["state"] == "FAILED"
    off = c.reconcile(o, {"command_id": o["command_id"], "ack": True,
                          "delivered_volume_m3": 30.0}, actor="u-1", at=AT, policy=POLICY,
                      channel="manual")
    assert off["state"] == "FAILED"                       # QoS1 ACK ≠ 水阀动作成功
    missing = c.reconcile(o, {"command_id": o["command_id"], "ack": True}, actor="u-1",
                          at=AT, policy=POLICY, channel="manual")
    assert missing["state"] == "FAILED"
    with pytest.raises(c.ControlGateError, match="channel"):
        c.reconcile(o, {"command_id": o["command_id"]}, actor="u-1", at=AT, policy=POLICY,
                    channel="drone")


def test_reconcile_rejects_command_id_mismatch():
    o = queued()["order"]
    with pytest.raises(c.ControlGateError, match="不一致"):
        c.reconcile(o, {"command_id": "other", "ack": True, "delivered_volume_m3": 80.0},
                    actor="u-1", at=AT, policy=POLICY, channel="manual")


# ── 审计链 ──────────────────────────────────────────────────────────────
def test_audit_chain_tamper_detection():
    o = approved()
    assert c.verify_chain(o)
    forged = dict(o)
    forged["audit"] = [dict(e) for e in o["audit"]]
    forged["audit"][1]["actor"] = "intruder"
    assert c.verify_chain(forged) is False


def test_audit_records_model_params_policy_versions():
    o = approved()
    entry = o["audit"][-1]
    assert entry["model"] == {"name": "soil-moisture-irr", "version": "1.0"}
    assert entry["params_version"] == "irr-1.0"
    assert entry["policy_version"] == POLICY["policy_version"]


def test_evidence_hash_is_order_independent():
    assert c.evidence_hash({"a": 1, "b": 2}) == c.evidence_hash({"b": 2, "a": 1})
    assert c.evidence_hash({"a": 1}) != c.evidence_hash({"a": 2})


def test_immutability_of_source_order():
    o = order()
    before = len(o["audit"]), o["state"]
    c.approve(o, actor("u-1"), POLICY, decision="APPROVED", reason="x", at=AT)
    assert (len(o["audit"]), o["state"]) == before


def test_interlock_code_set_is_closed():
    verdict = c.evaluate_interlocks(order(), signals(**{k: None for k in (
        "device_parcel_binding", "clock_skew_s", "command_issued_at_epoch", "command_id",
        "device_online", "device_available", "flow_m3h", "pressure_mpa",
        "water_quota_remaining_m3", "air_temp_min_c", "estop_active", "manual_override")}),
        POLICY, now_epoch=NOW)
    assert verdict["passed"] is False
    assert set(verdict["blocked"]).issubset(set(c.INTERLOCK_CODES))
    assert len(verdict["blocked"]) >= 12                  # 全缺失必须大面积阻断
