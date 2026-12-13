"""gh_common.alert_consumer——HSF 告警事件订阅消费者（W1-7；幂等/死信/计数）。

消费侧契约：事件键=(source, eventId) 幂等；缺必需键进死信；不阻塞 HSF 发送方。
_persist / _dead_letter 由部署态注入（默认写本地日志文件，生产换 DB/队列）。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

_seen: set[str] = set()
_seen_lock = threading.Lock()
_stats = {"ok": 0, "dup": 0, "dead": 0}

_REQUIRED = ("eventId", "source", "type", "occurredAt")
_PAYLOAD_REQUIRED = ("ruleCode", "deviceCode", "metric", "trigValue", "parkCode")
_LOG_DIR = Path(os.environ.get("GH_CONSUMER_LOG_DIR", "logs/consumer"))


def _persist(event: dict) -> None:
    """持久化钩子（部署态注入；缺省追加本地 JSONL）。"""
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(_LOG_DIR / "alerts.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


def _dead_letter(event: dict, reason: str) -> None:
    """死信钩子：坏事件留痕（不重排主流程）。"""
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(_LOG_DIR / "dead.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"reason": reason, "event": event}, ensure_ascii=False,
                           default=str) + "\n")


def stats() -> dict:
    return dict(_stats)


def reset_stats() -> None:
    global _seen
    _seen = set()
    _stats.update({"ok": 0, "dup": 0, "dead": 0})


def consume_alert_event(event: dict, *, stats_counter: dict | None = None) -> str:
    """消费一条 HSF 告警事件：幂等 → 校验 → 持久化/死信。返回 'ok'|'dup'|'dead'。"""
    st = stats_counter if stats_counter is not None else _stats
    if not isinstance(event, dict):
        reason = "event-not-object"
        _dead_letter(event if isinstance(event, dict) else {"raw": str(event)[:500]}, reason)
        st["dead"] = st.get("dead", 0) + 1
        return "dead"
    missing = [k for k in _REQUIRED if not str(event.get(k) or "").strip()]
    payload = event.get("payload") or {}
    if isinstance(payload, dict):
        missing.extend("payload." + k for k in _PAYLOAD_REQUIRED
                       if payload.get(k) in (None, ""))
    if missing:
        _dead_letter(event, "missing:" + ",".join(missing))
        st["dead"] = st.get("dead", 0) + 1
        return "dead"
    key = f"{event['source']}:{event['eventId']}"
    with _seen_lock:
        if key in _seen:
            st["dup"] = st.get("dup", 0) + 1
            return "dup"
        _seen.add(key)
    try:
        _persist(event)
        st["ok"] = st.get("ok", 0) + 1
        return "ok"
    except Exception as e:
        _dead_letter(event, f"persist-failed:{type(e).__name__}")
        st["dead"] = st.get("dead", 0) + 1
        return "dead"
