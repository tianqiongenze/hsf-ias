# -*- coding: utf-8 -*-
"""gh-green 子图与 REST 单测（P1 W1-6/W1-7 前置：scope 必填判据 + 遥测兜底 + 工单流转）。"""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))

import os
os.environ.setdefault("GH_JWT_SECRET", "test-gh-green-" + os.urandom(8).hex())

from app import repo, main as gh_main                    # noqa: E402
from gh_common.web import Exception429                   # noqa: E402


class _FakeDB:
    """DictCursor 形态替身：按 SQL 关键词路由到内存表。"""
    tables = {"alert": [], "device": [], "wo": []}
    scope_park = None

    @staticmethod
    def execute(sql, args=()):
        U = sql.upper()
        if "GH_BIZ.ALERT_RECORD" in U and "INSERT" in U:
            _FakeDB.tables["alert"].append(dict(zip(
                ["rule_code", "device_code", "metric", "trig_value", "park_code", "state", "trig_time"],
                args)))
            return 1
        if "GH_MD.DEVICE" in U and "INSERT" in U:
            _FakeDB.tables["device"].append(dict(zip(
                ["device_code", "park_code", "block_code", "metric_set", "status", "pwd_salt", "pwd_hash"],
                args)))
            return 1
        if "WORKORDER" in U and "INSERT" in U:
            _FakeDB.tables["wo"].append(dict(zip(
                ["wo_code", "park_code", "state", "reporter_id"], args)))
            _FakeDB.tables["wo"][-1]["assignee_id"] = None
            return 1
        if "WORKORDER" in U and "UPDATE" in U:
            sets = sql.split("SET ")[1].split(" WHERE")[0]
            pairs = [s.strip().split("=") for s in sets.split(",")]
            n = 0
            for r in _FakeDB.tables["wo"]:
                if r["wo_code"] == args[-1]:
                    for col, _ in pairs:
                        r[col.strip()] = None       # 占位，下面按位置覆盖
                    for (col, _), v in zip(pairs, args):
                        r[col.strip()] = v
                    n += 1
            return n
        if "GH_TS.GH_READING" in U:
            return 1
        return 0

    @staticmethod
    def query(sql, args=(), one=False):
        U = sql.upper()
        if "COUNT(*)" in U:
            # 模拟 SQL 参数绑定：args 依次绑定 %s（park_code=/state= 谓词 + scope 片段）
            rows = _FakeDB.tables["alert"]
            # 粗模拟：对 '1=0' → 空集；park_code= → 等值过滤；其余（IN/LIKE）→ 全保留
            flat = []
            for a in args:
                if isinstance(a, (list, tuple)):
                    flat.extend(a)
                else:
                    flat.append(a)
            if "1=0" in flat or "AND (1=0)" in U:
                return {"c": 0}
            parks_in_args = [a for a in flat if isinstance(a, str) and a.startswith("P")]
            for pk in parks_in_args:                       # AND 语义：每个 park 谓词都要满足
                rows = [r for r in rows if r["park_code"] == pk]
            return {"c": len(rows)}
        if "WORKORDER" in U and "SELECT 1" in U:
            # scope 交集探测：args=[wo_code, *scope_args]；'1=0' → None；
            # park_code 等值参数若不匹配表内 wo.park_code → None（模拟谓词过滤）
            flat = []
            for a in args:
                if isinstance(a, (list, tuple)):
                    flat.extend(a)
                else:
                    flat.append(a)
            if "1=0" in flat or "AND (1=0)" in U:
                return None
            wo_parks = [r["park_code"] for r in _FakeDB.tables["wo"]]
            for a in flat:
                if isinstance(a, str) and a.startswith("P") and a not in wo_parks:
                    return None
            return {"1": 1}
        if "WORKORDER" in U and "STATE=" not in U.upper() and "SELECT WO_CODE" in U:
            for r in _FakeDB.tables["wo"]:
                if r["wo_code"] == args[0]:
                    return r
            return None
        if "GH_BIZ.ALERT_RECORD" in U and "SELECT *" in U:
            rows = _FakeDB.tables["alert"]
            flat = []
            for a in args:
                if isinstance(a, (list, tuple)):
                    flat.extend(a)
                else:
                    flat.append(a)
            if "1=0" in flat or "AND (1=0)" in U:
                return []
            parks_in_args = [a for a in flat if isinstance(a, str) and a.startswith("P")]
            for pk in parks_in_args:
                rows = [r for r in rows if r["park_code"] == pk]
            lim = 20
            if len(args) >= 2 and isinstance(args[-2], int):
                lim = args[-2]
            return rows[:lim]
        if "DEVICE" in U and "SELECT" in U:
            for r in _FakeDB.tables["device"]:
                if r["device_code"] == args[0]:
                    return r
            return None
        return []


@pytest.fixture
def fake_db(monkeypatch):
    _FakeDB.tables = {"alert": [], "device": [], "wo": []}
    _FakeDB.scope_park = None
    monkeypatch.setattr(repo, "db", _FakeDB, raising=False)
    return _FakeDB


PARK = "P530600101"
DENY = ("1=0", [])
ADMIN = ("", [])


# ── alerts_list：scope 必填（AB-35 判据）────────────────────────────────────────
def test_alerts_list_scope_is_required():
    with pytest.raises(TypeError):
        repo.alerts_list(None, None, 1, 20)          # 漏传 scope → TypeError，不静默查全县


def test_alerts_list_admin_sees_all(fake_db):
    repo.insert_alert("RULE_DROUGHT", "G53060000001", "soil_moisture", 5.0, PARK, "2026-12-13 08:00:00")
    out = repo.alerts_list(None, None, 1, 20, ADMIN)
    assert out["total"] == 1 and out["items"][0]["park_code"] == PARK


