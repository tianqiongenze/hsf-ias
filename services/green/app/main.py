"""gh-green main（FastAPI + GraphQLRouter + 设备直报 REST）。"""
from __future__ import annotations

import os

from fastapi import Depends, Header, HTTPException

from gh_common.web import create_app, Exception429
from gh_common.scope import jwt_role
from gh_common import alert_scope
from gh_common.paging import clamp_page

from . import repo


def _startup():
    repo.init_db()
    print("[gh-green] 启动完成", flush=True)


app = create_app("gh-green", startup=_startup)

try:
    from strawberry.fastapi import GraphQLRouter
    from .schema import schema
    app.include_router(GraphQLRouter(schema, context_getter=gql_context), prefix="/graphql")
except Exception as e:                                    # pragma: no cover
    print(f"[gh-green] GraphQL 子图初始化失败（服务仍可用 REST）：{e}", flush=True)


def _decode_token(token: str) -> dict:
    """平台 JWT 验签（HS256 冻结路径 / RS256 开关同 gh_common.web.JWT_ALG）。"""
    import jwt as pyjwt
    from gh_common.web import JWT_SECRET, JWT_ALG
    alg = "RS256" if JWT_ALG == "RS256" else "HS256"
    kwargs = {"algorithms": [alg]}
    if alg == "RS256":
        pubkey = os.environ.get("GH_JWT_PUBLIC_KEY", "")
        if not pubkey:
            raise RuntimeError("JWT_ALG=RS256 但 GH_JWT_PUBLIC_KEY 未注入")
        kwargs["key"] = pubkey
    else:
        kwargs["key"] = JWT_SECRET
    return pyjwt.decode(token, **kwargs)


def require_login(authorization: str = Header(default="")) -> dict:
    token = authorization[7:] if authorization.startswith("Bearer ") else ""
    if not token:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHENTICATED", "message": "请先登录"})
    try:
        payload = _decode_token(token)
    except Exception:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHENTICATED", "message": "凭据无效"})
    return {"user_id": int(payload.get("sub") or 0), "roles": payload.get("roles") or []}


def _http_err(status, code, msg):
    from fastapi import HTTPException as HE
    return HE(status_code=status, detail={"code": code, "message": msg})


# ── 设备直报（设备 token；gh-mqtt 之外的 HTTP 兜底通道，docs/30 §5）────────────────
@app.post("/gh/telemetry")
def telemetry(device: str = Header(default=""), authorization: str = Header(default=""),
              body: dict | None = None):
    """单台设备单条读数上报（MQTT 不可达时的兜底）；值域按 gh_metric 字典校验 fail-closed。"""
    if not device or not authorization.startswith("Bearer "):
        raise _http_err(401, "UNAUTHENTICATED", "设备凭据缺失")
    row = repo.db.query("SELECT pwd_hash,pwd_salt,status,metric_set FROM gh_md.device "
                        "WHERE device_code=%s", (device,), one=True)
    if row is None or row["status"] != "ACTIVE":
        raise _http_err(404, "NOT_FOUND", f"设备未注册或停用：{device}")
    import hashlib
    got = hashlib.sha256((authorization[7:] + row["pwd_salt"]).encode()).hexdigest()
    if got != row["pwd_hash"]:
        raise _http_err(401, "UNAUTHENTICATED", "设备 token 校验失败")
    if not body or "metric" not in body or "value" not in body or "recordedAt" not in body:
        raise _http_err(400, "VALIDATION", "body 需含 metric/value/recordedAt")
    metric = body["metric"]
    allowed = (row["metric_set"] or "").split(",")
    if metric not in allowed:
        raise _http_err(400, "VALIDATION", f"设备未声明指标：{metric}")
    n = repo.insert_reading(device, metric, float(body["value"]), body["recordedAt"],
                            body.get("quality", "OK"))
    return {"accepted": n}


# ── 告警查询 REST（scope 必填，AB-35 口径）────────────────────────────────────────
@app.get("/gh/alerts")
def gh_alerts(state: str | None = None, parkCode: str | None = None,
              page: int = 1, size: int = 20, user: dict = Depends(require_login)):
    role = jwt_role(user)
    scope = alert_scope.scope_where(role, user["user_id"])
    return repo.alerts_list(parkCode, state, page, size, scope)
