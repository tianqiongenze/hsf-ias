# -*- coding: utf-8 -*-
"""iam 审计/账号列表读面矩阵（docs/03 §5.7 审计域 / FR-704 / docs/28 G-10 剩余格）。

走真实 schema 执行路径（`schema.execute_sync`）而非直调 resolver——鉴权断言、变量名映射、
分页钳制与错误码 extensions 都落在被验证的链路里。`db.query` 打桩为记录器，既证
"越权→FORBIDDEN 且不落库"，也证"用户输入只进 args、永不进 SQL 文本、负数 size 永不到 LIMIT"。
"""
import os
import sys

sys.path.insert(0, "/srv")  # 容器内 /srv 平铺；本地由 conftest.py 挂路径
_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_here))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(_here)), "common"))

# R-07 同源 fail-closed：hsf_common.web 导入期校验 JWT_SECRET 非空，测试专用值不入生产面
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-prod-8a4c")
os.environ.setdefault("SM4_FIELD_KEY", "0f" * 32)

import pytest  # noqa: E402

from app import repo  # noqa: E402
from app.schema import schema  # noqa: E402

AUDIT_Q = ("query($userId: ID, $action: String, $timeFrom: String, $timeTo: String, $page: Int, $size: Int) {"
           " auditLogs(userId: $userId, action: $action, timeFrom: $timeFrom, timeTo: $timeTo,"
           " page: $page, size: $size) { total page size items { id action result } } }")
PARTIES_Q = "query($page: Int, $size: Int) { parties(page: $page, size: $size) { total page size } }"
ROW = {"id": 1, "user_id": 7, "user_name": "张三", "action": "login", "object_type": "party",
       "object_id": "7", "ip": "10.0.0.1", "result": "OK", "created_at": None}


@pytest.fixture
def sqls(monkeypatch):
    """记录 (sql, args, one)；COUNT 走 one=True 返回 {"c":7}，行查询返回两行完整投影。"""
    log = []

    def _query(sql, args=(), one=False):
        log.append((sql, tuple(args), bool(one)))
        return {"c": 7} if one else [dict(ROW), dict(ROW, id=2)]

    monkeypatch.setattr(repo.db, "query", _query)
    return log


@pytest.fixture
def party_calls(monkeypatch):
    """捕获 parties 的分页入参（钳制结果最终体现在这里）。"""
    seen = {}

    def _page(prefix, page, size):
        seen.update(prefix=prefix, page=page, size=size)
        return 0, []

    monkeypatch.setattr(repo, "parties_page", _page)
    monkeypatch.setattr(repo, "party", lambda i: {"id": 1, "name": "n", "role": "admin",
                                                  "phone": "13800000000", "org_code": "410100"})
    return seen


def audit(variables=None, **ctx):
    """`variable_values` 是本钉版（strawberry-graphql 0.254.1）的形参名。"""
    return schema.execute_sync(AUDIT_Q, variable_values=variables or {}, context_value=ctx)


def code_of(res):
    assert res.errors, "预期被拒绝但执行成功"
    return getattr(res.errors[0].original_error, "code", None)


# ── 鉴权（03 号 §5.7：越权读→403；未登录→UNAUTHENTICATED）────────────────────
def test_admin_can_read(sqls):
    res = audit({"page": 1, "size": 20}, user_id=1, user_roles=["admin"])
    assert res.errors is None
    assert res.data["auditLogs"]["total"] == 7
    assert [i["action"] for i in res.data["auditLogs"]["items"]] == ["login", "login"]


@pytest.mark.parametrize("role", ("town", "village", "keeper", "coop"))
def test_non_admin_roles_forbidden(sqls, role):
    assert code_of(audit({"page": 1, "size": 20}, user_id=2, user_roles=[role])) == "FORBIDDEN"


@pytest.mark.parametrize("ctx,expected", [
    ({}, "UNAUTHENTICATED"),                                       # 匿名
    ({"user_id": 0, "user_roles": ["admin"]}, "UNAUTHENTICATED"),   # user_id falsy 视为未登录
    ({"user_roles": ["admin"]}, "UNAUTHENTICATED"),                 # 缺 user_id
    ({"user_id": 3}, "FORBIDDEN"),                                  # 有身份无角色
    ({"user_id": 3, "user_roles": []}, "FORBIDDEN"),
    ({"user_id": 3, "user_roles": None}, "FORBIDDEN"),
    ({"user_id": 3, "user_roles": ["ADMIN"]}, "FORBIDDEN"),         # 大小写不豁免
    ({"user_id": 3, "user_roles": ["auditor"]}, "FORBIDDEN"),       # 未定义角色名不授审计权
])
def test_unauthenticated_and_forbidden_split(ctx, expected):
    assert code_of(audit({"page": 1, "size": 20}, **ctx)) == expected


