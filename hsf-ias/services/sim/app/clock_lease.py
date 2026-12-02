"""sim 跨副本时钟租约（多副本水平扩展，docs/25 §12 资源扩容通道的收口实现）。

v1.1 单副本时 MONO（进程内单调取号）即全局有序；replicas≥2 后两个进程各自 MONO 会对
同设备生成相同毫秒 recorded_at（幂等键冲突，onconflict 回归）。本模块以 TiDB 单行
状态行做**全局时钟租约**：每次批量取号在一个写连接事务内 SELECT ... FOR UPDATE 读
last_ts → base=max(now, last+1ms) → 回写 last=base+span → 提交——跨副本互斥、
recorded_at 全局唯一且始终≈now（A-04-3"生成时刻"口径保持）。

降级链：租约失败（DB 不可达/表缺失）→ 回退进程内 MONO 并计数告警（单副本场景行为
不变；多副本场景退化为可能碰撞，如实暴露而非静默）。
"""
import datetime as dt
import threading

from hsf_common import db

from . import mqtt_pub

_TABLE = """
CREATE TABLE IF NOT EXISTS hsf_biz.sim_clock_state(
  id      TINYINT      NOT NULL,
  last_ts DATETIME(3)  NOT NULL COMMENT '全局已租出时隙末端（毫秒精度）',
  PRIMARY KEY (id)
) COMMENT='sim 跨副本时钟租约（docs/25 §12 资源扩容通道；D-09 新增，存量零变更）'
"""

LEASE_ID = 1            # 单行租约（时钟是全序资源，一行即全部状态）
LEASE_MAX_SPAN_MS = 6000   # 单次租约上限（TICK_MAX_STEPS=5000 步 ×1ms + 心跳余量）
_FALLBACK_LOCK = threading.Lock()
_FALLBACK_MONO = mqtt_pub._MonoClock()
_fallback_count = 0


def init_db() -> None:
    """租约表初始化（幂等；行不存在则播 now 种子）。"""
    db.execute(_TABLE)
    db.execute("INSERT IGNORE INTO hsf_biz.sim_clock_state(id,last_ts) VALUES(%s,%s)",
               (LEASE_ID, mqtt_pub.now_local()))


def lease_base(span_steps: int) -> dt.datetime | None:
    """租出 [base, base+span) 毫秒区间，返回 base；失败返回 None（调用方降级 MONO）。

    事务：SELECT last_ts FOR UPDATE（互斥）→ base=max(now,last+1ms) → UPDATE 回写
    last=base+span-1ms → COMMIT（写池 autocommit=True，显式关闭以包事务）。"""
    span_ms = max(1, min(int(span_steps), LEASE_MAX_SPAN_MS))
    conn = None
    try:
        conn = db.write_pool.conn()
        conn.begin()
        with conn.cursor() as cur:
            cur.execute("SELECT last_ts FROM hsf_biz.sim_clock_state WHERE id=%s FOR UPDATE",
                        (LEASE_ID,))
            row = cur.fetchone()
            now = mqtt_pub.now_local()
            base = now
            if row is not None and row[0] is not None:
                # MySQL/TiDB DATETIME is timezone-naive. Interpret it in the simulator's
                # configured local timezone before comparing with the aware wall clock.
                last_ts = row[0]
                if last_ts.tzinfo is None:
                    last_ts = last_ts.replace(tzinfo=now.tzinfo)
                floor = last_ts + dt.timedelta(milliseconds=1)
                if base < floor:
                    base = floor
            last_ts_db = (base + dt.timedelta(milliseconds=span_ms - 1)).replace(tzinfo=None)
            cur.execute("UPDATE hsf_biz.sim_clock_state SET last_ts=%s WHERE id=%s",
                        (last_ts_db, LEASE_ID))
        conn.commit()
        return base
    except Exception:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        _note_fallback()
        return None


def fallback_count() -> int:
    with _FALLBACK_LOCK:
        return _fallback_count


def _note_fallback() -> None:
    global _fallback_count
    with _FALLBACK_LOCK:
        _fallback_count += 1
        print(f"[sim] 时钟租约失败 → 进程内 MONO 降级（累计 {_fallback_count} 次，"
              f"多副本场景可能 recorded_at 碰撞）", flush=True)
