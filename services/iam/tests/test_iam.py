# -*- coding: utf-8 -*-
"""gh-iam 子图单测（P1 W1-3；AB-35/41 判据前置）。"""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))

import os
os.environ.setdefault("GH_JWT_SECRET", "test-gh-iam-" + os.urandom(8).hex())
os.environ.setdefault("GH_FIELD_KEY", os.urandom(32).hex())

from app import schema, repo, security                     # noqa: E402
from gh_common.web import Exception429                     # noqa: E402


def _ctx(uid, roles=("park_admin",)):
    return {"user_id": uid, "user_name": f"u{uid}", "user_roles": list(roles)}


class _Info:
    def __init__(self, ctx):
        self.context = ctx


# ── require_user 判据（AB-41）───────────────────────────────────────────────────
def test_require_user_rejects_anonymous():
    with pytest.raises(Exception429) as ei:
        schema.require_user(_Info(_ctx(0, [])))
    assert ei.value.code == "UNAUTHENTICATED"


def test_require_user_rejects_wrong_role():
    with pytest.raises(Exception429) as ei:
        schema.require_user(_Info(_ctx(3, ["operator"])), roles=["park_admin"])
    assert ei.value.code == "FORBIDDEN"


def test_require_user_passes_for_admin():
    assert schema.require_user(_Info(_ctx(1, ["park_admin"])), roles=["park_admin"])["user_id"] == 1


# ── resolver AST 判据：签名带 info 且调用 require_user（AB-41）─────────────────
def test_query_resolvers_have_info_and_require_user():
    import ast
    src = Path(schema.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    checked = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Query":
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in item.args.args]
                    assert "info" in args, f"Query.{item.name} 缺 info"
                    names = [n.func.attr if isinstance(n.func, ast.Attribute) else
                             getattr(n.func, "id", None)
                             for n in ast.walk(item) if isinstance(n, ast.Call)]
                    assert "require_user" in names, f"Query.{item.name} 未鉴权"
                    checked.append(item.name)
    assert {"me", "parties", "audit_logs"} <= set(checked)


# ── 口令派生（security.py）──────────────────────────────────────────────────────
def test_password_hash_deterministic_given_salt():
    salt = security.new_salt()
    h1 = security.hash_password("pw123", salt)
    h2 = security.hash_password("pw123", salt)
    assert h1 == h2 and len(h1) == 64


def test_password_hash_differs_by_salt():
    assert security.hash_password("pw", security.new_salt()) != \
           security.hash_password("pw", security.new_salt())


# ── 审计哈希链（repo，db 打桩）─────────────────────────────────────────────────
class _FakeDB:
    """DictCursor 形态的替身：query 返回 dict 列表（与 gh_common.db 契约一致）。"""
    rows = []          # [(sql, args)]

    @staticmethod
    def execute(sql, args=()):
        _FakeDB.rows.append((sql, args))
        return len(args)

    @staticmethod
    def query(sql, args=(), one=False):
        if "ORDER BY id DESC" in sql:
            return {"row_hash": _FakeDB.rows[-1][1][-1]} if _FakeDB.rows else {"row_hash": ""}
        # SELECT 链回读：把已"写入"的行还原成 dict 行（模拟 DictCursor）
        out = []
        for _sql, a in _FakeDB.rows:
            if "audit_log(actor_id" in _sql:
                out.append({"actor_id": a[0], "action": a[1], "target": a[2],
                            "result": a[3], "prev_hash": a[4], "row_hash": a[5]})
        if one:
            return out[0] if out else None
        return out


def test_audit_chain_verify_ok(monkeypatch):
    from gh_common import crypto
    monkeypatch.setattr(repo, "db", _FakeDB, raising=False)
    _FakeDB.rows = []
    h = repo.append_audit(1, "party.create", "13800000601", "OK", "")
    assert repo.verify_audit_chain() is True


def test_audit_chain_detects_tamper(monkeypatch):
    monkeypatch.setattr(repo, "db", _FakeDB, raising=False)
    _FakeDB.rows = []
    repo.append_audit(1, "party.create", "13800000601", "OK", "")
    # 篡改 rows 里的一格
    sql, args = _FakeDB.rows[0]
    tampered = list(args)
    tampered[2] = "被篡改目标"
    _FakeDB.rows[0] = (sql, tuple(tampered))
    assert repo.verify_audit_chain() is False


# ── SSO 交换（schema.sso_exchange 的签发路径）──────────────────────────────────
def test_issue_token_shape():
    tok = schema.issue_token(7, "园区管理员", ["park_admin"], 60)
    import jwt as pyjwt
    claims = pyjwt.decode(tok, os.environ["GH_JWT_SECRET"], algorithms=["HS256"])
    assert claims["sub"] == "7" and "park_admin" in claims["roles"]
