"""gh_common.cache——Redis cache-aside（L1 进程内 + L2 Redis；单飞锁；TTL 抖动）。

Redis 故障降级为穿透（缓存不可用不阻塞业务）。键规约见 CONVENTIONS §5。
"""
from __future__ import annotations

import json
import random
import threading

import redis as redis_lib

_L1: dict[str, tuple[float, object]] = {}
_L1_TTL_DEFAULT = 60
_flight_locks: dict[str, threading.Lock] = {}
_flight_map_lock = threading.Lock()

_R = None
_R_ERR = False


def _redis():
    global _R, _R_ERR
    if _R is None and not _R_ERR:
        import os
        url = os.environ.get("GH_REDIS_URL", "")
        if not url:
            _R_ERR = True            # fail-closed 标记：未配置则整个会话不再尝试连接
            return None
        try:
            _R = redis_lib.Redis.from_url(url, decode_responses=True, socket_timeout=2)
            _R.ping()
        except Exception:
            _R = None
            _R_ERR = True
    return _R


def _is_empty(val) -> bool:
    return val is None or val == {} or val == []


def cached(key: str, ttl: float, loader, l1_ttl: float | None = None,
           allow_empty: bool = True):
    """cache-aside：L1 → L2 → loader（singleflight）→ 回填。TTL 自动 ±20% 抖动。"""
    import time as _t
    now = _t.monotonic()
    hit = _L1.get(key)
    if hit and hit[0] > now:
        return hit[1]
    r = _redis()
    if r is not None:
        try:
            raw = r.get(key)
            if raw is not None:
                val = json.loads(raw)
                if _is_empty(val) and allow_empty:
                    return val
                _L1[key] = (now + (l1_ttl or ttl / 3), val)
                return val
        except Exception:
            pass                   # Redis 故障降级为穿透
    with _flight_map_lock:
        fl = _flight_locks.setdefault(key, threading.Lock())
    with fl:
        hit = _L1.get(key)
        if hit and hit[0] > _t.monotonic():
            return hit[1]
        val = loader()
        if _is_empty(val) and not allow_empty:
            return val
        try:
            if r is not None:
                jitter = ttl * (0.8 + random.random() * 0.4)
                r.setex(key, int(jitter), json.dumps(val, ensure_ascii=False, default=str))
        except Exception:
            pass
        _L1[key] = (_t.monotonic() + (l1_ttl or ttl / 3), val)
        return val


def invalidate_prefix(prefix: str) -> None:
    """按前缀失效（L1 全清 + L2 SCAN 删除）——键 7/8 失效同 HSF 口径。"""
    import time as _t
    now = _t.monotonic()
    for k in [k for k in _L1 if k.startswith(prefix)]:
        _L1.pop(k, None)
    r = _redis()
    if r is not None:
        try:
            for k in r.scan_iter(match=prefix + "*", count=200):
                r.delete(k)
        except Exception:
            pass