@pytest.mark.parametrize("extra", ("town", "village", "keeper", "coop"))
def test_multi_role_holder_with_admin_is_allowed(sqls, extra):
    """门禁是"角色集合相交"判定（web.py:157），与数据范围解析的"取最宽"是两件事（ADR-HSF-035）。"""
    assert audit({"page": 1, "size": 20}, user_id=1, user_roles=[extra, "admin"]).errors is None


def test_denied_query_touches_no_database(sqls):
    audit({"page": 1, "size": 20}, user_id=2, user_roles=["village"])
    assert sqls == [], "越权请求不得先查库再拒"


# ── 分页钳制（05 号 §2.2）────────────────────────────────────────────────────
@pytest.mark.parametrize("size,expected", [(5, 5), (100, 100), (5000, 100), (1, 1),
                                           (0, 1), (-3, 1), (-100000, 1)])
def test_size_clamped_both_bounds(sqls, size, expected):
    res = audit({"page": 1, "size": size}, user_id=1, user_roles=["admin"])
    assert res.errors is None
    assert res.data["auditLogs"]["size"] == expected


def test_negative_size_never_reaches_limit_clause(sqls):
    """回归钉：`min(size, MAX)` 只钳上界，负值会以 `LIMIT -3` 进 SQL 变成数据库语法错误。"""
    audit({"page": 2, "size": -3}, user_id=1, user_roles=["admin"])
    row_sql = [(s, a) for s, a, _ in sqls if "LIMIT %s" in s]
    assert row_sql, "行查询未发出"
    for sql, args in row_sql:
        limit, offset = args[-2], args[-1]
        assert limit >= 1, f"负数/零 size 直达 LIMIT：{sql} {args}"
        assert offset >= 0, f"offset 为负：{args}"


def test_parties_size_clamped(party_calls):
    res = schema.execute_sync(PARTIES_Q, variable_values={"page": 1, "size": -7},
                              context_value={"user_id": 1, "user_roles": ["admin"]})
    assert res.errors is None
    assert party_calls["size"] >= 1


