"""HSF sim-svc：IoT 模拟设备与读数发布（:8095，REST 非 GraphQL——05 号 §7/D-05-3，二期 2.0）。

二期职责（docs/07 §2.5 冻结）：只"造数与发数"——MQTT 发布器（paho-mqtt 连 hsf-mqtt，
心跳 MQTT_INTERVAL=2s/轮 48 条）+ `POST /sim/tick` 批量触发同步发布（响应含 published
条数）+ 设备台账 seed。一期规则引擎/时序写入职责已移交 iot 服务（:8097）。

鉴权复用同一 JWT（Authorization: Bearer，HS256）；错误码 HTTP 映射见 05 号 §2.1。
机器/脚本流量直连（NodePort 31211），一期不做端点级限流（评审 R10）。
"""
import os
import sys

sys.path.insert(0, "/srv")

import jwt
from fastapi import Depends, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from hsf_common.web import create_app, decode_token
from hsf_common.paging import clamp_page
from hsf_common import alert_scope
from hsf_common import scope

from . import mqtt_pub, repo

app = create_app("sim")
# CORS 允许 web 源（03 号 §4.5 端点表；一期局域网内网，env 可收紧）
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o],
    allow_methods=["*"], allow_headers=["*"],
)

# 与签发侧同源：hsf_common.web.JWT_SECRET（集群由 hsf-secrets 注入 JWT_SECRET env）
try:
    from hsf_common.web import JWT_SECRET as _ISSUER_SECRET
except Exception:
    _ISSUER_SECRET = ""
JWT_SECRET = os.environ.get("JWT_SECRET") or _ISSUER_SECRET

MQTT_HOST = os.environ.get("MQTT_HOST", "hsf-mqtt")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER", "hsf")
MQTT_PASS = os.environ.get("MQTT_PASS", "")

# v1.1 异步化（ADR-HSF-028）：SIM_ASYNC=off 一键回退一期同步行为；SYNC_MAX_STEPS 内
# 保持同步响应（published 条数——E2E 用例 16 常规契约零改动），超过走 202+jobId
SIM_ASYNC_ON = os.environ.get("SIM_ASYNC", "on").strip().lower() not in ("off", "0", "false")
SYNC_MAX_STEPS = max(1, int(os.environ.get("SIM_SYNC_MAX_STEPS", "4")))
PUB_CLIENTS = max(1, int(os.environ.get("PUB_CLIENTS", "4")))

# 鸭子类型：SIM_ASYNC=on 时为 jobs.PublisherPool（is_connected/publish_readings/
# published_total/stop 同签名），off 时为单连接 MqttPublisher（完全旧行为）
publisher: mqtt_pub.MqttPublisher | None = None
jobs_mgr = None


