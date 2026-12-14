# -*- coding: utf-8 -*-
"""rs GraphQL 子图的登录态回归钉（AB-41，第二十轮独立复核发现）。

AB-41：rs 的 GraphQLRouter 未挂 `context_getter=gql_context`——四个 sibling 子图都挂了，rs 漏挂
导致 ctx 恒为空；resolver 也没调 `require_user`，两顶层字段（`rsVigor`/`rsVigorLatest`）匿名可达
（docs/23 §5.1 的验收 curl 本身就不带 Authorization）。本文件钉住：解析器签名带 `info` 且首行
`require_user(info)`、router 挂了共享上下文、未登录请求被拒。
"""
import ast
import asyncio
import os
import pathlib
import secrets

import pytest
import strawberry

# R-07 fail-closed：hsf_common.web 在 import 时即要求 env JWT_SECRET 非空。值只在测试进程内
# 随机生成，不写字面量（Mimosa：源码/示例/测试不写可用凭据）。且必须在**其它 rs 测试导入
# app.main 之前**设好——conftest 的 app 包保护会在收集阶段按目录加载，这里用模块级 env 而非夹具。
os.environ.setdefault("JWT_SECRET", secrets.token_hex(32))


@pytest.fixture(scope="module")
def schema():
    import app.main as m
    return m.schema


def _main_src() -> str:
    import app.main as m
    return pathlib.Path(m.__file__).read_text(encoding="utf-8")


def _anon_ctx():
    return {"user_id": 0, "user_name": "", "user_roles": []}


def _user_ctx(roles=("village",)):
    return {"user_id": 3, "user_name": "u3", "user_roles": list(roles)}


def test_query_resolvers_require_login():
    """AST 级断言，不 import app.main：签名带 info 且首步 require_user。"""
    src = pathlib.Path(pathlib.Path(__file__).resolve().parents[1] / "app" / "main.py") \
        .read_text(encoding="utf-8")
    tree = ast.parse(src)
    annotated = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in ("rs_vigor", "rs_vigor_latest"):
            args = [a.arg for a in node.args.args]
            assert "info" in args, f"{node.name} 签名缺 info（AB-41 回归：无法鉴权）"
            calls = [n.func.id if isinstance(n.func, ast.Name) else
                     getattr(n.func, "attr", None)
                     for n in ast.walk(node) if isinstance(n, ast.Call)]
            assert "require_user" in calls, f"{node.name} 未调用 require_user（AB-41 回归）"
            annotated.append(node.name)
    assert sorted(annotated) == ["rs_vigor", "rs_vigor_latest"]


def test_router_wires_shared_context():
    assert "context_getter=gql_context" in _main_src(), \
        "GraphQLRouter 未挂 gql_context（AB-41 回归）"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_anonymous_query_is_rejected(schema):
    result = _run(schema.execute(
        "{ rsVigorLatest(parcelCode: \"L1\") { sceneCode parcelCode } }",
        context_value=_anon_ctx()))
    assert result.errors, "匿名查询竟成功（AB-41 回归）"
    # 拒绝文案是中文（Exception429("UNAUTHENTICATED", "请先登录")），错误码在 extensions；
    # 两者任一命中即算钉住（message 可能被个别传输层剥掉 extensions）。
    err = result.errors[0]
    ext = getattr(err, "extensions", None) or {}
    assert ext.get("code") == "UNAUTHENTICATED" or "UNAUTHENTICATED" in str(err) \
        or "请先登录" in str(err), str(err)


def test_logged_in_query_passes_auth(schema):
    """登录后鉴权面必须放行：repo 层 db 未打桩时错误发生在数据层，不再是 UNAUTHENTICATED。"""
    result = _run(schema.execute(
        "{ rsVigorLatest(parcelCode: \"L1\") { sceneCode parcelCode } }",
        context_value=_user_ctx()))
    if result.errors:
        assert "UNAUTHENTICATED" not in str(result.errors[0])
