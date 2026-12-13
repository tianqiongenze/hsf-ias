"""gh_common.partner_event——平台 → HSF 伙伴事件契约适配器（W1-7；TB-1 断言子集平台侧实现）。

形态对齐 HSF `partner_event.py`：身份只取自已认证主体（scope）而非 body；控制意图键递归拒收；
体积上限。**这是平台侧"发送"适配器**——事件先过本模块校验再交给传输层（transport 由部署态注入）。
"""
from __future__ import annotations

import json

MAX_BODY_BYTES = 32768                       # 对齐 HSF partner_event v1.0
MAX_DEPTH = 4
CONTROL_INTENT_KEYS = ("actuate", "irrigat", "fertiliz", "valve", "pump", "cmd", "command",
                       "open", "close", "switch", "dispatch_cmd")
CONTROL_FORBIDDEN_WORDS = ("actuate", "irrigat", "fertiliz", "valve", "pump")


def build_event(source_system: str, event_type: str, event_id: str,
                occurred_at: str, payload: dict) -> dict:
    """构造 partner_event 形态事件（opaque ref 原则：payload 只放摘要，不放可外联 URL）。"""
    return {"source": source_system, "type": event_type, "eventId": event_id,
            "occurredAt": occurred_at, "payload": payload}


def _walk_keys(obj, depth=0) -> list:
    keys = []
    if depth > MAX_DEPTH:
        return keys + ["__depth__"]
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.append(str(k))
            keys.extend(_walk_keys(v, depth + 1))
    elif isinstance(obj, list):
        for item in obj:
            keys.extend(_walk_keys(item, depth + 1))
    return keys


def validate_event(event: dict, scope: str) -> list:
    """返回问题列表（空=通过）。断言子集：身份/体积/深度/控制意图/必需键。"""
    problems = []
    if not isinstance(event, dict):
        return ["body must be a JSON object"]
    if event.get("source") != scope:
        problems.append("E_SOURCE_MISMATCH: body source 不作为身份来源（identity from principal）")
    blob = json.dumps(event, ensure_ascii=False)
    if len(blob.encode()) > MAX_BODY_BYTES:
        problems.append("E_BODY_SHAPE: body 超过 %d 字节上限" % MAX_BODY_BYTES)
    keys = _walk_keys(event)
    if "__depth__" in keys:
        problems.append("E_BODY_SHAPE: 嵌套深度超过 %d" % MAX_DEPTH)
    lowered = [k.lower() for k in keys]
    for bad in CONTROL_INTENT_KEYS:
        if any(bad in k for k in lowered):
            problems.append(f"E_CONTROL_INTENT: 控制意图键 `{bad}` 必须经被审接口（hsf/cmd 恒关）")
    blob_lower = blob.lower()
    for w in CONTROL_FORBIDDEN_WORDS:
        if w in blob_lower:
            problems.append(f"E_CONTROL_INTENT: 控制意图词 `{w}` 出现在内容中")
    for required in ("eventId", "type", "occurredAt"):
        if required not in event:
            problems.append(f"E_BODY_SHAPE: 缺必需键 {required}")
    if event.get("source") == scope and not str(event.get("eventId") or "").strip():
        problems.append("E_BODY_SHAPE: eventId 不得为空")
    return problems
