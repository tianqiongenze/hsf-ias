"""gh-green GraphQL 子图（P1）：设备/告警/工单查询（写面走 REST/MQTT，见 docs/30 §3）。"""
from __future__ import annotations

import strawberry

from gh_common.web import Exception429, require_user
from gh_common.scope import jwt_role
from gh_common import alert_scope
from . import repo


@strawberry.type
class Alert:
    id: strawberry.ID
    rule_code: str
    device_code: str
    metric: str
    trig_value: float
    park_code: str
    state: str


@strawberry.type
class Workorder:
    wo_code: str
    park_code: str
    state: str


@strawberry.type
class Query:
    @strawberry.field
    def alerts(self, info: strawberry.Info, parkCode: str | None = None,
               state: str | None = None, page: int = 1, size: int = 20) -> list[Alert]:
        ctx = require_user(info)
        role = jwt_role(ctx)
        user_id = int(ctx["user_id"])
        scope = alert_scope.scope_where(role, user_id)
        result = repo.alerts_list(parkCode, state, page, size, scope)
        return [Alert(id=str(i["id"]), rule_code=i["rule_code"], device_code=i["device_code"],
                      metric=i["metric"], trig_value=float(i["trig_value"]),
                      park_code=i["park_code"], state=i["state"])
                for i in result["items"]]

    @strawberry.field
    def workorders(self, info: strawberry.Info, parkCode: str | None = None) -> list[Workorder]:
        ctx = require_user(info)
        rows = repo.db.query("SELECT wo_code,park_code,state FROM gh_biz.workorder "
                             "WHERE park_code=%s ORDER BY wo_code LIMIT 100", (parkCode,))
        return [Workorder(**r) for r in rows]


@strawberry.type
class Mutation:
    @strawberry.mutation
    def transition_workorder(self, info: strawberry.Info, woCode: str, action: str) -> Workorder:
        ctx = require_user(info)
        role = jwt_role(ctx)
        user_id = int(ctx["user_id"])
        scope = alert_scope.scope_where(role, user_id)
        result = repo.workorder_transition(woCode, action, user_id, role, scope)
        return Workorder(wo_code=result["woCode"], park_code="", state=result["state"])


try:   # strawberry 版本兼容开关（同 gh-iam）
    schema = strawberry.federation.Schema(query=Query, mutation=Mutation,
                                          enable_federation_2=True)
except TypeError:  # pragma: no cover
    schema = strawberry.federation.Schema(query=Query, mutation=Mutation)