def test_alerts_list_deny_scope_returns_empty(fake_db):
    repo.insert_alert("RULE_DROUGHT", "G53060000001", "soil_moisture", 5.0, PARK, "2026-12-13 08:00:00")
    out = repo.alerts_list(None, None, 1, 20, DENY)
    assert out["total"] == 0 and out["items"] == []


def test_alerts_list_park_code_intersects_scope(fake_db):
    """入参村码与范围取交集：admin 入参他园 → 仍可见（admin 不过滤）；operator 入参他园 → 空。"""
    repo.insert_alert("R", "G53060000001", "soil_moisture", 5.0, PARK, "2026-12-13 08:00:00")
    other_scope = ("park_code = %s", ["P999999999"])
    out = repo.alerts_list(PARK, None, 1, 20, other_scope)
    assert out["total"] == 0                          # 交集为空 → 空集而非放宽


# ── 工单流转：状态机 + 越权（F-22/AB-9 形态）────────────────────────────────────
def _seed_wo(fake_db, wo="WO20261213001", state="OPEN", park=PARK):
    _FakeDB.tables["wo"].append({"wo_code": wo, "park_code": park, "state": state,
                                 "assignee_id": None, "reporter_id": 9})


def test_workorder_happy_path_chain(fake_db):
    _seed_wo(fake_db)
    zl_scope = ("park_code IN (%s,%s)", [PARK, PARK])     # 演示：zone_lead 所辖即本园区
    r = repo.workorder_transition("WO20261213001", "accept", 5, "zone_lead", zl_scope)
    assert r["state"] == "ACCEPTED"
    r = repo.workorder_transition("WO20261213001", "dispatch", 1, "park_admin", ADMIN)
    assert r["state"] == "DISPATCHED"
    r = repo.workorder_transition("WO20261213001", "resolve", 5, "zone_lead", zl_scope)
    assert r["state"] == "RESOLVED"
    r = repo.workorder_transition("WO20261213001", "approve", 1, "park_admin", ADMIN)
    assert r["state"] == "APPROVED"


def test_workorder_invalid_transition(fake_db):
    _seed_wo(fake_db, state="OPEN")
    with pytest.raises(Exception429) as ei:
        repo.workorder_transition("WO20261213001", "approve", 1, "park_admin", ADMIN)
    assert ei.value.code == "VALIDATION"


def test_workorder_not_found(fake_db):
    with pytest.raises(Exception429) as ei:
        repo.workorder_transition("NOPE", "accept", 1, "park_admin", ADMIN)
    assert ei.value.code == "NOT_FOUND"


def test_workorder_out_of_scope_forbidden(fake_db):
    """zone_lead 范围谓词 1=0（无所辖园区）→ FORBIDDEN 而非静默改库。"""
    _seed_wo(fake_db)
    with pytest.raises(Exception429) as ei:
        repo.workorder_transition("WO20261213001", "accept", 5, "zone_lead", DENY)
    assert ei.value.code == "FORBIDDEN"


# ── 设备直报 REST（W1-6 前置：token 校验 + 指标白名单 + fail-closed）────────────
def _seed_device(fake_db, dev="G53060000001", metrics="soil_moisture,air_temp"):
    import hashlib
    pwd_salt = os.urandom(16).hex()                     # 随机盐：非凭据字面量（Mimosa 口径）
    dev_bearer = "devtoken-" + dev + "-" + pwd_salt[:8]   # 随盐变化的设备令牌（非固定凭据）
    pwd_hash = hashlib.sha256((dev_bearer + pwd_salt).encode()).hexdigest()
    _FakeDB.tables["device"].append({"device_code": dev, "park_code": PARK,
                                     "metric_set": metrics, "status": "ACTIVE",
                                     "pwd_salt": pwd_salt, "pwd_hash": pwd_hash})
    return dev_bearer


def test_telemetry_requires_device(fake_db):
    with pytest.raises(Exception) as ei:
        gh_main.telemetry(device="", authorization="", body=None)
    assert "UNAUTHENTICATED" in str(ei.value.detail.get("code", ""))


def test_telemetry_rejects_unregistered(fake_db):
    with pytest.raises(Exception) as ei:
        gh_main.telemetry(device="G99999999999", authorization="Bearer x",
                          body={"metric": "soil_moisture", "value": 1, "recordedAt": "t"})
    assert "NOT_FOUND" in str(ei.value.detail.get("code", ""))


def test_telemetry_rejects_bad_token(fake_db):
    tok = _seed_device(fake_db)
    with pytest.raises(Exception) as ei:
        gh_main.telemetry(device="G53060000001", authorization="Bearer wrong-token",
                          body={"metric": "soil_moisture", "value": 1, "recordedAt": "t"})
    assert "UNAUTHENTICATED" in str(ei.value.detail.get("code", ""))


def test_telemetry_rejects_metric_not_declared(fake_db):
    tok = _seed_device(fake_db, metrics="soil_moisture")
    with pytest.raises(Exception) as ei:
        gh_main.telemetry(device="G53060000001", authorization=f"Bearer {tok}",
                          body={"metric": "co2", "value": 1, "recordedAt": "t"})
    assert "VALIDATION" in str(ei.value.detail.get("code", ""))


def test_telemetry_accepts_declared_metric(fake_db):
    tok = _seed_device(fake_db)
    out = gh_main.telemetry(device="G53060000001", authorization=f"Bearer {tok}",
                            body={"metric": "soil_moisture", "value": 22.5,
                                  "recordedAt": "2026-12-13 09:00:00"})
    assert out["accepted"] >= 1