def _http_err(status: int, code: str, msg: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": msg})


def require_login(authorization: str = Header(default="")) -> dict:
    """REST 通道 JWT 校验：无 token/无效 → 401 UNAUTHENTICATED（05 号 §7.1）。"""
    token = authorization[7:] if authorization.startswith("Bearer ") else ""
    if not token:
        raise _http_err(401, "UNAUTHENTICATED", "请先登录")
    try:
        payload = decode_token(token)   # R-31：统一验签入口（HS256 冻结路径 / JWT_ALG=RS256 公钥验签）
    except Exception:
        raise _http_err(401, "UNAUTHENTICATED", "凭据无效或已过期")
    return {"user_id": int(payload.get("sub") or 0),
            "name": payload.get("name") or "", "roles": payload.get("roles") or []}


def _page(page: int, size: int) -> tuple[int, int]:
    """分页规约（05 号 §2.2）——单一来源见 hsf_common.paging（ADR-HSF-036）。"""
    return clamp_page(page, size)


def _alert_scope(user: dict) -> tuple[str, list]:
    """告警查询的主体范围谓词（05 号 §2.4 告警行；角色解析在 hsf_common.scope、谓词与查表在
    hsf_common.alert_scope——与 iot REST 共用同一份，ADR-HSF-047）。

    角色恒取自 JWT roles，入参 villageCode 只能与之取交集。无已知角色/查不到组织/所辖村集为空
    一律得到 `1=0` 片段——查询面空集，绝不退回「不过滤」（docs/28 AB-35：此前这四条告警读路由
    只校验登录，任意村账号不传村码即可读全县告警与统计）。
    """
    return alert_scope.scope_where(scope.jwt_role(user), user["user_id"])


def _startup():
    global publisher, jobs_mgr
    repo.init_db()
    repo.seed_if_empty()  # 48 台设备（幂等双守卫；alert_rule/种子告警已移交 iot）
    if SIM_ASYNC_ON:
        from . import clock_lease, jobs
        clock_lease.init_db()   # 跨副本时钟租约表（D-09，幂等）

        def _leased_heartbeat():
            base = clock_lease.lease_base(1)
            if base is None:
                # Never publish process-local timestamps when multiple replicas are active.
                print("[sim] 心跳跳过：跨副本时钟租约不可用", flush=True)
                return []
            return repo.heartbeat_readings(base=base)

        pool = jobs.PublisherPool(_leased_heartbeat, MQTT_HOST, MQTT_PORT,
                                  MQTT_USER, MQTT_PASS, size=PUB_CLIENTS)
        pool.start()
        publisher = pool
        jobs_mgr = jobs.JobManager(pool, repo.generate_readings,
                                   queue_max=int(os.environ.get("SIM_JOB_QUEUE_MAX", "8")),
                                   workers=max(1, int(os.environ.get("SIM_JOB_WORKERS", "4"))),
                                   leaser=clock_lease.lease_base)
        jobs_mgr.start()
        print(f"[sim] v1.1 异步发布：池连接={PUB_CLIENTS}，steps>{SYNC_MAX_STEPS} 走 202 任务",
              flush=True)
    else:
        publisher = mqtt_pub.MqttPublisher(repo.heartbeat_readings, MQTT_HOST, MQTT_PORT,
                                           MQTT_USER, MQTT_PASS)
        publisher.start()
        jobs_mgr = None
        print("[sim] SIM_ASYNC=off：一期同步行为（单连接）", flush=True)


app.add_event_handler("startup", _startup)


# ── 端点 1：POST /sim/tick（FR-502；v1.1 混合形态，docs/07 §2.5 + ADR-HSF-028）──────

@app.post("/sim/tick")
def sim_tick(steps: int = 1, user: dict = Depends(require_login)):
    """steps 轮 × 48 台 → MQTT QoS1 发布。

    混合响应（v1.1）：
      steps≤SYNC_MAX_STEPS（缺省 4）→ 同步发布，200 {"published":N,...}（一期冻结形态，
        E2E 用例 16"tick 后 5s 内 latest 可查"零改动）；
      steps>SYNC_MAX_STEPS 且 SIM_ASYNC=on → 入后台任务，202 {"jobId","steps","mode":
        "async","state":"QUEUED","mqtt_connected"}——即时返回解除单请求 2.4 万条 ×41s
        串行等待（R-01 tick p95 判据口），进度查 GET /sim/tick/jobs/{jobId}；
      SIM_ASYNC=off → 全量回退一期同步行为。"""
    n = max(1, min(int(steps or 1), repo.TICK_MAX_STEPS))
    if jobs_mgr is not None and n > SYNC_MAX_STEPS:
        jid = jobs_mgr.submit(n)
        if jid is None:
            raise _http_err(503, "BUSY", "异步发布任务队列已满，请稍后重试")
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=202, content={
            "jobId": jid, "steps": n, "mode": "async", "state": "QUEUED",
            "mqtt_connected": bool(publisher.is_connected()) if publisher else False})
    base = None
    if jobs_mgr is not None:
        from . import clock_lease
        base = clock_lease.lease_base(n)
        if base is None:
            raise _http_err(503, "CLOCK_LEASE_UNAVAILABLE",
                            "跨副本时钟租约不可用，已停止发布以避免 recorded_at 冲突")
    readings = repo.generate_readings(n, base=base)
    published = publisher.publish_readings(readings) if publisher else 0
    return {"published": int(published), "steps": len(readings),
            "mqtt_connected": bool(publisher.is_connected()) if publisher else False}


