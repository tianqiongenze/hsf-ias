# -*- coding: utf-8 -*-
"""W1-7 前置：SSO 交换 + partner_event 契约面 + 告警事件订阅消费者单测。"""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))

import os
os.environ.setdefault("GH_JWT_SECRET", "test-gh-" + os.urandom(8).hex())
os.environ.setdefault("GH_FIELD_KEY", os.urandom(32).hex())

import jwt as pyjwt                                        # noqa: E402
from gh_common import sso                                  # noqa: E402

# ── SSO 交换（F-27；契约 docs/30 §4-3）──────────────────────────────────────────
def test_sso_hs256_roundtrip(monkeypatch):
    monkeypatch.setenv("HSF_JWT_ALG", "HS256")
    monkeypatch.setenv("HSF_JWT_SECRET", "shared-hsf-secret-" + os.urandom(8).hex())
    hsf_token = pyjwt.encode({"sub": "3", "name": "村账号", "roles": ["village"],
                              "exp": 4102444800},
                             os.environ["HSF_JWT_SECRET"], algorithm="HS256")
    claims = sso.verify_hsf_token(hsf_token)
    assert claims["sub"] == "3" and "village" in claims["roles"]


def test_sso_rejects_garbage(monkeypatch):
    monkeypatch.setenv("HSF_JWT_ALG", "HS256")
    monkeypatch.setenv("HSF_JWT_SECRET", "s-" + os.urandom(8).hex())
    with pytest.raises(Exception):
        sso.verify_hsf_token("not-a-token")


def test_sso_rs256_without_key_fails_closed(monkeypatch):
    monkeypatch.setenv("HSF_JWT_ALG", "RS256")
    monkeypatch.delenv("HSF_JWT_PUBLIC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="fail-closed"):
        sso.verify_hsf_token("whatever")


def test_sso_hs256_without_secret_fails_closed(monkeypatch):
    monkeypatch.setenv("HSF_JWT_ALG", "HS256")
    monkeypatch.delenv("HSF_JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="fail-closed"):
        sso.verify_hsf_token("whatever")


# ── partner_event 契约适配器（W1-7；TB-1 断言子集平台侧实现）───────────────────
from gh_common.partner_event import build_event, validate_event  # noqa: E402


def test_partner_event_shape_and_validation():
    ev = build_event(source_system="gh-platform", event_type="device.online",
                     event_id="GH-EV-0001", occurred_at="2026-12-13T09:00:00+08:00",
                     payload={"deviceCode": "G53060000001", "parkCode": "P530600101"})
    problems = validate_event(ev, scope="gh-platform")
    assert problems == [], problems


def test_partner_event_rejects_foreign_source():
    ev = build_event(source_system="gh-platform", event_type="device.online",
                     event_id="GH-EV-0002", occurred_at="2026-12-13T09:00:00+08:00",
                     payload={})
    problems = validate_event(ev, scope="other-tenant")
    assert any("SOURCE" in p or "scope" in p.lower() for p in problems), problems


def test_partner_event_rejects_control_intent():
    ev = build_event(source_system="gh-platform", event_type="device.online",
                     event_id="GH-EV-0003", occurred_at="2026-12-13T09:00:00+08:00",
                     payload={"cmd": "open_valve"})
    problems = validate_event(ev, scope="gh-platform")
    assert problems, "控制意图键未被拒收（TB-1 控制必须走被审接口）"


def test_partner_event_rejects_oversize_body():
    ev = build_event(source_system="gh-platform", event_type="device.online",
                     event_id="GH-EV-0004", occurred_at="2026-12-13T09:00:00+08:00",
                     payload={"blob": "x" * 40000})
    problems = validate_event(ev, scope="gh-platform")
    assert problems, "超体未被拒收"


# ── 告警事件订阅消费者（W1-7；幂等/死信/计数）────────────────────────────────────
from gh_common.alert_consumer import consume_alert_event, stats  # noqa: E402


def _event(event_id, device="G53060000001", park="P530600101"):
    return {"eventId": event_id, "source": "hsf", "type": "alert.raised",
            "occurredAt": "2026-12-13T09:00:00+08:00",
            "payload": {"ruleCode": "RULE_DROUGHT", "deviceCode": device,
                        "metric": "soil_moisture", "trigValue": 5.0,
                        "parkCode": park}}


@pytest.fixture
def consumer(monkeypatch):
    consumed, dead = [], []
    stats_counter = {"ok": 0, "dup": 0, "dead": 0}
    monkeypatch.setattr("gh_common.alert_consumer._persist", consumed.append)
    monkeypatch.setattr("gh_common.alert_consumer._dead_letter",
                        lambda ev, reason: dead.append({"reason": reason, "event": ev}))
    return consumed, dead, stats_counter


def test_consumer_accepts_and_persists(consumer):
    consumed, dead, st = consumer
    consume_alert_event(_event("E1"), stats_counter=st)
    assert len(consumed) == 1 and st["ok"] == 1 and not dead


def test_consumer_idempotent_on_duplicate_event_id(consumer):
    from gh_common import alert_consumer
    alert_consumer.reset_stats()                       # 清模块级 _seen（前序用例可能写过同键）
    consumed, dead, st = consumer
    consume_alert_event(_event("E1"), stats_counter=st)
    consume_alert_event(_event("E1"), stats_counter=st)
    assert len(consumed) == 1 and st["dup"] == 1       # 幂等键=source+event_id


def test_consumer_sends_malformed_to_dead_letter(consumer):
    consumed, dead, st = consumer
    bad = _event("E2")
    del bad["payload"]["deviceCode"]
    consume_alert_event(bad, stats_counter=st)
    assert not consumed and len(dead) == 1 and st["dead"] == 1
