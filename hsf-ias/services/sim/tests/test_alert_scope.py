# -*- coding: utf-8 -*-
"""sim 告警读路由的数据范围（05 §2.4 告警行；docs/28 AB-35 的回归钉）。

AB-35：`/sim/alerts`、`/sim/alerts/statistics` 与两条兼容别名此前只校验登录，村范围完全取决于
调用方自报的入参 villageCode——任意村账号不传村码即读全县告警与统计，而 05 §7.1 端点 4 的
权限列写的是"登录（范围 §2.4 告警行）"。本文件把修复钉成可执行断言：

① 范围谓词来自 JWT roles（hsf_common.scope，ADR-HSF-047），四条路由都带；
② 入参村码只能与范围取交集——越权查询返回空集，而不是被入参放宽；
③ 统计缓存键带范围摘要，不同村的账号不共用同一块聚合结果；
④ 未知角色 / 查不到组织 / 所辖村集为空 → `1=0`，绝不退回"不过滤"；
⑤ repo 层 scope 是必填参数——漏传在调用点就抛 TypeError，而不是静默查全县。

库与缓存都不碰：repo.db.query 换成一个只认 repo 会拼出的那几种谓词的内存求值器，
所以断言落在"返回了哪些行"上，而不只是 SQL 长什么样（参数顺序错了，行就错）。
"""
import collections
import inspect
import itertools
import os
import pathlib
import re
import secrets
import types

import pytest
from fastapi.testclient import TestClient

from app import repo
from hsf_common import alert_scope, scope

TOWN = "530600101"                      # 乡级前缀 9 位（V1/V2 属本乡，V3 属另一乡）
V1, V2, V3 = "53060010101", "53060010102", "53060010301"
DENY = ("1=0", [])
LIST_ROUTES = ("/sim/alerts", "/alerts")
STAT_ROUTES = ("/sim/alerts/statistics", "/alerts/statistics")


def user(uid, *roles):
    return {"user_id": uid, "name": f"u{uid}", "roles": list(roles)}


def jwt_role(who):
    """sim 侧解析角色只走 hsf_common.scope（REST 通道 claims 的键名是 roles）。"""
    return scope.jwt_role(who)


def _row(i, village):
    return {"id": i, "sensor_code": f"S{i}", "rule_code": "R-TEST", "metric": "soil_moisture",
            "trig_value": 8.0, "trig_time": "2026-12-12 08:00:00", "village_code": village,
            "parcel_code": f"L{i}", "state": "OPEN", "handled_by": None, "handled_at": None,
            "closed_at": None, "note": None}


ALERT_ROWS = [_row(3, V3), _row(2, V2), _row(1, V1)]     # 全县 3 个村各 1 条；id 倒序即表序

_COND = re.compile(r"(state|village_code)\s*(LIKE|=)\s*%s")      # 入参过滤写成 `village_code=%s`，
_IN = re.compile(r"village_code\s*IN\s*\((%s(?:\s*,\s*%s)*)\)")    # 范围片段写成 `village_code = %s`：空白可有可无


def _match(sql, args, row) -> bool:
    """按出现顺序消费参数，只认 repo 会拼出的谓词；遇到不认识的形状直接判测试失效
    （求值器放行一条它看不懂的条件，比没有求值器更糟）。LIMIT/OFFSET 的尾参不参与匹配。"""
    tail = sql.split("FROM hsf_biz.alert_record", 1)[1].split("ORDER BY", 1)[0].split("GROUP BY", 1)[0]
    feed = iter(args)
    for cond in (c.strip() for c in tail.split(" AND ")):
        cond = cond.removeprefix("WHERE").strip()
        if cond in ("1=1", ""):
            continue
        if cond == "1=0":
            return False
        m = _COND.fullmatch(cond)
        if m:
            col, op, val = m.group(1), m.group(2), next(feed)
            if op == "=" and row[col] != val:
                return False
            if op == "LIKE" and not row[col].startswith(val[:-1]):     # 乡前缀 9 位 + "%"
                return False
            continue
        m = _IN.fullmatch(cond)
        if m:
            picked = {next(feed) for _ in range(m.group(1).count("%s"))}
            if row["village_code"] not in picked:
                return False
            continue
        raise AssertionError(f"求值器不认识的谓词（repo 的 SQL 形状变了，请同步本桩）：{cond}")
    return True