# ── 端点 1b：GET /sim/tick/jobs/{job_id}（v1.1 异步任务进度）──────────────────────

@app.get("/sim/tick/jobs/{job_id}")
def sim_job_status(job_id: str, user: dict = Depends(require_login)):
    """异步批量发布任务进度：{jobId,steps,state,published[,error]}；404=不存在或已淘汰。"""
    if jobs_mgr is None:
        raise _http_err(404, "NOT_FOUND", "异步发布未启用（SIM_ASYNC=off）")
    j = jobs_mgr.status(job_id)
    if j is None:
        raise _http_err(404, "NOT_FOUND", f"任务不存在或已淘汰：{job_id}")
    return j


# ── 端点 2：GET /sim/sensors（FR-501）─────────────────────────────────────────────

@app.get("/sim/sensors")
def sim_sensors(villageCode: str | None = None, metric: str | None = None,
                page: int = 1, size: int = 20, user: dict = Depends(require_login)):
    page, size = _page(page, size)
    return repo.sensors_list(villageCode, metric, page, size)


# ── 端点 3：GET /sim/latest（FR-502③，快路径读 sensor.last_*——二期由 iot 维护）────

@app.get("/sim/latest")
def sim_latest(villageCode: str | None = None, user: dict = Depends(require_login)):
    return repo.latest(villageCode)


# ── 端点 4：GET /sim/alerts（FR-504，一期冻结契约保留为只读；写入方=iot）───────────
# 范围：05 §2.4 告警行（admin 全县 / town 乡内村集 / village 本村 / keeper 所辖设施所在村集 /
# coop 关联地块所在村集）。端点 4、端点 5 与下面两条兼容别名读的是同一张 alert_record，
# 四条路由必须带同一个范围谓词——只收端点 4 等于没收（AB-35）。

@app.get("/sim/alerts")
def sim_alerts(state: str | None = None, villageCode: str | None = None,
               page: int = 1, size: int = 20, user: dict = Depends(require_login)):
    page, size = _page(page, size)
    return repo.alerts_list(state, villageCode, page, size, _alert_scope(user))


# ── 端点 5：GET /sim/alerts/statistics（FR-505）───────────────────────────────────

@app.get("/sim/alerts/statistics")
def sim_alerts_statistics(dim: str = "state", villageCode: str | None = None,
                          user: dict = Depends(require_login)):
    try:
        return repo.statistics(dim, villageCode, _alert_scope(user))
    except ValueError as e:
        raise _http_err(400, "VALIDATION", str(e))


# ── 兼容别名（workflow 任务口径 GET /alerts、/alerts/statistics、/sensor/latest；
#    正式契约 = 05 号 §7.1 冻结端点，本组别名仅为任务文本对齐）───────────────────────
# 别名与正式端点同数据同范围：别名的权限口径不得比正式端点宽。

@app.get("/alerts")
def alerts_alias(state: str | None = None, villageCode: str | None = None,
                 page: int = 1, size: int = 20, user: dict = Depends(require_login)):
    page, size = _page(page, size)
    return repo.alerts_list(state, villageCode, page, size, _alert_scope(user))


@app.get("/alerts/statistics")
def alerts_statistics_alias(dim: str = "state", villageCode: str | None = None,
                            user: dict = Depends(require_login)):
    try:
        return repo.statistics(dim, villageCode, _alert_scope(user))
    except ValueError as e:
        raise _http_err(400, "VALIDATION", str(e))


@app.get("/sensor/latest")
def sensor_latest_alias(villageCode: str | None = None, user: dict = Depends(require_login)):
    return repo.latest(villageCode)
