"""gh_common.db——TiDB 连接池（PyMySQL，线程级连接复用；对齐 HSF db.py 形态）。

无缺省 DSN（AB-42：fail-closed，env 缺失即抛错）；参数化查询一律 execute 二参绑定。
"""
from __future__ import annotations

import os
import threading

import pymysql

DSN_HOST = os.environ.get("GH_TIDB_HOST", "")
DSN_PORT = int(os.environ.get("GH_TIDB_PORT", "4000"))
DSN_USER = os.environ.get("GH_TIDB_USER", "")
DSN_PASS = os.environ.get("GH_TIDB_PASS", "")
DSN_DB = os.environ.get("GH_TIDB_DB", "gh_biz")

_local = threading.local()


def _connect():
    if not (DSN_HOST and DSN_USER and DSN_PASS):
        raise RuntimeError("env GH_TIDB_HOST/USER/PASS 未设置（fail-closed：值由 gh-secrets 注入，"
                           "禁止源码内置回退连接参数）")
    return pymysql.connect(host=DSN_HOST, port=DSN_PORT, user=DSN_USER, password=DSN_PASS,
                           database=DSN_DB, charset="utf8mb4", autocommit=False,
                           cursorclass=pymysql.cursors.DictCursor, connect_timeout=3)


def conn():
    c = getattr(_local, "conn", None)
    if c is not None:
        try:
            with c.cursor() as cur:
                cur.execute("SELECT 1")
            if c.open:
                c.rollback()          # 仅清理探测自身事务；业务事务由调用方统一 commit
            return c
        except Exception:
            try:
                c.close()
            except Exception:
                pass
    c = _connect()
    _local.conn = c
    return c


def query(sql: str, args: tuple = (), one: bool = False):
    c = conn()
    with c.cursor() as cur:
        cur.execute(sql, args)
        rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql: str, args=()) -> int:
    """写操作：执行+commit，返回受影响行数。"""
    c = conn()
    with c.cursor() as cur:
        n = cur.execute(sql, args)
    c.commit()
    return n