def test_deep_page_returns_empty_without_row_query(sqls):
    """offset 越过 DEEP_PAGE_LIMIT：只出 COUNT，不再取行（05 号 §2.2 软约束）。"""
    size = repo.MAX_PAGE_SIZE
    page = (repo.DEEP_PAGE_LIMIT // size) + 1
    res = audit({"page": page, "size": size}, user_id=1, user_roles=["admin"])
    assert res.data["auditLogs"]["items"] == []
    assert [one for _, _, one in sqls] == [True], "深页不应再发行查询"


def test_page_below_one_is_reported_as_one(sqls):
    res = audit({"page": 0, "size": 10}, user_id=1, user_roles=["admin"])
    assert res.data["auditLogs"]["page"] == 1
    assert sqls[-1][1][-1] == 0, "page=0 的 offset 必须按 page=1 计算，不得为负"


# ── 过滤条件与注入面 ────────────────────────────────────────────────────────
def test_filters_are_bound_parameters_not_sql_text(sqls):
    res = audit({"userId": "42", "action": "login", "timeFrom": "2026-11-07T15:04:05+08:00",
                 "timeTo": "2026-11-08T15:04:05+08:00", "page": 1, "size": 20},
                user_id=1, user_roles=["admin"])
    assert res.errors is None
    assert len(sqls) == 2
    for sql, args, _ in sqls:
        assert "user_id=%s" in sql and "action=%s" in sql and "created_at>=%s" in sql
        assert 42 in args and "login" in args
        assert "2026-11-07 15:04:05" in args and "2026-11-08 15:04:05" in args


@pytest.mark.parametrize("uid", ["42", 42])
def test_user_id_accepts_string_and_int_literals(sqls, uid):
    """契约回归钉：`userId` 从 String 改判为 ID（第七轮 SDL 一致性检查）后，ID 标量同时接受
    `\"42\"` 与 `42` 两种写法，且都归一到 repo 的整型绑定值——改类型只放宽入参，不破坏既有客户端。"""
    res = audit({"userId": uid, "page": 1, "size": 20}, user_id=1, user_roles=["admin"])
    assert res.errors is None, res.errors
    assert 42 in sqls[0][1], f"userId={uid!r} 未按整型绑定：{sqls[0]}"


@pytest.mark.parametrize("payload", ["' OR 1=1 --", "1;DROP TABLE hsf_biz.audit_log",
                                     "%', (SELECT 1)", "admin'--"])
def test_injection_payloads_never_reach_sql_text(sqls, payload):
    res = audit({"action": payload, "page": 1, "size": 20}, user_id=1, user_roles=["admin"])
    assert res.errors is None
    for sql, args, _ in sqls:
        assert payload not in sql, f"拼接泄漏：{sql}"
        assert payload in args
    assert "DROP" not in " ".join(s for s, _, _ in sqls).upper()


def test_placeholder_count_matches_args(sqls):
    audit({"userId": "42", "action": "login", "page": 3, "size": 20},
          user_id=1, user_roles=["admin"])
    for sql, args, _ in sqls:
        assert sql.count("%s") == len(args), f"占位符与参数不齐：{sql} {args}"


def test_empty_filters_produce_no_where_clause(sqls):
    audit({"page": 1, "size": 20}, user_id=1, user_roles=["admin"])
    assert sqls and all("WHERE" not in sql for sql, _, _ in sqls)


@pytest.mark.parametrize("bad", ["2026-11-07", "昨天", "2026-11-07T15:04", "x",
                                 "aaaa-bb-cc dd:ee:ff", "2026-99-99T99:99:99+08:00",
                                 "2026-11-07T15:04:05+99:99"])
def test_malformed_time_window_is_validation_error(sqls, bad):
    """05 号 §3.2：时间窗只接受真实 ISO8601；形状对但非日期（字母/月 99）不得漏到 SQL 层再报错。"""
    assert code_of(audit({"timeFrom": bad, "page": 1, "size": 20},
                         user_id=1, user_roles=["admin"])) == "VALIDATION"


def test_trailing_payload_after_datetime_is_rejected_not_truncated(sqls):
    """回归钉：修复前截 19 位静默放行 `…T15:04:05+08:00' OR 1=1`，现在整体形状不匹配即 VALIDATION。"""
    res = audit({"timeFrom": "2026-11-07T15:04:05+08:00' OR 1=1 --", "page": 1, "size": 20},
                user_id=1, user_roles=["admin"])
    assert code_of(res) == "VALIDATION"
    assert sqls == [], "非法时间窗不得发出 SQL"


@pytest.mark.parametrize("raw,local", [
    ("2026-11-07T00:00:00Z", "2026-11-07 08:00:00"),        # UTC → 库内 +08:00
    ("2026-11-07T00:00:00+00:00", "2026-11-07 08:00:00"),
    ("2026-11-07T00:00:00-05:00", "2026-11-07 13:00:00"),
    ("2026-11-07T15:04:05+08:00", "2026-11-07 15:04:05"),   # 已是本地：原样
    ("2026-11-07 15:04:05", "2026-11-07 15:04:05"),         # 无偏移：按裸时间（既有口径）
    ("2026-11-07T15:04:05.123+08:00", "2026-11-07 15:04:05"),  # 毫秒丢弃（DATETIME 无小数秒）
])
def test_time_window_offset_normalized_to_db_local(sqls, raw, local):
    res = audit({"timeFrom": raw, "page": 1, "size": 20}, user_id=1, user_roles=["admin"])
    assert res.errors is None, res.errors
    assert local in sqls[0][1], f"{raw} 应换算为 {local}，实得 {sqls[0][1]}"


def test_user_id_must_be_numeric(sqls):
    assert code_of(audit({"userId": "abc", "page": 1, "size": 20},
                         user_id=1, user_roles=["admin"])) == "VALIDATION"


def test_time_to_uses_same_validation(sqls):
    assert code_of(audit({"timeTo": "not-a-date", "page": 1, "size": 20},
                         user_id=1, user_roles=["admin"])) == "VALIDATION"
