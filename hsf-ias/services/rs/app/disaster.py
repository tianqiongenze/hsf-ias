"""遥感灾害扩展（HSF-a）：NDVI 时序旱涝/长势骤降复合规则。

设计口径（docs/35 裁定域 13 "hsf 增强"）：rs 服务与告警管道现成——本模块只补
**NDVI 时序维度**的灾害判定，不碰冻结的 iot 4 条规则（RULES 元组属冻结面）。

三条复合规则（全部纯函数，红→绿单测钉住）：
  1. RULE_NDVI_DROUGHT：NDVI 连续 N 景低于旱情基线（作物受旱的遥感表征；
     与 iot 的土壤墒情 RULE_DROUGHT 互补——一个点测一个面测）。
  2. RULE_NDVI_PLUMMET：单景降幅超过骤降阈值（比 fall_alerts 的"相邻景降幅"更严格
     的瞬时灾害口径——冰雹/霜冻/药害）。
  3. RULE_NDVI_RECOVER_REVERSAL：低 NDVI 景后单景回升超阈值（涝后恢复期误报抑制——
     正向信号，用于撤销/抑制已有旱涝告警的升级）。

时序输入=rs_vigor 的 ndvi_mean 序列（repo 按地块取历史景），无新表（D-08-1 存量零变更）。
"""
from __future__ import annotations

# 阈值（环境变量可覆盖；默认为调研口径初值，上线前由农艺样本复评——docs/08 §9.2 第 5 条）
import os

def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default

DROUGHT_BASELINE = _env_float("RS_NDVI_DROUGHT_BASELINE", 0.35)   # 旱情基线（生长季 NDVI 低于此=受旱）
DROUGHT_CONSECUTIVE = int(_env_float("RS_NDVI_DROUGHT_CONSECUTIVE", 2))  # 连续 N 景
PLUMMET_DROP = _env_float("RS_NDVI_PLUMMET_DROP", 0.25)           # 单景骤降幅度
RECOVER_JUMP = _env_float("RS_NDVI_RECOVER_JUMP", 0.20)           # 恢复回升幅度

RULE_NDVI_DROUGHT = "RULE_NDVI_DROUGHT"
RULE_NDVI_PLUMMET = "RULE_NDVI_PLUMMET"
RULE_NDVI_RECOVER_REVERSAL = "RULE_NDVI_RECOVER_REVERSAL"


def drought_triggers(ndvi_series: list[float]) -> bool:
    """连续 N 景（最新 N 个，按时间升序输入的尾部）NDVI < 旱情基线 → True。

    序列长度不足 N → False（时序不足不做判定，不臆报）。
    """
    n = DROUGHT_CONSECUTIVE
    if len(ndvi_series) < n:
        return False
    return all(v < DROUGHT_BASELINE for v in ndvi_series[-n:])


def plummet_triggers(prev_mean: float | None, curr_mean: float) -> bool:
    """单景骤降：相邻两景降幅 ≥ PLUMMET_DROP 且当前仍高于 0（全枯死是物候不是灾害）。"""
    if prev_mean is None:
        return False
    drop = prev_mean - curr_mean
    return drop >= PLUMMET_DROP and curr_mean > 0.0


def recover_reversal(prev_mean: float | None, curr_mean: float) -> bool:
    """恢复反转：低基线景后单景回升 ≥ RECOVER_JUMP（用于抑制旱涝告警升级，正向信号）。"""
    if prev_mean is None:
        return False
    jump = curr_mean - prev_mean
    return prev_mean < DROUGHT_BASELINE and jump >= RECOVER_JUMP


def disaster_events(ndvi_series: list[float]) -> list[dict]:
    """完整时序 → 灾害事件列表（按时间顺序扫描；返回 rule_code + 上下文）。

    输入约定：按采集时间升序的 ndvi_mean 序列（repo 从 rs_vigor 取）。返回形状
    [{"rule_code", "index", "ndvi_mean", "prev_mean"}]——repo 层负责落库形状转换。
    """
    events: list[dict] = []
    for i in range(1, len(ndvi_series)):
        prev, curr = ndvi_series[i - 1], ndvi_series[i]
        if plummet_triggers(prev, curr):
            events.append({"rule_code": RULE_NDVI_PLUMMET, "index": i,
                           "ndvi_mean": curr, "prev_mean": prev})
    if drought_triggers(ndvi_series):
        events.append({"rule_code": RULE_NDVI_DROUGHT, "index": len(ndvi_series) - 1,
                       "ndvi_mean": ndvi_series[-1],
                       "prev_mean": ndvi_series[-DROUGHT_CONSECUTIVE]})
    # 恢复反转扫描：抑制面——事件列表包含它，repo 决定是否抑制既有告警升级
    for i in range(1, len(ndvi_series)):
        prev, curr = ndvi_series[i - 1], ndvi_series[i]
        if recover_reversal(prev, curr):
            events.append({"rule_code": RULE_NDVI_RECOVER_REVERSAL, "index": i,
                           "ndvi_mean": curr, "prev_mean": prev})
    return events
