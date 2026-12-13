"""gh-iam main（FastAPI + GraphQLRouter；探针三件套由 create_app 提供）。"""
from __future__ import annotations

import os

from gh_common.web import create_app, gql_context

from . import repo


def _startup():
    repo.init_db()
    print("[gh-iam] 启动完成", flush=True)


app = create_app("gh-iam", startup=_startup)

try:
    from strawberry.fastapi import GraphQLRouter
    from .schema import schema
    app.include_router(GraphQLRouter(schema, context_getter=gql_context), prefix="/graphql")
except Exception as e:                                    # pragma: no cover
    print(f"[gh-iam] GraphQL 子图初始化失败（服务仍可用 REST）：{e}", flush=True)