class _FakeDB:
    """repo.db.query 的替身：只建了 hsf_biz.alert_record 一张表，其余表一律空。"""

    def __init__(self):
        self.seen = []                   # [(sql, args)]，按发出顺序

    def query(self, sql, args=None, one=False):
        a = tuple(args or ())
        self.seen.append((sql, a))
        if "hsf_biz.alert_record" not in sql:
            return {} if one else []
        hits = [r for r in ALERT_ROWS if _match(sql, a, r)]
        if "GROUP BY" in sql:
            col = sql.split("GROUP BY", 1)[1].split("ORDER BY", 1)[0].strip()
            return [{"k": k, "c": c} for k, c in collections.Counter(r[col] for r in hits).most_common()]
        if "COUNT(*)" in sql:
            return {"c": len(hits)} if one else [{"c": len(hits)}]
        return (hits[0] if hits else None) if one else hits


@pytest.fixture(autouse=True)
def clean_scope_caches():
    """hsf_common.alert_scope 的进程内缓存是模块级的：用例之间不得互相喂陈旧组织码/村集。"""
    alert_scope._org_cache.clear()
    alert_scope._villages_cache.clear()
    yield
    alert_scope._org_cache.clear()
    alert_scope._villages_cache.clear()


@pytest.fixture
def fake_db(monkeypatch):
    fake = _FakeDB()
    monkeypatch.setattr(repo.db, "query", fake.query)
    return fake


@pytest.fixture
def org(monkeypatch):
    """hsf_common.scope.party_of 打桩：user_id → 组织码（查不到=空串）；不碰库。"""
    table = {}
    monkeypatch.setattr(alert_scope, "party_of",
                        lambda uid: {"org_code": table.get(uid, ""), "role": ""})
    return table


@pytest.fixture
def villages(monkeypatch):
    """hsf_common.scope.villages_for 打桩：(role, user_id) → 所辖村集。"""
    table = {}
    monkeypatch.setattr(alert_scope, "villages_for",
                        lambda role, uid, code: list(table.get((role, uid), [])))
    return table


@pytest.fixture
def cache(monkeypatch):
    """键 7 走旁路：不连 Redis；同键命中已存结果（模拟 L1/L2 命中）。"""
    holder = types.SimpleNamespace(keys=[], store={})

    def fake_cached(key, ttl, loader, l1_ttl=None, allow_empty=True):
        holder.keys.append(key)
        if key not in holder.store:
            holder.store[key] = loader()
        return holder.store[key]

    monkeypatch.setattr(repo, "cached", fake_cached)
    return holder


@pytest.fixture(scope="module")
def main():
    # R-07 fail-closed：hsf_common.web 要求 env JWT_SECRET 非空。值只在测试进程内随机生成，
    # 不写字面量（Mimosa：源码/示例/测试不写可用凭据）。
    os.environ.setdefault("JWT_SECRET", secrets.token_hex(32))
    try:
        import app.main as m
    except AttributeError as e:
        if "add_event_handler" in str(e):
            pytest.skip("app.main 事件注册与本机 FastAPI 版本不兼容（部署镜像内正常）")
        raise
    return m


@pytest.fixture
def client(main):
    """不进 `with`：TestClient 的上下文管理器才会触发 startup（连库、连 MQTT、起发布池）。"""
    c = TestClient(main.app)
    yield c
    main.app.dependency_overrides.clear()


def as_user(main, who) -> dict:
    """把 require_login 换成固定账号：被测的是账号之后的范围，不是验签（验签另有用例）。"""
    main.app.dependency_overrides[main.require_login] = lambda: who
    return who


