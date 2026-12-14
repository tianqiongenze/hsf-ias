# -*- coding: utf-8 -*-
"""遥感灾害规则单测（HSF-a）：三条复合规则的红→绿与边界（纯函数，不碰真库）。"""
import os
import sys
from pathlib import Path

import pytest

_SVC = Path(__file__).resolve().parents[1]
for _p in (str(_SVC), str(_SVC.parent / "common")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app import disaster as D  # noqa: E402


@pytest.fixture(autouse=True)
def _default_thresholds(monkeypatch):
    """固定默认阈值（防环境变量污染判定）。reload 用 spec 方式——conftest 的
    pytest_collectstart 会在收集时清 sys.modules 的 app.*，importlib.reload 要求模块
    仍在 sys.modules，改用直接重读源码加载替身。"""
    monkeypatch.setenv("RS_NDVI_DROUGHT_BASELINE", "0.35")
    monkeypatch.setenv("RS_NDVI_DROUGHT_CONSECUTIVE", "2")
    monkeypatch.setenv("RS_NDVI_PLUMMET_DROP", "0.25")
    monkeypatch.setenv("RS_NDVI_RECOVER_JUMP", "0.20")
    for attr, env, cast in (("DROUGHT_BASELINE", "RS_NDVI_DROUGHT_BASELINE", float),
                            ("DROUGHT_CONSECUTIVE", "RS_NDVI_DROUGHT_CONSECUTIVE", int),
                            ("PLUMMET_DROP", "RS_NDVI_PLUMMET_DROP", float),
                            ("RECOVER_JUMP", "RS_NDVI_RECOVER_JUMP", float)):
        setattr(D, attr, cast(os.environ[env]))
    yield
    for attr, default in (("DROUGHT_BASELINE", 0.35), ("DROUGHT_CONSECUTIVE", 2),
                          ("PLUMMET_DROP", 0.25), ("RECOVER_JUMP", 0.20)):
        setattr(D, attr, default)


def test_drought_triggers_consecutive_below_baseline():
    assert D.drought_triggers([0.5, 0.34, 0.30]) is True       # 尾部连续 2 景 < 0.35
    assert D.drought_triggers([0.30, 0.5, 0.34]) is False      # 最新 2 景只有 1 景低于
    assert D.drought_triggers([0.35, 0.35]) is False           # 等于基线不算低于


def test_drought_insufficient_series_is_false():
    """时序不足 N 景 → 不判定（不臆报）。"""
    assert D.drought_triggers([0.30]) is False
    assert D.drought_triggers([]) is False


def test_plummet_triggers_single_scene_drop():
    assert D.plummet_triggers(0.70, 0.40) is True              # 降 0.30 ≥ 0.25
    assert D.plummet_triggers(0.70, 0.50) is False             # 降 0.20 < 0.25
    assert D.plummet_triggers(None, 0.10) is False             # 无前景不判定


def test_plummet_full_withering_not_disaster():
    """当前值 0（全枯死）是物候不是灾害——不触发骤降。"""
    assert D.plummet_triggers(0.60, 0.0) is False


def test_recover_reversal_suppression_signal():
    """低基线景后回升 ≥0.20 → 正向反转（抑制升级）。"""
    assert D.recover_reversal(0.30, 0.52) is True
    assert D.recover_reversal(0.30, 0.45) is False             # 回升不足
    assert D.recover_reversal(0.50, 0.70) is False             # 前景不低基线


def test_disaster_events_scan_order_and_shapes():
    """完整时序扫描：骤降事件按序、旱情收尾判定、事件形状钉住。"""
    series = [0.60, 0.30, 0.32, 0.31]                          # 骤降（0.60→0.30）+ 连续 3 景低于
    events = D.disaster_events(series)
    codes = [e["rule_code"] for e in events]
    assert codes == [D.RULE_NDVI_PLUMMET, D.RULE_NDVI_DROUGHT]
    assert events[0]["index"] == 1 and events[0]["prev_mean"] == 0.60
    assert all("ndvi_mean" in e for e in events)


def test_disaster_events_recovery_included():
    series = [0.30, 0.55]                                      # 低基线后回升 0.25
    codes = [e["rule_code"] for e in D.disaster_events(series)]
    assert D.RULE_NDVI_RECOVER_REVERSAL in codes
    assert D.RULE_NDVI_PLUMMET not in codes                    # 回升不是骤降


def test_env_threshold_override(monkeypatch):
    """阈值经环境变量覆盖（农艺复评口径切换不换代码）——setattr 直改模块属性
    （conftest 清 sys.modules['app.*']，importlib.reload 不可用）。"""
    monkeypatch.setenv("RS_NDVI_PLUMMET_DROP", "0.10")
    setattr(D, "PLUMMET_DROP", 0.10)
    assert D.plummet_triggers(0.70, 0.55) is True              # 0.15 降幅在覆盖阈值下触发
