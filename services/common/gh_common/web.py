"""gh_common.web——FastAPI 应用工厂 / JWT 验签 / GraphQL 上下文（HSF web.py 形态，平台独立实现）。"""
from __future__ import annotations

import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from prometheus_client import Counter, generate_latest, CONTENT_TYPE_LATEST

# R-07 同口径：JWT_SECRET env 缺失即抛错（fail-closed），禁止源码内置回退密钥
JWT_SECRET = os.environ.get("GH_JWT_SECRET", "")
if not JWT_SECRET:
    raise RuntimeError("env GH_JWT_SECRET 未设置或为空（fail-closed：值由 gh-secrets 注入）")

JWT_ALG = os.environ.get("GH_JWT_ALG", "HS256").upper()

REQ_TOTAL = Counter("gh_http_requests_total", "HTTP请求总数", ["svc", "path", "code"])
REQ_LATENCY = Counter("gh_http_latency_seconds_bucket", "HTTP延迟", ["svc", "path"])


class Exception429(Exception):
    """业务错误载体：graphql-core 透传 .extensions，网关据此拿到 extensions.code。"""

    def __init__(self, code: str, msg: str):
        self.code = code
        self.message = msg
        self.extensions = {"code": code}
        super().__init__(msg)


def require_user(info, roles: list | None = None):
    """鉴权断言：未登录/无角色 → 业务错误（AB-41 判据：resolver 必须显式调用）。"""
    ctx = info.context
    if not ctx.get("user_id"):
        raise Exception429("UNAUTHENTICATED", "请先登录")
    if roles and not set(roles) & set(ctx.get("user_roles") or []):
        raise Exception429("FORBIDDEN", "无权限执行该操作")
    return ctx


def gql_context(request: Request) -> dict:
    """GraphQL 上下文：信任网关注入的身份头（内网安全模型），x-user-name Base64 兼容明文。"""
    import base64 as _b64
    _un = request.headers.get("x-user-name", "")
    try:
        _un = _b64.b64decode(_un, validate=True).decode("utf-8")
    except Exception:
        pass
    return {
        "request": request,
        "user_id": int(request.headers.get("x-user-id") or 0),
        "user_name": _un,
        "user_roles": (request.headers.get("x-user-roles") or "").split(","),
    }


def create_app(svc_name: str, startup=None, readyz=None) -> FastAPI:
    """readyz：可选自定义就绪校验（None=就绪 / str=不就绪原因），缺省查库 SELECT 1。"""
    app = FastAPI(title=f"GH {svc_name}", docs_url=None, redoc_url=None)
    try:
        from anyio import to_thread
        to_thread.current_default_thread_limiter().total_tokens = 200
    except Exception:
        pass
    state = {"ready": False, "started": time.time()}

    @app.on_event("startup")
    async def _s():
        if startup:
            await startup() if hasattr(startup, "__await__") else startup()
        state["ready"] = True

    @app.get("/healthz")
    def healthz():
        return {"svc": svc_name, "status": "up", "uptime": int(time.time() - state["started"])}

    @app.get("/readyz")
    def ready_endpoint():
        if not state["ready"]:
            return PlainTextResponse("not ready", status_code=503)
        if readyz is not None:
            err = readyz()
            if err:
                return PlainTextResponse(str(err), status_code=503)
            return {"ready": True}
        from . import db
        try:
            db.query("SELECT 1")
        except Exception as e:
            return PlainTextResponse(f"db: {e}", status_code=503)
        return {"ready": True}

    @app.get("/metrics")
    def metrics():
        return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.middleware("http")
    async def instrument(request: Request, call_next):
        start = time.time()
        resp = await call_next(request)
        REQ_TOTAL.labels(svc_name, request.url.path, resp.status_code).inc()
        REQ_LATENCY.labels(svc_name, request.url.path).observe(time.time() - start)
        return resp

    return app