# ── 求值器自检：桩自己先得是对的 ────────────────────────────────────────────────
def test_evaluator_self_check():
    row = {"state": "OPEN", "village_code": V1}
    one = "SELECT * FROM hsf_biz.alert_record WHERE 1=1 AND village_code = %s ORDER BY id DESC"
    assert _match(one, (V1,), row) and not _match(one, (V2,), row)
    both = "SELECT * FROM hsf_biz.alert_record WHERE 1=1 AND village_code = %s AND village_code = %s ORDER BY id"
    assert not _match(both, (V2, V1), row)          # 入参村码与范围取交集：不同村 → 空
    assert _match(one.replace("= %s", "LIKE %s"), (TOWN + "%",), row)
    assert _match(one.replace("= %s", "IN (%s,%s)"), (V3, V1), row)
    assert not _match("SELECT * FROM hsf_biz.alert_record WHERE 1=1 AND 1=0", (), row)
    with pytest.raises(AssertionError):
        _match("SELECT * FROM hsf_biz.alert_record WHERE 1=1 OR 1=1", (), row)   # 不认识 ≠ 放行


# ── 五角色 × 四条路由的可见范围 ────────────────────────────────────────────────
CASES = [
    # (说明, 账号, 组织码, 所辖村表, 入参 villageCode, 期望可见村集)
    ("admin 全县", user(1, "admin"), "", {}, None, [V1, V2, V3]),
    ("admin 入参收窄", user(1, "admin"), "", {}, V2, [V2]),
    ("town 乡内村集", user(2, "town"), TOWN, {}, None, [V1, V2]),
    ("village 本村", user(3, "village"), V1, {}, None, [V1]),
    ("village 报别村村码→空集", user(3, "village"), V1, {}, V2, []),
    ("village 报本村村码", user(3, "village"), V1, {}, V1, [V1]),
    ("keeper 所辖设施所在村集", user(4, "keeper"), V2, {("keeper", 4): [V1, V3]}, None, [V1, V3]),
    ("keeper 无派工→空集", user(5, "keeper"), V2, {}, None, []),
    ("coop 关联地块所在村", user(6, "coop"), V3, {("coop", 6): [V3]}, None, [V3]),
    ("未知角色→空集", user(7, "readonly"), V1, {}, None, []),
    ("村角色查不到组织→空集", user(8, "village"), "", {}, None, []),
]


@pytest.mark.parametrize("path", LIST_ROUTES)
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_alert_list_routes_are_scoped(main, client, fake_db, org, villages, path, case):
    _, who, code, held, asked, expected = case
    org[who["user_id"]] = code
    villages.update(held)
    as_user(main, who)
    params = {"page": 1, "size": 50}
    if asked:
        params["villageCode"] = asked
    body = client.get(path, params=params).json()
    assert sorted(i["villageCode"] for i in body["items"]) == sorted(expected), body
    assert body["total"] == len(expected)


@pytest.mark.parametrize("path", STAT_ROUTES)
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_alert_statistics_routes_are_scoped(main, client, fake_db, cache, org, villages, path, case):
    _, who, code, held, asked, expected = case
    org[who["user_id"]] = code
    villages.update(held)
    as_user(main, who)
    params = {"dim": "village"}
    if asked:
        params["villageCode"] = asked
    body = client.get(path, params=params).json()
    assert body["dim"] == "village"
    assert sorted(i["key"] for i in body["items"]) == sorted(expected), body


def test_query_string_cannot_promote_role(main, client, fake_db, org):
    org[3] = V1
    as_user(main, user(3, "village"))
    body = client.get("/sim/alerts", params={"role": "admin", "roles": "admin,town",
                                              "user_id": 1, "page": 1, "size": 50}).json()
    assert [i["villageCode"] for i in body["items"]] == [V1]
    assert body["total"] == 1


