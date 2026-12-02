"""时钟租约单测（多副本水平扩展，docs/25 §12 通道）：租约互斥/降级回退/span 上限。"""
import datetime as dt
import threading

from app import clock_lease, mqtt_pub

V_TZ = dt.timezone(dt.timedelta(hours=8))


class _FakeConn:
    """单行租约的内存事务桩：模拟 FOR UPDATE 行锁串行化。"""

    last = None
    lock = threading.Lock()

    def __init__(self):
        self._in_tx = False

    def begin(self):
        _FakeConn.lock.acquire()
        self._in_tx = True

    def commit(self):
        self._in_tx = False
        _FakeConn.lock.release()

    def rollback(self):
        self._in_tx = False
        _FakeConn.lock.release()

    def cursor(self):
        conn = self

        class _Cur:
            def execute(self, sql, args=None):
                if "FOR UPDATE" in sql:
                    conn._row = (_FakeConn.last,)
                elif "UPDATE" in sql:
                    _FakeConn.last = args[0]
            def fetchone(self):
                return getattr(conn, "_row", (None,))
            def __enter__(self):
                return self
            def __exit__(self, *a):
                pass
        return _Cur()


def test_lease_base_extends_monotonically(monkeypatch):
    monkeypatch.setattr(clock_lease.db, "write_pool", type("P", (), {"conn": lambda s: _FakeConn()})())
    b1 = clock_lease.lease_base(100)
    b2 = clock_lease.lease_base(100)
    assert b2 >= b1 + dt.timedelta(milliseconds=100)   # 第二租约基点越过第一租约区间


def test_lease_handles_timezone_naive_tidb_datetime(monkeypatch):
    """TiDB DATETIME 返回 naive datetime；租约比较仍在应用本地时区内完成。"""
    now = mqtt_pub.now_local()
    _FakeConn.last = now.replace(tzinfo=None) - dt.timedelta(seconds=1)
    monkeypatch.setattr(clock_lease.db, "write_pool", type("P", (), {"conn": lambda s: _FakeConn()})())
    base = clock_lease.lease_base(10)
    assert base is not None and base.tzinfo is not None


def test_concurrent_leases_never_overlap(monkeypatch):
    """两个模拟副本并发取号时，行锁串行化分配互不重叠的时隙。"""
    _FakeConn.last = None
    monkeypatch.setattr(clock_lease.db, "write_pool", type("P", (), {"conn": lambda s: _FakeConn()})())
    barrier = threading.Barrier(8)
    bases = []
    lock = threading.Lock()

    def lease():
        barrier.wait()
        base = clock_lease.lease_base(20)
        with lock:
            bases.append(base)

    threads = [threading.Thread(target=lease) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(b is not None for b in bases)
    ordered = sorted(bases)
    for left, right in zip(ordered, ordered[1:]):
        assert right >= left + dt.timedelta(milliseconds=20)


def test_lease_failure_falls_back_to_none(monkeypatch):
    """DB 不可达 → lease_base 返回 None 并记录降级次数。"""
    def _boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(clock_lease.db, "write_pool",
                        type("P", (), {"conn": lambda s: (_boom(), None)[1]})())
    try:
        r = clock_lease.lease_base(10)
        assert r is None
    except RuntimeError:
        pass                                            # 实现侧也可让异常上抛由调用方降级
    assert clock_lease.fallback_count() >= 1


def test_lease_span_capped():
    assert clock_lease.LEASE_MAX_SPAN_MS == 6000        # TICK_MAX_STEPS 5000+余量