def test_bad_dim_is_still_400(main, client, fake_db, org):
    org[3] = V1
    as_user(main, user(3, "village"))
    r = client.get("/sim/alerts/statistics", params={"dim": "bogus"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "VALIDATION"


# ── 角色解析：取自 JWT，顺序无关，不自带优先级表 ────────────────────────────────
@pytest.mark.parametrize("perm", list(itertools.permutations(["coop", "keeper"])))
def test_role_resolution_ignores_token_order(perm):
    assert jwt_role({"roles": list(perm)}) == "keeper"           # 告警/通知域：FACILITY_PRIORITY


def test_scope_follows_a_verified_token(main, fake_db, org):
    """require_login（验签）→ _alert_scope：角色来自验签后的 claims，不是任何入参。
    （hsf_common.web 在 import 时即要求 env JWT_SECRET——到本用例 main 夹具已注入。）"""
    from hsf_common import web
    org[3] = V1
    who = main.require_login("Bearer " + web.issue_token(3, "村账号", ["village"]))
    assert jwt_role(who) == "village"
    assert main._alert_scope(who) == ("village_code = %s", [V1])
    nobody = main.require_login("Bearer " + web.issue_token(9, "无角色者", []))
    assert nobody["roles"] == [] and main._alert_scope(nobody) == DENY


def test_party_lookup_miss_is_an_empty_set(main, fake_db):
    """不打桩 party_of/villages_for：party 表查无此人、派工表为空 → `1=0`（不退回不过滤）。"""
    assert main._alert_scope(user(99, "village")) == DENY
    assert main._alert_scope(user(98, "keeper")) == DENY
    assert main._alert_scope(user(97, "coop")) == DENY


def test_sim_carries_no_role_priority_table(main):
    """ADR-HSF-035：五角色优先级表只许在 hsf_common.scope；sim 侧只许调用。"""
    dup = re.compile(r'^\s*def _role_of\b|^\s*(ROLE|FACILITY)_PRIORITY\s*='
                     r'|\(\s*"admin",\s*"town",\s*"village",\s*"(?:keeper|coop)",\s*"(?:coop|keeper)"\s*\)', re.M)
    for f in (pathlib.Path(main.__file__), pathlib.Path(repo.__file__)):
        assert not dup.search(f.read_text(encoding="utf-8")), f"{f.name} 自带角色优先级表/解析定义"


# ── 结构钉：任何读告警表的路由都必须带范围 ──────────────────────────────────────
def test_every_route_reading_alert_record_carries_scope(main):
    paths = []
    for route in main.app.routes:
        fn = getattr(route, "endpoint", None)
        if fn is None:
            continue
        src = inspect.getsource(fn)
        if "repo.alerts_list(" in src or "repo.statistics(" in src:
            assert "_alert_scope(user)" in src, f"{route.path} 读告警表却没带主体范围（AB-35 回归）"
            paths.append(route.path)
    assert sorted(paths) == sorted(LIST_ROUTES + STAT_ROUTES)


@pytest.mark.parametrize("call", [lambda: repo.alerts_list(None, None, 1, 20),
                                  lambda: repo.statistics("state", None)])
def test_scope_is_a_required_argument(call):
    """scope 没有缺省值：漏传在调用点就抛 TypeError，不会静默查全县。"""
    with pytest.raises(TypeError):
        call()


# ── 键 7：统计缓存按主体范围分键 ────────────────────────────────────────────────
def test_statistics_cache_key_separates_scopes(fake_db, cache):
    a = repo.statistics("village", None, ("village_code = %s", [V1]))
    b = repo.statistics("village", None, ("village_code = %s", [V2]))
    again = repo.statistics("village", None, ("village_code = %s", [V1]))
    k1, k2, k3 = cache.keys
    assert k1 == k3 and k1 != k2, "不同村的账号共用了一块统计缓存（越权数据经缓存二次泄露）"
    assert k1.startswith("hsf:stat:alerts:village:") and k1 != "hsf:stat:alerts:village:all"
    assert [i["key"] for i in a["items"]] == [V1]
    assert [i["key"] for i in b["items"]] == [V2]
    assert [i["key"] for i in again["items"]] == [V1]            # 第三次是缓存命中：拿回的是本村那块


def test_admin_statistics_key_is_byte_identical_to_round_one(fake_db, cache):
    repo.statistics("state", None, ("", []))
    repo.statistics("state", V2, ("", []))
    assert cache.keys == ["hsf:stat:alerts:state:all", f"hsf:stat:alerts:state:{V2}"]


def test_denied_scopes_share_one_cached_empty_block(fake_db, cache):
    repo.statistics("state", None, DENY)
    repo.statistics("state", None, DENY)
    k1, k2 = cache.keys
    assert k1 == k2 and k1 != "hsf:stat:alerts:state:all"        # 空集块自成一键，绝不落进 admin 的 all
    assert len(fake_db.seen) == 1                                 # 第二次命中缓存，没有再打库
