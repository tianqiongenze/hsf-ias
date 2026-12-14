# 05 HSF GraphQL 接口与集成设计

> 版本：v1.0（设计冻结稿）｜ 编制日期：2026-11-07 ｜ 编制：数据架构师
> 上游依据：`hsf/CONVENTIONS.md`（端口/实体/网关强制约定）、`hsf/docs/01`（SRS 全部 FR 验收标准）、`hsf/docs/04`（DDL/编码/缓存/枚举存储值冻结点）
> 参考实现（已验证）：DV-IAS `docs/06-GraphQL接口与集成设计.md`；代码 `dv-ias/gw/gateway.js`（网关三件套）、`dv-ias/services/iam/app/schema.py`、`dv-ias/services/governance/app/schema.py`（Strawberry Federation 子图与实体桩模式）
> 冻结声明：**本文 SDL 是接口唯一事实源（SDD）**；代码中 Python 字段用 snake_case，经 Strawberry 默认命名转换上线为 camelCase——**本文 SDL 即线上契约**（A-05-3）。状态机枚举与 04 号 DDL 存储值一一对应。
> 该声明自 2026-11-30 起由门禁执行而非仅约定：`bash scripts/ci.sh contract`（已并入 `ci.sh all` 与 `ci/pipeline.yaml` 的 `contract` stage）把本文各子图围栏与该子图实际打印的 SDL 逐字段比对，现测 **drift=0 / fields=140 / enum_input_members=37**。比较口径不对称（根字段与 `enum`/`input` 双向穷尽、实体按文档节选、可空性参与比较而默认值不参与）与被否决方案见 `docs/adr/ADR-HSF-037`；**网关 supergraph 组合、已发布客户端回归与 `rs`/`uplink` 的 REST 面不在同一比较面**（`docs/28` G-17）。

---

## 0. 决议与假设清单（先读）

| # | 类型 | 内容 | 理由 |
|---|---|---|---|
| D-05-1 | 决议 | 分页采用 **offset 分页**（`page/size` + `XxxPage{total,page,size,items}`），不采用 DV-IAS docs/06 §3 承诺的 Relay Connection（`first/after`） | 与 DV-IAS **已验证实现**一致（`iam/app/schema.py:94-104`）；一期量级小（地块 ≤1 万），COUNT 代价可忽略；cursor 分页列二期增强。这是对参考**设计文档**的显式裁剪，以参考**代码实现**为准 |
| D-05-2 | 决议 | 401 口径澄清：GraphQL 通道未登录/错密返回 **HTTP 200 + `errors[0].extensions.code=UNAUTHENTICATED`**；REST 通道（sim）返回 **HTTP 401**。SRS FR-701/FR-703 中"返回 401"以 `extensions.code` 断言等价执行（E2E 断言 code 而非 HTTP 状态码） | GraphQL 惯例（业务错误不映射 HTTP 5xx/4xx）；网关仅限流路径用 HTTP 429。DV-IAS `web.py require_user` 同语义 |
| D-05-3 | 决议 | sim 为 **REST 服务而非 GraphQL 子图**（FastAPI，NodePort 31211 直连），其 REST 契约在本文 **§7.1** 统一冻结（评审 R21③） | `CONVENTIONS.md` §1 明确"sim IoT 模拟与告警（FastAPI 非 GraphQL）"；k6 时序压测直打 REST 更简单 |
| D-05-4 | 决议 | 业务错误码扩展 `INVALID_TRANSITION` / `CODE_DUPLICATED`（在 DV-IAS 七个基础码之外新增） | FR-303/FR-403 要求"非法流转返回业务错误码"、FR-101 要求编码冲突可区分；网关 formatError 仅脱敏 `INTERNAL*` 前缀，业务码不受影响 |
| D-05-5 | 决议 | `@key` 实体仅 4 个：`Party(id)`/`LandParcel(code)`/`FarmProject(code)`/`Facility(code)`；Workorder/Alert 等无跨子图引用诉求，不做实体；**`Organization` 为普通类型（非 @key 实体）**——无任何跨子图引用方，§1.2/§3.1 已同步（评审 R12） | `CONVENTIONS.md` §1 强制同名实体清单；无引用不做实体，减少组合复杂度 |
| D-05-6 | 决议 | 时间字段 SDL 类型为 `String`，格式 **ISO8601 +08:00**（如 `2026-11-07T15:04:05+08:00`） | DV-IAS 已验证实现即 String（`governance/app/schema.py:29`）；自定义 Scalar 一期无增益 |
| D-05-7 | 决议 | 一期**无 Subscription**；实时性靠轮询（大屏 5s，`docs/06` §8 模式） | 一期无推送通道需求（无 MQ）；WebSocket 列二期 |
| D-05-8 | 决议 | 网关**不做查询深度限制/APQ**（DV-IAS docs/06 §1 承诺项的裁剪）：内网受控 + JWT + 限流 + 鉴权已覆盖一期威胁模型 **【部分推翻——2026-11-14 R-26/ADR-HSF-026：深度限制已实施（gw express 层护栏，`QUERY_DEPTH_MAX` 默认 10/`QUERY_FIELD_COUNT_MAX` 默认 300/`QUERY_GUARD=off` 回退开关，新错误码 `QUERY_TOO_DEEP` 400），APQ 仍不做；推翻理由与阈值依据见 ADR-HSF-026】** | DV-IAS 实际网关未实现深度限制（`gateway.js` 注释），避免承诺未实现能力；列为二期加固 |
| A-05-1 | 假设 | 分页 `total` 一律返回真实 COUNT（不沿用 DV-IAS `total=-1` 简化） | 一期量级下 COUNT 可忽略；前端直接渲染总数 |
| A-05-2 | 假设 | 告警状态推进接口 `POST /sim/alerts/{id}/transition` 冻结为二期（P2）；一期验收最低口径=查询+统计（FR-504 原文允许） | `hsf/docs/01` FR-504"最低验收口径：可查询、可统计" |

---

## 1. 联邦架构

### 1.1 拓扑

```
管理端(Web:31210)  一张图大屏(Web)  移动端H5(Web)  k6/Locust/E2E
        │ HTTPS/HTTP（NodePort 30099）
        ▼
Apollo Gateway（gw：8090 业务 /graphql + 9090 /healthz 探针）
  JWT(HS256) 校验 · 令牌桶限流 RATE_CAP=6000/min · 身份头注入
  · formatError 脱敏(INTERNAL* → UNAVAILABLE) · CORS · INTROSPECTION 开关
  ├── iam       子图  http://iam-svc.hsf-prod.svc.cluster.local:8091/graphql
  ├── land      子图  http://land-svc.hsf-prod.svc.cluster.local:8092/graphql
  ├── project   子图  http://project-svc.hsf-prod.svc.cluster.local:8093/graphql
  ├── facility  子图  http://facility-svc.hsf-prod.svc.cluster.local:8094/graphql
  └── （sim 为 REST :8095，NodePort 31211 直连，不进联邦，见 §8）
```

### 1.2 子图注册表

| 子图 | 端口 | Service（hsf-prod） | 职责（限界上下文） | 本图拥有的 @key 实体 | 引用的外部实体（桩） | Strawberry 显式 types 注册（`CONVENTIONS.md` §2.4） |
|---|---|---|---|---|---|---|
| iam | 8091 | iam-svc | 组织/账号/角色/登录/审计 | Party(id)（`Organization` 为普通类型，非 @key 实体——D-05-5，评审 R12） | — | `[Party, Organization]`（types 列表可含普通类型） |
| land | 8092 | land-svc | 地块主数据/统一编码/GeoJSON | LandParcel(code) | Party | `[LandParcel, Party]` |
| project | 8093 | project-svc | 项目 7 态全周期 | FarmProject(code) | Party、LandParcel | `[FarmProject, Party, LandParcel]` |
| facility | 8094 | facility-svc | 设施台账/二维码/工单 4 态 | Facility(code) | Party、LandParcel | `[Facility, Party, LandParcel]` |
| sim | 8095 | sim-svc | IoT 模拟/时序/规则告警（REST） | —（非联邦） | —（直读库） | —（FastAPI 无 schema） |

> **强制**：每个子图 `strawberry.federation.Schema(query=…, mutation=…, types=[上表清单], enable_federation_2=True)` 必须显式传 `types`——未注册实体不进 SDL，网关组合直接 400（DV-IAS 真实生产事故，`CONVENTIONS.md` §2.4）。冒烟 `IMPORT-OK` 后另做 SDL 断言（§11 V-16）。

### 1.3 联邦实体总表（跨子图同名强制）

| 实体 | @key | 拥有者 | 被引用（字段路径） | 解析模式 |
|---|---|---|---|---|
| `Party` | `id` | iam | land: `LandParcel.holder`；project: `FarmProject.supervisor`；facility: `Workorder.reporter/.assignee` | 本地桩：引用子图仅持有 key 字段，`_resolve_reference` 返回 `cls(id=…)` 桩，其余字段由网关路由回 iam 解析 |
| `LandParcel` | `code` | land | project: `FarmProject.parcels[]`；facility: `Facility.parcel` | 同上（code 桩） |
| `FarmProject` | `code` | project | —（一期无引用方；预留 DV-IAS 互查） | — |
| `Facility` | `code` | facility | —（一期无引用方；预留） | — |

> 桩模式代码证据：`dv-ias/services/governance/app/schema.py:8-15`（Party 桩 `_resolve_reference` 返回 `cls(id=id)`，name 等由 iam 子图提供）。验收路径：`{ landParcel(code:"L5306000001"){ code holder { name } } }` 一次组合返回真实种子数据（`CONVENTIONS.md` §3.8）。

### 1.4 网关（gw）设计

| 项 | 冻结值 | 依据 |
|---|---|---|
| 端口 | 业务 8090（/graphql）、探针 9090（/healthz，进程存活即 200）；容器同时声明 8090+9090 | `CONVENTIONS.md` §2.5 |
| NodePort | 30099（上线前 `ss -tln` 核验） | `hsf/docs/00` C6 |
| JWT | HS256 共享密钥（Secret `hsf-secrets` 的 `JWT_SECRET`，与子图 `issue_token` 同源）；`sub` 强制字符串（PyJWT≥2.10）。**R-31 增补（ADR-HSF-027，2026-11-14）**：`JWT_ALG` env/Secret 键支持 RS256 非对称签名演进——iam 私钥签发（kid 头）+gw/REST 公钥验签，HS256 为默认冻结兼容开关；RS256 模式伪造 HS256 共享密钥令牌被 algorithms 白名单拒绝 | `CONVENTIONS.md` §2.1/§2.7、docs/24 §4 R-31 |
| 身份头 | 校验通过后注入 `x-user-id` / `x-user-roles` / `x-user-name`（**Base64 编码**，HTTP 头仅允许 ByteString）；未登录清空头；子图 b64decode 失败按明文回退 | `CONVENTIONS.md` §2.7 |
| 限流 | 令牌桶 `RATE_CAP=6000/min`（env 可调），按 `user.sub` 或 `ip` 分桶；超限 **HTTP 429** + `RATE_LIMITED` | `CONVENTIONS.md` §2.6 |
| 错误脱敏 | `extensions.code` 以 `INTERNAL` 开头 → 替换为 `{"message":"服务内部错误，请稍后重试","extensions":{"code":"UNAVAILABLE"}}` | `CONVENTIONS.md` §2.6 |
| 内省 | `INTROSPECTION` env 控制（dev 开/生产关） | DV-IAS gateway.js 同参 |
| 查询护栏 | `QUERY_GUARD=on`（默认开）/`off` 回退开关；`QUERY_DEPTH_MAX` 默认 10（20 层恶意深查询必拒）、`QUERY_FIELD_COUNT_MAX` 默认 300；违规 → HTTP 400 + `errors[0].extensions.code=QUERY_TOO_DEEP`。**R-26（2026-11-14，ADR-HSF-026）推翻 D-05-8"一期不做"**，manifest 注入口径见 20-services.yaml | docs/24 §4 R-26、对标③ |
| SUBGRAPHS env | `iam=http://iam-svc.hsf-prod.svc.cluster.local:8091/graphql,land=http://land-svc.hsf-prod.svc.cluster.local:8092/graphql,project=http://project-svc.hsf-prod.svc.cluster.local:8093/graphql,facility=http://facility-svc.hsf-prod.svc.cluster.local:8094/graphql` | §1.1 |
| 伪造头 | 客户端伪造的 `x-user-*` 在网关 `willSendRequest` 中被覆盖/剥离，子图只信任网关注入 | DV-IAS gateway.js 同法（FR-703 验收） |

---

## 2. 全局接口规约

### 2.1 错误码注册表（`extensions.code`）

| code | 语义 | 典型触发 | REST(sim) HTTP 映射 | 对应验收 |
|---|---|---|---|---|
| `UNAUTHENTICATED` | 未登录 / 凭据无效 | 无 token、token 过期、手机号或口令错误 | 401 | FR-701③、FR-703 |
| `FORBIDDEN` | 已登录但越权 | 角色不含该操作、数据范围外对象 | 403 | FR-702 |
| `VALIDATION` | 参数/业务校验失败 | 村码不存在、GeoJSON 非法、面积负数、办结未填反馈 | 400 | FR-102 等 |
| `NOT_FOUND` | 对象不存在 | 编码/ID 查无、token 失效 | 404 | FR-102/401 |
| `CONFLICT` | 并发/重复提交 | 同一对象并发写冲突（一期乐观兜底） | 409 | 通用 |
| `RATE_LIMITED` | 网关限流 | 超 6000/min | 429 | FR-705 |
| `INVALID_TRANSITION` | **状态机非法流转**（跨态/回退/未终态操作） | `RESERVED` 直接 `startConstruction`；`ACCEPTED` 回退申报 | 400 | FR-303/FR-403 |
| `CODE_DUPLICATED` | 统一编码冲突 | 并发取号撞 `uk_*` 且重试 3 次失败 | 409 | FR-101 |
| `UNAVAILABLE` | 下游不可用 / **内部错误脱敏后** | 子图异常（INTERNAL* 被网关替换为本码） | 503 | `CONVENTIONS.md` §2.6 |

错误 JSON 形状（GraphQL 通道，业务错误 HTTP 仍为 200——D-05-2）：

```json
{
  "errors": [{
    "message": "项目处于 RESERVED 状态，不允许 startConstruction",
    "path": ["startConstruction"],
    "extensions": { "code": "INVALID_TRANSITION", "fromState": "RESERVED", "action": "startConstruction" }
  }],
  "data": { "startConstruction": null }
}
```

规约：① `message` 为面向用户的中文文案（不暴露 SQL/堆栈）；② `extensions.code` 必填、其余键可选；③ 内部异常一律以 `UNAVAILABLE` 出网关（脱敏）；④ 子图实现载体为 `hsf_common.web.Exception429(code, msg)` 模式（DV-IAS 已验证）。

### 2.2 分页规约（D-05-1）

| 项 | 规约 |
|---|---|
| 入参 | `page: Int = 1`（**下界 ≥1**）、`size: Int = 20`（**下界 ≥1**）；上限冻结：顶层列表 `size ≤ 100`，嵌套列表（`Facility.workorders`）`size ≤ 50`，超限静默取边界值 |
| 返回 | `type XxxPage { total: Int! page: Int! size: Int! items: [Xxx!]! }`（`total` 为真实 COUNT，A-05-1） |
| 排序 | 业务表默认 `ORDER BY id DESC`（新→旧）；主数据点查与树不受影响；时序按 `recorded_at DESC` |
| 深分页 | 一期不做 cursor；`page*size ≤ 10000` 软约束（越界返回空页） |
| 二期演进 | `Connection(first/after)` 仅当单表 >10 万行且深翻页成为常态时引入，届时旧分页字段 `@deprecated` 保留两个版本周期 |

> **补记（第六轮，2026-11-30）**：本节两条边界（上界静默钳制 + `page ≥ 1`）此前在代码里是**分裂且不完备**的——
> `rs /alerts`、`uplink /tasks` 完全未钳制（`?size=10^8` 会按字面进 `LIMIT`，与 V-29 的期望相反），
> 其余 7 处只钳上界（负数入参直达 SQL 触发 1064）。现已由 `services/common/hsf_common/paging.py::clamp_page`
> 统一实现（**钳制发生在进 SQL 之前**，响应 `page/size` 回显钳制后的值），上限值仍按端点显式传入（顶层 100 / 嵌套 50）。
> 静态门禁项『分页钳制单一来源』阻止再复制；裁定见 `docs/adr/ADR-HSF-036`，验证见 `docs/25` §17.9。
> 同理 `docs/04` §4.8 审计查询的 `timeFrom/timeTo` 现为**真实 ISO8601 校验**（非法日期 → `VALIDATION`，
> `Z`/`±HH:MM` 归一到库内 +08:00），不再是只比字符形状。

### 2.3 命名 / 时间 / 敏感字段规约

| 项 | 规约 |
|---|---|
| 命名 | SDL/线上 camelCase；Python snake_case（Strawberry 默认转换，A-05-3） |
| 时间 | `String`，ISO8601 +08:00（D-05-6）；空值为 `null` 不用 `"-"` |
| 手机号/联系方式 | 仅 `phoneMasked` / `contactMasked` 输出（`mask_phone`：11 位手机号 3+4+4，如 `138****0601`——评审 R21④）；**SDL 不含** `phoneHash/phoneEnc/contactEnc` 字段——SDL 即契约，敏感字段不进契约（NFR-06） |
| 全局 ID | 不做全局 base64 ID；实体 key 直接用业务编码（`code`）或库内 `id` 字符串（@key 语义自足） |
| 幂等 | mutation 不做请求级幂等键（一期）；业务幂等由 `uk_*`（编码/流水号/告警键）承载 |

### 2.4 鉴权与数据范围矩阵（FR-702 冻结）

角色：`admin`(县)/`town`(乡)/`village`(村)/`keeper`(管护)/`coop`(合作社)；网关注入 `x-user-id/x-user-roles`，子图据此过滤。

| 查询/操作 | admin | town | village | keeper | coop |
|---|---|---|---|---|---|
| `orgTree` / `parties` | 全县 | 本乡（org_code 前缀 9 位） | 本村 | 本人组织 | 本人组织 |
| `landParcels` / `landGeojson` / `landStats` | 全县 | 乡内村集 | `village_code=本村` | **空集**（无地块范围） | 强制追加 `holder_id=me`（传入村码取交集） |
| `farmProjects` | 全县 | `applicant_org_code` 前缀 9 位 | 空集 | 空集 | 空集 |
| `facilities` | 全县 | 乡内村集 | 本村 | 所辖设施（其 assignee 工单关联的 facility 集合） | 关联地块上的设施 |
| `workorders` | 全县 | 乡内村集 | 本村 | `assignee_id=me` | `reporter_id=me` |
| alerts（sim REST） | 全县 | 乡内村集 | 本村 | 所辖设施所在村集 | 关联地块所在村集 |
| 写操作归属 | 全部 | 乡内申报/流转/派单 | 本村登记/受理/销项 | 接单办结反馈 | 仅上报 |
| 越权行为 | 返回空集或 `FORBIDDEN`（查询→空集，写→FORBIDDEN），均记审计 `result=DENIED` | | | | |

---

## 3. iam 子图（:8091）

职责：组织树、五角色账号、JWT 登录、审计落地。DDL：04 号 §3.1~3.3；缓存：`hsf:md:org:tree:v{n}`（04 号 §8.2 键 1）。

### 3.1 SDL（冻结）

```graphql
# ═══ iam 子图 schemas/iam.graphql（线上 camelCase）═══

"平台账号主体（联邦实体，拥有者=iam）"
type Party @key(fields: "id") {
  id: ID!
  name: String!
  "admin|town|village|keeper|coop"
  role: String!
  "脱敏手机号 138****0601；明文/密文不出图"
  phoneMasked: String!
  orgCode: String!
  org: Organization
}

"组织节点（普通类型，非联邦实体：无跨子图引用方，@key 无必要——D-05-5，评审 R12）"
type Organization {
  code: String!
  name: String!
  "COUNTY|TOWNSHIP|VILLAGE|KEEP_UNIT|COOP"
  level: String!
  parent: Organization
  children: [Organization!]!
}

"登录成功载荷；失败 → UNAUTHENTICATED"
type AuthPayload {
  token: String!
  name: String!
  roles: [String!]!
  partyId: ID!
}

"审计日志（只读投影；仅插入由各子图写路径落库，04 号 §4.8）"
type AuditLog {
  id: ID!
  userId: ID
  userName: String
  action: String!
  objectType: String
  objectId: String
  ip: String
  "OK|DENIED|ERROR"
  result: String!
  createdAt: String
}

type PartyPage { total: Int! page: Int! size: Int! items: [Party!]! }
type AuditLogPage { total: Int! page: Int! size: Int! items: [AuditLog!]! }

type Query {
  "组织树（缓存 hsf:md:org:tree:v{n}）"
  orgTree: [Organization!]!
  party(id: ID!): Party
  "按组织前缀分页（数据范围矩阵 §2.4）"
  parties(orgCode: String, page: Int! = 1, size: Int! = 20): PartyPage!
  "当前登录人（未登录 → null）"
  me: Party
  "审计过滤查询（FR-704：按用户/动作/时间窗过滤；仅 admin，越权 FORBIDDEN——评审 R16 补落点）"
  auditLogs(userId: ID, action: String, timeFrom: String, timeTo: String,
            page: Int! = 1, size: Int! = 20): AuditLogPage!
}

type Mutation {
  "登录：SM3 摘要索引 + SM3-PBKDF2 校验；签发 JWT(sub=partyId 字符串)"
  login(phone: String!, password: String!): AuthPayload!
}
```

### 3.2 目录与验收

| 操作 | 签名要点 | 权限 | 错误码 | 缓存动作 | 对应 FR |
|---|---|---|---|---|---|
| `orgTree` | 返回 ≥9 种子节点 | 任意登录 | — | 读键 1 | FR-701① |
| `login` | 成功签发 token、`sub` 为字符串；失败 `UNAUTHENTICATED`（审计 login_fail） | 公开 | UNAUTHENTICATED | 无 | FR-701②③ |
| `me` / `party` | 联邦实体解析入口 | 登录 | — | 无 | FR-703 |
| `parties` | orgCode 前缀过滤 | 登录（范围 §2.4） | — | 无 | FR-702 |
| `auditLogs` | userId/action/timeFrom/timeTo 过滤（FR-704） | **仅 admin** | FORBIDDEN | 无（读池直查） | FR-704 |

> 一期组织/账号维护走种子脚本（幂等双守卫，04 号 §9.1）；`createOrg/createParty` 管理端 CRUD 不在一期 SDL（00 号 §6.1 一期范围表未列）。账号停用/锁定无接口：`account.status`（active/locked，04 号 §3.3）为运维手动置位标志，连续失败自动锁定列二期（03 号 DDD-A3 口径，评审 R6 收敛）。

---

## 4. land 子图（:8092）

职责：地块登记（统一编码）、台账分页、一张图 GeoJSON、权属联邦引用。DDL：04 号 §3.4；缓存：键 2/3。

### 4.1 SDL（冻结）

```graphql
# ═══ land 子图 schemas/land.graphql ═══

"地块（联邦实体，拥有者=land；@key=统一编码）"
type LandParcel @key(fields: "code") {
  code: String!          # L+6位区划+4位序号
  name: String!
  villageCode: String!
  areaMu: Float          "亩"
  soilType: String
  cropType: String
  "ACTIVE|RETIRED"
  status: String!
  "权属人（联邦桩 → iam.Party，FR-104）"
  holder: Party
  "GeoJSON geometry（Polygon）字符串，前端直接 JSON.parse"
  geojson: String
  createdAt: String      "ISO8601+08:00"
}

"联邦桩（iam 拥有）"
type Party @key(fields: "id") { id: ID! }

type LandParcelPage { total: Int! page: Int! size: Int! items: [LandParcel!]! }

"一张图统计（FR-203 角标数据源；评审 R15 补面积聚合落点）"
type LandStats {
  villageCode: String!
  "地块总数（=landParcels.total 同源 COUNT）"
  total: Int!
  "总面积（亩，SUM(area_mu)，未登记面积为 null 的地块不计入）"
  totalAreaMu: Float
}

input RegisterParcelInput {
  name: String!
  villageCode: String!
  holderId: ID
  areaMu: Float
  soilType: String
  cropType: String
  "GeoJSON Polygon 字符串（应用层校验合法性与坐标范围）"
  geojson: String
}

type Query {
  "按编码精确查询（uk_parcel_code 点查）"
  landParcel(code: String!): LandParcel
  "按村分页（数据范围 §2.4：village 强制本村 / coop 强制 holder_id=me / keeper 空集）"
  landParcels(villageCode: String, page: Int! = 1, size: Int! = 20): LandParcelPage!
  "一张图数据源：整村 FeatureCollection JSON（缓存 hsf:land:geojson:{villageCode}）"
  landGeojson(villageCode: String!): String!
  "一张图统计：地块总数/总面积（FR-203；数据范围 §2.4，keeper 空集返回 0/null）"
  landStats(villageCode: String!): LandStats!
}

type Mutation {
  "登记地块（admin/village）：服务端生成编码 L+区划+序号，返回含 code"
  registerParcel(input: RegisterParcelInput!): LandParcel!
}
```

### 4.2 目录与验收

| 操作 | 权限 | 错误码 | 缓存失效 | 对应 FR |
|---|---|---|---|---|
| `landParcel` | 公开查询（存在即返回） | — | 读键 3 | FR-102③ |
| `landParcels` | 登录（范围 §2.4） | — | 读键 3 | FR-102② |
| `landGeojson` | 登录 | VALIDATION（村码非法） | 读键 2 | FR-103 |
| `landStats` | 登录（范围 §2.4） | VALIDATION（村码非法） | 无（COUNT/SUM 读池直查） | FR-203 |
| `registerParcel` | admin / village | VALIDATION、NOT_FOUND、CODE_DUPLICATED、FORBIDDEN | 删键 2（前缀）+键 3 | FR-102①、FR-101 |

---

## 5. project 子图（:8093）

职责：项目全周期 7 态状态机、项目-地块关联、监理联邦引用。DDL：04 号 §4.1~4.3；缓存：键 4。

### 5.1 SDL（冻结）

```graphql
# ═══ project 子图 schemas/project.graphql ═══

"高标准农田项目（联邦实体，拥有者=project）"
type FarmProject @key(fields: "code") {
  code: String!          # P+6位区划+4位序号
  name: String!
  buildYear: Int!
  content: String
  applicantOrgCode: String!
  "7 态：RESERVED|SUBMITTED|APPROVED|CONSTRUCTING|SUPERVISED|ACCEPTED|PERFORMED（存储值=04号§4.1）"
  state: ProjectState!
  "监理人（联邦桩 → iam.Party，FR-304）"
  supervisor: Party
  "关联地块（联邦桩列表 → land.LandParcel，FR-301）"
  parcels: [LandParcel!]!
  "验收归档结论（PERFORMED 态回填，FR-305）"
  acceptanceNote: String
  createdAt: String
  updatedAt: String
}

enum ProjectState {
  RESERVED SUBMITTED APPROVED CONSTRUCTING SUPERVISED ACCEPTED PERFORMED
}

"联邦桩（iam 拥有）"
type Party @key(fields: "id") { id: ID! }
"联邦桩（land 拥有）"
type LandParcel @key(fields: "code") { code: String! }

type FarmProjectPage { total: Int! page: Int! size: Int! items: [FarmProject!]! }

type ProjectTransition {
  id: ID!
  action: String!        # 冻结存储值=§5.2 mutation 名：submitProject/approveProject/startConstruction/startSupervision/acceptanceProject/acceptanceArchive（FR-302 断言对象——评审 R13）
  fromState: ProjectState!
  toState: ProjectState!
  actorId: ID!
  note: String
  createdAt: String
}

input CreateProjectInput {
  name: String!
  buildYear: Int!
  content: String
  applicantOrgCode: String!
  supervisorId: ID
  "关联地块编码集（校验全部存在于 hsf_md.land_parcel）"
  parcelCodes: [String!]!
}

type Query {
  farmProject(code: String!): FarmProject
  farmProjects(state: ProjectState, buildYear: Int, page: Int! = 1, size: Int! = 20): FarmProjectPage!
  "流转留痕时间线（FR-302）"
  projectTransitions(code: String!): [ProjectTransition!]!
}

type Mutation {
  "立项（admin/town）：生成 P 编码，初始 RESERVED"
  createProject(input: CreateProjectInput!): FarmProject!
  "申报 RESERVED→SUBMITTED（town/admin）"
  submitProject(code: String!): FarmProject!
  "审批 SUBMITTED→APPROVED（admin）"
  approveProject(code: String!): FarmProject!
  "开工 APPROVED→CONSTRUCTING（admin/town）"
  startConstruction(code: String!): FarmProject!
  "转监理 CONSTRUCTING→SUPERVISED（admin/town）"
  startSupervision(code: String!): FarmProject!
  "验收 SUPERVISED→ACCEPTED（admin）"
  acceptanceProject(code: String!, note: String): FarmProject!
  "验收归档 ACCEPTED→PERFORMED，note 入 acceptance_note（FR-305）"
  acceptanceArchive(code: String!, note: String!): FarmProject!
}
```

### 5.2 状态机转移表（FR-303 全覆盖单测的冻结依据）

| # | from | action（mutation） | to | 允许角色 | 非法路径示例（必须被拒） |
|---|---|---|---|---|---|
| 1 | RESERVED | submitProject | SUBMITTED | town/admin | RESERVED→APPROVED（跳态）、RESERVED→CONSTRUCTING |
| 2 | SUBMITTED | approveProject | APPROVED | admin | SUBMITTED→CONSTRUCTING（跳态） |
| 3 | APPROVED | startConstruction | CONSTRUCTING | admin/town | APPROVED→SUPERVISED |
| 4 | CONSTRUCTING | startSupervision | SUPERVISED | admin/town | CONSTRUCTING→ACCEPTED |
| 5 | SUPERVISED | acceptanceProject | ACCEPTED | admin | SUPERVISED→PERFORMED |
| 6 | ACCEPTED | acceptanceArchive | PERFORMED | admin | **ACCEPTED→SUBMITTED（回退）** |
| — | 其余一切组合 | 任何流转 mutation | — | — | 一律 `INVALID_TRANSITION` 且不落库（**7 态×6 动作**转移矩阵单测全覆盖） |

### 5.3 目录与验收

| 操作 | 权限 | 错误码 | 缓存失效 | 对应 FR |
|---|---|---|---|---|
| `farmProject` / `farmProjects` | admin/town（§2.4） | — | 读键 4 | FR-301 |
| `projectTransitions` | admin/town | NOT_FOUND | 无 | FR-302 |
| `createProject` | admin/town | VALIDATION/NOT_FOUND/CODE_DUPLICATED | 删键 4 | FR-301 |
| 6 个流转 mutation | 见 §5.2 | INVALID_TRANSITION、FORBIDDEN、NOT_FOUND | 删键 4 | FR-302/303/304/305 |

---

## 6. facility 子图（:8094）

职责：设施台账、二维码、工单 4 态闭环。DDL：04 号 §3.5、§4.4~4.5；缓存：键 5/6/9。

### 6.1 SDL（冻结）

```graphql
# ═══ facility 子图 schemas/facility.graphql ═══

"设施（联邦实体，拥有者=facility）"
type Facility @key(fields: "code") {
  code: String!          # F+6位区划+4位序号
  "WELL机井|PUMP_STATION泵站|CANAL渠道|ROAD道路"
  type: FacilityType!
  name: String!
  villageCode: String!
  buildYear: Int
  "NORMAL|BROKEN|REPAIRING|RETIRED"
  status: FacilityStatus!
  "所属地块（联邦桩 → land.LandParcel，FR-401②）"
  parcel: LandParcel
  "扫码 token（仅 facilityByToken 路径使用；不随台账列表下发）"
  qrToken: String
  "本设施工单（嵌套分页，size≤50）"
  workorders(page: Int! = 1, size: Int! = 20): WorkorderPage!
  createdAt: String
}

enum FacilityType { WELL PUMP_STATION CANAL ROAD }
enum FacilityStatus { NORMAL BROKEN REPAIRING RETIRED }

"巡检/报修工单（非实体，D-05-5）"
type Workorder {
  id: ID!
  sn: String!            # WO+yyyyMMdd+6位序号
  facility: Facility
  "OPEN|ACCEPTED|DISPATCHED|RESOLVED|APPROVED（存储值=04号§4.4）"
  state: WorkorderState!
  description: String
  "联系方式脱敏（SM4 解密后 mask；密文不出图）"
  contactMasked: String
  "上报人（联邦桩 → iam.Party；workorder.reporter_id NOT NULL，04 号 §4.2）"
  reporter: Party!
  "派单对象 keeper（联邦桩）"
  assignee: Party
  resolveNote: String
  "绩效积分（一期恒 null，FR-404）"
  perfScore: Int
  transitions: [WorkorderTransition!]!
  createdAt: String
  updatedAt: String
}

enum WorkorderState { OPEN ACCEPTED DISPATCHED RESOLVED APPROVED }

"联邦桩（iam 拥有）"
type Party @key(fields: "id") { id: ID! }
"联邦桩（land 拥有）"
type LandParcel @key(fields: "code") { code: String! }

type WorkorderTransition {
  id: ID!
  action: String!        # 冻结存储值=§6.2 mutation 名：acceptWorkorder/dispatchWorkorder/resolveWorkorder/approveWorkorder（与评审 R13 同类统一）
  fromState: WorkorderState!
  toState: WorkorderState!
  actorId: ID!
  note: String
  createdAt: String
}

type FacilityPage { total: Int! page: Int! size: Int! items: [Facility!]! }
type WorkorderPage { total: Int! page: Int! size: Int! items: [Workorder!]! }

input RegisterFacilityInput {
  type: FacilityType!
  name: String!
  villageCode: String!
  parcelCode: String
  buildYear: Int
}

type Query {
  facility(code: String!): Facility
  "台账组合过滤（FR-405：类型/村/状态三条件可任选）"
  facilities(type: FacilityType, villageCode: String, status: FacilityStatus,
             page: Int! = 1, size: Int! = 20): FacilityPage!
  "工单列表（数据范围 §2.4：keeper 仅 assignee_id=me）"
  workorders(state: WorkorderState, villageCode: String, facilityCode: String,
             page: Int! = 1, size: Int! = 20): WorkorderPage!
  workorder(id: ID!): Workorder
  "移动端扫码直达（FR-601）：token=uk_qr_token 点查，需登录"
  facilityByToken(token: String!): Facility
}

type Mutation {
  "登记设施（admin/village）：生成 F 编码并签发 qr_token"
  registerFacility(input: RegisterFacilityInput!): Facility!
  "上报工单（任意登录角色；FR-602 移动上报复用本 mutation）"
  reportWorkorder(facilityCode: String!, description: String!, contact: String): Workorder!
  "受理 OPEN→ACCEPTED（village/town/admin）"
  acceptWorkorder(id: ID!): Workorder!
  "派单 ACCEPTED→DISPATCHED，assigneeId 必填且须为 keeper（town/admin）"
  dispatchWorkorder(id: ID!, assigneeId: ID!): Workorder!
  "办结 DISPATCHED→RESOLVED，note 必填（被派单 keeper 或 admin）"
  resolveWorkorder(id: ID!, note: String!): Workorder!
  "销项 RESOLVED→APPROVED（village/town/admin）"
  approveWorkorder(id: ID!): Workorder!
}
```

### 6.2 工单状态机转移表（FR-403 冻结依据）

| # | from | action | to | 允许角色 | 关键校验 |
|---|---|---|---|---|---|
| 1 | OPEN | acceptWorkorder | ACCEPTED | village/town/admin | — |
| 2 | ACCEPTED | dispatchWorkorder | DISPATCHED | town/admin | `assigneeId` 对应 party.role=keeper，否则 VALIDATION |
| 3 | DISPATCHED | resolveWorkorder | RESOLVED | assignee 本人或 admin | `note` 必填（办结反馈，FR-403） |
| 4 | RESOLVED | approveWorkorder | APPROVED | village/town/admin | — |
| — | 其余一切组合 | — | — | — | `INVALID_TRANSITION` 且不落库（**5 态×4 动作**矩阵单测全覆盖——评审 R21⑨） |

### 6.3 目录与验收

| 操作 | 权限 | 错误码 | 缓存失效 | 对应 FR |
|---|---|---|---|---|
| `facility` / `facilities` | 登录（§2.4） | — | 读键 5 | FR-401/405 |
| `facilityByToken` | 登录 | NOT_FOUND（token 失效） | 读键 6 | FR-402/601 |
| `workorders` / `workorder` | 登录（§2.4） | — | 无（走库，工单流转频繁） | FR-403/702 |
| `registerFacility` | admin/village | VALIDATION/NOT_FOUND/CODE_DUPLICATED | 删键 5 | FR-401① |
| `reportWorkorder` | 任意登录 | NOT_FOUND、VALIDATION | 删键 9 | FR-403/602 |
| 4 个流转 mutation | 见 §6.2 | INVALID_TRANSITION、FORBIDDEN、NOT_FOUND、VALIDATION | 删键 9 + 键 5 | FR-403/404 |

---

## 7. sim 服务（REST，:8095，NodePort 31211）

> **非 GraphQL**（D-05-3）：IoT 时序写入与告警为机器/脚本流量（tick 定时、k6 压测直打），REST 更直接；不进联邦组合，避免大 payload 拖累网关。鉴权复用同一 JWT（`Authorization: Bearer`），错误码复用 §2.1（HTTP 映射列生效）。**限流仅网关通道**（RATE_CAP=6000/min，FR-705/E2E 用例 12 走 30099）：sim 直连端点（31211）一期不做端点级限流——机器流量直打为压测前提（ADR-HSF-003 R3），如需限流列二期（评审 R10：删除端点 1 的 429 承诺）。

### 7.1 端点契约（冻结）

| # | 方法/路径 | 入参 | 出参（200） | 权限 | 错误 | 对应 FR |
|---|---|---|---|---|---|---|
| 1 | `POST /sim/tick` | query：`steps=1`（生成步数）；body 无 | `{"inserted": <int>, "batches": <int>, "alerts_created": <int>}` | 登录（任意角色） | 401（限流仅网关通道，见 §7 说明——评审 R10） | FR-502 |
| 2 | `GET /sim/sensors` | query：`villageCode`、`metric`、`page`、`size` | `{"total":48,"page":1,"size":20,"items":[{sensorCode,metric,villageCode,parcelCode,status,lastValue,lastRecordedAt}]}` | 登录 | — | FR-501 |
| 3 | `GET /sim/latest` | query：`villageCode` | `{"items":[{sensorCode,metric,value,recordedAt}]}`（快路径读 `sensor.last_*`，缓存键 10） | 登录 | — | FR-502③ |
| 4 | `GET /sim/alerts` | query：`state`(OPEN/PROCESSING/CLOSED)、`villageCode`、`page`、`size` | `{"total":…,"page":…,"size":…,"items":[{id,sensorCode,ruleCode,metric,trigValue,trigTime,villageCode,state,handledBy,handledAt,closedAt,note}]}` | 登录（范围 §2.4 告警行） | — | FR-504 |
| 5 | `GET /sim/alerts/statistics` | query：`dim=state\|rule\|village`、`villageCode` | `{"dim":"village","items":[{"key":"53060010101","count":12},…]}`（缓存键 7/8） | 登录（范围 §2.4 告警行） | — | FR-505 |
| 6 | `POST /sim/alerts/{id}/transition` | body：`{"action":"handle"\|"close","note":"…"}` | 告警对象（更新后） | admin/town/village | **二期实现（A-05-2）**；接口冻结于本期契约为 P2 | FR-504（最低口径=端点 4/5） |
| 7 | `GET /healthz` `GET /readyz` `GET /metrics` | — | 探针/Prometheus text | 公开/公开/内网 | — | NFR-08 |

> **第十二轮补正（端点表也是发布面）**：本表 7 条连同其余服务的 REST 面（代码侧现测 33 条已注册路由）已由
> `scripts/rest_contract_check.py` 与代码**双向**对账并挂进 `bash scripts/ci.sh contract`——文档写了但路由从未注册、
> 注册了但任何文档都没写过、路径存在但动词写错，任一命中即该段 `exit=1`。本表 6 号端点是当前唯一进台账的例外
> （`hsf-ias/contracts/rest_doc_only.json`，`ref` 指向本文卷首 **A-05-2**）：本行称"二期实现"，而 `hsf/docs/03`
> 称"冻结为二期 P2"、`hsf/docs/07` 称"二期不实现"，三处口径互相矛盾；这是产品决策，不是门禁能替作者修平的事实，
> 已登记 **R-37** 待 owner 裁定。裁定之前，任何排期都不得把 6 号端点当作可用能力，也不得为了让门禁变绿而删除本行——
> 台账与门禁都不接受"把问题改成答案"。入口：`python scripts/rest_contract_check.py selftest`、
> `python scripts/rest_contract_check.py check <仓库根>`。见 `docs/25` §17.15、**ADR-HSF-039**、`docs/28` AB-26、
> `docs/27` CTR-10。
>
> **第二十轮补正（AB-35：告警读路由的范围从未落到 sim 这一边）**：§2.4 的 `alerts（sim REST）` 行与端点 4 的权限列
> 自一期冻结起就要求按角色限定村范围，但 sim 的实现只校验登录——村范围完全取决于调用方自报的 `villageCode`，任意村账号
> 不传村码即可读全县告警与统计；同一张 `alert_record` 的 4 条读路由（端点 4、端点 5 与两条兼容别名
> `GET /alerts`、`GET /alerts/statistics`）全部如此（规则在 iot REST 那一侧是实现了的，sim 这一侧从来没写）。
> 第二十轮处置（**ADR-HSF-047**）：
> ① 四条路由统一带主体范围谓词；算法与查表只在 `hsf_common/alert_scope.py` 一份（iot REST 与 sim REST 共用，角色解析仍取
> `hsf_common.scope.jwt_role`），入参 `villageCode` 只能与范围取**交集**，越权查询返回空集（§2.4 越权行：查询→空集，不是 403）；
> ② 端点 5 与两条别名的权限列由"登录"补正为"登录（范围 §2.4 告警行）"——它们读的是同一张表的聚合，只收端点 4 等于没收；
> 这是**收紧**，admin 的调用形状与响应逐字不变，村/乡账号不传村码时由"全县"变为"本范围"；
> ③ 键 7 的 `{scope}` 段增补主体范围摘要（`docs/04` §8 键 7），admin 键逐字不变；
> ④ 端点 2/3（`/sim/sensors`、`/sim/latest`）的权限列仍是"登录"（§2.4 没有 sensors/latest 行），**不在本次改动内**——
> iot 二期的 `GET /devices` 读同一张 `hsf_biz.sensor` 却按范围过滤，两处口径不一致，登记 **R-38** 待 owner 裁定；
> 裁定之前不得把端点 2/3 当作"已按范围收口"来引用。
> 回归钉：`hsf-ias/services/sim/tests/test_alert_scope.py`（五角色 × 四条路由 + 缓存分键 + 结构钉）；静态门禁新增
> 「子图自带告警范围谓词」「告警范围谓词来源缺失」两条判定（`static_gate.py`）。修前红原件 `hsf-ias/logs/ab35_red_r20.txt`、
> 反证副本 `hsf-ias/logs/vac_r20.py`，红→绿记录见 `docs/25` §17.23、`docs/28` AB-35。

### 7.2 告警规则引擎（一期 4 条，阈值在 04 号 §4.7/本文双冻结）

| rule_code | metric | 条件 | 告警 state 初值 | 边界值单测（FR-503） |
|---|---|---|---|---|
| RULE_DROUGHT | soil_moisture | `value < 15` | OPEN | 14.9 触发 / 15.1 不触发 |
| RULE_WATERLOGGING | soil_moisture | `value > 85` | OPEN | 85.1 触发 / 84.9 不触发 |
| RULE_GALE | wind_speed | `value > 17` | OPEN | 17.1 触发 / 16.9 不触发 |
| RULE_PEST | pest_index | `value > 80` | OPEN | 80.1 触发 / 79.9 不触发 |

规则执行契约：① 仅评估**本次 tick 新生成读数**；② 命中写 `hsf_biz.alert_record`，`(sensor_code, rule_code, trig_time)` 幂等（04 号 §4.6）；③ 一条读数命中多条规则 → 多条告警；④ 告警写入后失效缓存键 7/8。

### 7.3 tick 写入契约（NFR-04）

```
POST /sim/tick?steps=1
  → 每步对 48 台 sensor 各生成 1 条读数（值域见 04 号 §4.7）
  → INSERT 1000 条/批 execute_many（写池 hsf_app）
  → 更新 sensor.last_value/last_recorded_at
  → 规则引擎评估新读数 → alert_record
  → 响应 inserted/batches/alerts_created
压测口径：≥10 批/s × 1000 条 持续 60s ≥ 1 万条/s，0 失败（k6 直打 31211）
```

---

## 8. 集成与预留

### 8.1 与 DV-IAS 的联邦互查预留（`hsf/docs/00` §2）

| 项 | 一期口径 |
|---|---|
| 实体同名对齐 | HSF 四实体命名与 DV-IAS `Party`(@key id) 模式一致，语法层可被对方网关组合 |
| 语义边界 | **不打通**：HSF Party=平台账号主体（admin/town/village/keeper/coop），DV-IAS Party=村户居民——同名异义，互查前须做 ID 映射 ACL（三期评估） |
| 上级平台导出 | 统一编码（L/P/F/S）即可映射"全国农田建设综合监测监管平台"上报粒度；导出通道三期（`hsf/docs/00` §3 集成对接行） |

### 8.2 明确不做（一期边界，引用 `hsf/docs/00` §4.2）

MCP 工具层、A2A、消息推送、WebSocket/SSE、APQ、外部系统 ACL（短信/支付/政务共享/气象拉取）——均不在一期；二期按真实 IoT 与用户量评估接入顺序。

---

## 9. 假设汇总

见 §0 决议与假设清单（D-05-1~8、A-05-1~2）。传导自 01 号 SRS 的 A4（传感器 metric/编码业务基线）已在 04 号 §4.7 冻结闭环。

---

## 10. 验收矩阵（接口层，与 04 号 V-01~15 并行执行）

| # | 验收项 | 验证方法（验收环境执行） | 对应 |
|---|---|---|---|
| V-16 | 四子图 SDL 组合成功 | `curl http://10.167.2.175:30099/ -X POST -H 'Content-Type: application/json' -d '{"query":"{ __typename }"}'` → 200 且网关日志无组合错误；各子图 `_entities` 含 §1.3 全部 @key | §1 |
| V-17 | 联邦跨域（holder） | `{"query":"{ landParcel(code:\"L5306000001\"){ code holder { name } } }"}` → holder.name=种子权属人 | §1.3/FR-104 |
| V-18 | 联邦跨域（supervisor+parcels） | `{ farmProject(code:"P5306000001"){ supervisor { name } parcels { code } } }` → 真实种子数据 | FR-304/301 |
| V-19 | 联邦跨域（parcel） | `{ facility(code:"F5306000001"){ parcel { code } } }` | FR-401② |
| V-20 | 登录与 401 口径 | 错密 `login` → errors[0].extensions.code=UNAUTHENTICATED（HTTP 200，D-05-2）；无 token 查 `me` → me=null | FR-701③ |
| V-21 | 限流 429 | 循环 >RATE_CAP 次请求 → HTTP 429 + RATE_LIMITED | FR-705 |
| V-22 | 非法流转拒绝 | RESERVED 项目直接 `startConstruction` → INVALID_TRANSITION；DB 状态仍 RESERVED（不落库）；转移矩阵单测 7 态×6 动作 / 5 态×4 动作全过 | FR-303/403 |
| V-23 | 编码冲突 | 并发 registerParcel 同村 → 至多一个成功，冲突者重试或 CODE_DUPLICATED，无重复码 | FR-101 |
| V-24 | 数据范围 | village 登录 `landParcels` 仅本村；keeper `workorders` 仅 assignee=me；coop `landParcels` 仅 holder=me | FR-702①② |
| V-25 | 伪造身份头 | 携带伪造 `x-user-id: 1` 无 token 访问写操作 → UNAUTHENTICATED（网关剥离伪造头） | FR-703 |
| V-26 | 工单全闭环 E2E | report→accept→dispatch(keeper)→resolve(note)→approve 依序成功；非法穿插步骤被拒 | FR-403 |
| V-27 | tick 与最新值 | 连续两次 `/sim/tick` → inserted 单调递增；`/sim/latest` 返回 48 台最新值 | FR-502 |
| V-28 | 告警边界与统计 | 4 规则边界值单测过；`/sim/alerts?state=OPEN` 过滤正确；statistics 与明细聚合一致 | FR-503/505 |
| V-29 | 分页上限 | `size=500` 请求 → 实际返回 ≤100 条且 size=100（静默钳制） | §2.2 |
| V-30 | 错误脱敏 | 构造子图内部异常 → 网关返回 code=UNAVAILABLE + 固定中文文案，无堆栈/SQL 泄漏 | §2.1 |
| V-31 | 分页下界（第六轮新增，已钉为单测） | `size=-3` → 钳为 1、`page=0` → 钳为 1（OFFSET 0）；负数**不会出现在 SQL 的 LIMIT/OFFSET 参数元组里**；`rs /alerts`、`uplink /tasks` 同口径 | §2.2（`docs/25` §17.9 F-1） |
| V-32 | 审计时间窗真实校验（第六轮新增，已钉为单测） | `timeFrom="2026-99-99T99:99:99+08:00"`/`"aaaa-bb-cc dd:ee:ff"`/`"昨天"` → `VALIDATION`（不进 DB）；`Z` 与 `-05:00` 按 UTC 归一到库内 +08:00 | §2.3 时间口径 / `docs/04` §4.8（`docs/25` §17.9 F-2） |
| V-33 | 审计面越权不留痕于 DB（第六轮新增，已钉为单测） | 非 admin 调 `auditLogs` → `FORBIDDEN` 且**该请求发出 0 条 SQL**；匿名 → `UNAUTHENTICATED` 同样 0 条 | FR-702/704（`test_audit_access.py` 54 例，含 2 例 `userId: ID` 字面量兼容回归钉） |

---

## 11. 附：SDL ↔ Python 字段映射示例（开发对照，A-05-3）

| SDL（线上） | Python（strawberry） | 说明 |
|---|---|---|
| `landParcel` | `def land_parcel(...)` | Query 字段默认转换 |
| `villageCode` | `village_code: str` | 类型字段默认转换 |
| `registerParcel(input:)` | `def register_parcel(self, info, input: RegisterParcelInput)` | mutation 默认转换 |
| `Party._resolve_reference` | `@classmethod def _resolve_reference(cls, id: strawberry.ID)` | 桩模式，`dv-ias/services/governance/app/schema.py:13-15` |

---

## 12. 外部项目集成契约目录（目标架构草案；未发布 API）

> 边界依据：用户 2026-11-29 确认 HSF 作为数字乡村/高标准农田共享底座，伞形智慧农业功能不整体并入。此节是集成设计基线候选，**不是当前运行接口**。新增 receiver、表、topic、Secret 或网络入口须先完成业务案例/数据授权/安全评审及 ADR，再实现。

### 12.1 集成模式与责任边界

| 方向 | 目标模式 | 责任边界 / 现状 |
|---|---|---|
| HSF 内部查询 | 当前 GraphQL Federation + REST | 仅 HSF 内部子图；现有四个 `@key` 实体与 sim/iot/rs REST 契约继续冻结。外部系统不得加入内部 Federation 组合，除非单独评审身份、可用性、schema ownership 与威胁模型 |
| 真实设备 telemetry | 当前 MQTT `hsf/sensor/{deviceCode}/{metric}` | 只收已注册设备的时序 telemetry；按现行 QoS1、ACL、topic/payload/凭证规则。不能复用作视频/图片载荷，也不代表 command 下行已开放 |
| 政府/监管上报 | `uplink` adapter | 仅 outbound 上报任务/回执；当前 `transport` 是 stub。真实协议按每个监管平台的合同/鉴权/幂等规范单独 adapter，不把 stub `ACKED` 当作真实平台 ACK |
| AI/视频事件进入 HSF | **候选** HTTPS REST adapter（未来可作为新服务/受控入口） | 只提交结构化事件摘要及获批证据引用；不接收任意 SQL/MQTT 写权限；入 inbox → schema/身份/范围/幂等校验 → 人工复核/规则处理 → HSF 告警/工单。接口与 inbox DDL 尚未批准/实现 |
| 育种/农机/养殖/ERP 等 | 按项目定义的 versioned REST/webhook 或离线批量 exchange | 各领域系统是各自业务数据的权威源；仅同步双方授权的编码映射、事件摘要或报表，不互建表、不共用 HSF Secret/DB 账号 |

### 12.2 AI/视频结构化事件候选 envelope

仅供架构/需求评审起草，字段最终以 AI 感知子项目合同/数据字典和法务/安全审查为准；媒体对象不得放入 TiDB JSON 或 MQTT 消息体。

```json
{
  "contractVersion": "1.0",
  "eventId": "<source-generated-idempotency-key>",
  "sourceSystem": "<registered-client-id>",
  "eventType": "PestDetectionCreated",
  "occurredAt": "<ISO-8601-with-offset>",
  "countyCode": "<authorized-county>",
  "villageCode": "<authorized-village>",
  "parcelCode": "<HSF-parcel-code>",
  "severity": "<registered-enum>",
  "confidence": 0.0,
  "model": {"name": "<model-id>", "version": "<immutable-version>"},
  "evidence": [{"assetId": "<opaque-authorized-reference>", "sha256": "<digest>", "mediaType": "<approved-type>"}],
  "payload": {}
}
```

Required controls before implementation:

1. **Identity & scope**：each source receives a distinct non-human principal, mTLS/OAuth2 client credentials or an approved equivalent, and explicit county/village/parcel scopes; `sourceSystem` in the body is not trusted as identity.
2. **Validation & idempotency**：validate schema version, enumerations, timestamps/time zone, units, coordinate system, field lengths, reference existence and allowed scope; unique `(source_principal,event_id)`; replay-safe response; reject unknown/expired credentials.
3. **Evidence & privacy**：media stays in a separately authorized object store controlled by the owning project; HSF persists only opaque asset references, hashes and policy/retention metadata; prohibit direct personal/video location disclosure outside purpose and authorized scope.
4. **Review & safety**：low-confidence/novel events enter a review queue; a detector event does not automatically issue a pump, pesticide, or machinery command. Each acceptance/rejection/override is auditable.
5. **Reliability & governance**：bounded body/size/rate, timeout, retry and dead-letter/replay plan; contract versioning and deprecation policy; conformance test vectors; upstream/downstream owner and incident contact; interface SLO and availability/error dashboard.
6. **Storage/operations**：select approved object storage, encryption/key ownership, retention/deletion and backup policy before media ingestion; size and quota model before enabling production. No media-storage service is currently deployed for this purpose.

**Machine-readable form of this contract (2026-11-30)**: the envelope above is now expressed as
`hsf-ias/services/common/hsf_common/contracts/partner_event_v1.0.schema.json`
(JSON Schema Draft 2020-12, `additionalProperties:false`, `x-maxDepth:4`, `x-disallowedKeys`
carrying control-intent and media-body keys, `x-contract: {status:"target-candidate",
notPublished:true, maxBodyBytes:32768, sensorCodePrefix:"PE-", projectionTarget:
"hsf_biz.alert_record uk_rule_reading", trigTimeZone:"local-naive(A-04-3, 容器 TZ=Asia/Shanghai)"`；
该口径与 iot 写入侧 `repo._naive()` 一致——投影不得写 UTC-naive，否则同表混编 8 小时并使去重窗失效）and is enforced by
`hsf_common/partner_event.py` + 62 conformance vectors (`services/common/tests/
test_partner_event_contract.py`, 68 passed / 0 skipped). Mapping of the six controls:
(2)(3)(5) are validated in code today; (1) identity/scope provisioning, (4) the human review queue,
and (6) object storage remain **not implemented** — an ingress that bypasses this validator is out of
contract. The validator is a pure function layer and is **not wired to any endpoint**; publishing an
ingress route requires its own ADR. See `docs/27` §6 for the acceptance kit and `docs/06` §12.2 WP-6.

### 12.3 Independent-domain onboarding checklist

> 第八轮起本节 envelope 的错误码与阈值也有可执行自证：`bash scripts/ci.sh partner` 用 AST 双向核对`hsf_common/partner_event.py::ERROR_CODES` 与源码可达集合（现测 published=reachable=58，删除了两个无 raise 站点的死码 `E_TYPE_evidence`/`E_LEN_parcelCode`），并把生效阈值与`contract_manifest()` 的 17 个键做成基线指纹 `contracts/partner_event_v1.0.baseline.json`（`df647b45944e845a…`）；放宽任一上限都必须显式 `conformance.py fingerprint --update` 并随评审走。伙伴侧无需 pytest，`python scripts/conformance.py check <样本目录>` 即可离线自证（不建端点、不写库、不开 topic）。仍不改变 §12.2「Required controls」六项与 `docs/06` §12.5 release gate。
> 第九轮补正：该 `check` 在第八轮**从未被执行过**，首次调用即抛 `UnboundLocalError`（现场 `hsf-ias/logs/check_before_fix.txt`）。
> 第十轮补正：命令面同样需要自证——`check <文件> --principal` 漏填写值曾直接抛 `IndexError`（修前现场
> `hsf-ias/logs/clitest_2.txt`）。工具新增 `clitest`（第七种模式）：用 AST 实读 `main()` 已实现模式与广告清单
> `USAGE_MODES` 双向对账，并把每个广告模式实跑一遍断言退出码与结论行；`ci.sh partner` 因此扩为五命令
> `fingerprint + selftest + clitest + samples + verify`（第十轮现测 `clitest=PASS cases=18 violations=0 modes=7/7`；
> 第十一轮补 `--help` 断言后为 `cases=19`；第十三轮把空扫描面、非法位置参数与语料落点钉成断言后为 `cases=26`（见 `docs/25` §17.16、ADR-HSF-040）。
> 见 `docs/25` §17.13、ADR-HSF-038 决策 10、`docs/28` AB-24。
> 第十一轮补正：**文档里写过的命令也是发布面**。本节曾出现三类真漂移——`--help` 被引用但从未实现、已发布的
> `manifest`/`fingerprint`/`check` 模式没有一条可复制的完整调用、`supply_chain` 的 `STRICT=1` 被写成命令行
> `--strict`。新增 `scripts/doc_surface.py`（三种判定 `E_DOC_MODE_UNKNOWN`/`E_DOC_FLAG_UNKNOWN`/
> `E_MODE_UNDOCUMENTED`，命令面一律从工具自身读取，本工具自身也在被核对名单内）并挂进 `ci.sh static`；
> 现测 `selftest cases=18` + `check cases=22 violations=0 files=55`。
> 见 `docs/25` §17.14、ADR-HSF-038 决策 11、`docs/28` AB-25。
> 第十二轮补正：**REST 面同样是契约面**，且第七轮登记的 G-17"③ `rs`/`uplink` 的 REST 面"缺口落成可执行门禁。
> 首轮（台账为空）即 `violations=6`——§7.1 的 6 号端点被 5 处文档写过而代码从未注册（三份文档对它的交付阶段口径互相
> 矛盾，已登记 R-37），另有一条 sim 已注册的兼容别名从未在任何 `docs/**` 公开过。新增
> `scripts/rest_contract_check.py`（AST 实读路由、逐段通配匹配、不 import 服务，八条判定见 ADR-HSF-039 与 ADR-HSF-040）挂进
> `contract` 段（该段现为三命令）；例外只能写进带 `reason` + `ref` 的台账，而台账本身被审。
> 第十二轮现测 `selftest cases=13`；第十三轮补两条空面判定后为 `selftest cases=15`，现测 `check routes=33 doc_pairs=30 ledger=1 files=60 violations=0`——`violations=0` 只在扫描面非空时才等于通过，这条 `check` 因此同时证明路由端与文档端都确实读到了东西。
> 本文件 §7.1 端点表从此也是被机器核对的对象。**仍未闭合**：REST 的参数/响应形状/鉴权/错误码、网关 supergraph 组合与真实客户端查询回归（G-17 剩余）；MQTT 主题面已在第十四轮由 `hsf-ias/scripts/mqtt_topic_check.py` 纳入 `contract` 段（ADR-HSF-041，见 `docs/07` §2.1.1），但该门禁是离线文本对账，真机匹配语义与 QoS/retain 属 **G-20**；空面判定只抓「全空」，「扫到 1 条本该 40 条」的残面上界需运行时 OpenAPI/supergraph 对账（**G-19**）。
> 网关 supergraph 组合（G-17 剩余）；空面判定只抓「全空」，「扫到 1 条本该 40 条」的残面上界需运行时 OpenAPI/supergraph 对账（G-19）。见 `docs/25` §17.15、**ADR-HSF-039**、`docs/28` AB-26、`docs/27` CTR-10/R-37。
> 现工具为**七模式**（`manifest | fingerprint [--update] | selftest | clitest | samples [目录] | verify [目录] | check <路径>...`；第九轮为六模式，第十轮插入 `clitest`），
> `ci.sh partner` 扩为 `fingerprint + selftest + samples + verify` 四命令（第十轮再插入 `clitest` 成五命令，见下一段）：`samples` 现场生成 55 份语料与逐条预期
> （生成物落 gitignore 的 `logs/conformance/samples/`，不入版本控制），`verify` 整批跑 `check` 并比对每个判定
> （现测 `cases=56 violations=0 accepted=1 duplicates=1 rejected=53`），使"伙伴入口可用"成为门禁事实而非文档承诺。
> 详见 `docs/25` §17.12、ADR-HSF-038 决策 9、`docs/28` AB-23。
> 伙伴侧完整入口（每个模式都有一条可复制执行的命令，由 `scripts/doc_surface.py` 机器核对）：
>
> ```
> python scripts/conformance.py manifest                          # 契约自述，供客户端离线 diff
> python scripts/conformance.py fingerprint                       # 生效契约 vs 已提交基线（评审通过后才 --update）
> python scripts/conformance.py selftest                          # 66 条变异自证（判定面）
> python scripts/conformance.py clitest                           # 19 条命令面自证（模式/退出码/结论行）
> python scripts/conformance.py samples logs/conformance/samples  # 现场生成 55 份语料 + 逐条预期
> python scripts/conformance.py verify logs/conformance/samples   # 整批跑 check 并比对预期
> python scripts/conformance.py check <样本目录> [--principal p.json] [--spec s.json]
> python scripts/conformance.py --help                            # 打印与 USAGE 同源的用法（exit=0）
> ```

Each proposed project—AI/video perception, breeding/genomics, farm machinery, livestock/aquaculture, e-commerce/ERP—must arrive with its own charter and named business/data owner, users and value metrics, legal/data rights, operating model, architecture/context boundary, threat/privacy review, capacity and budget, integration contract, failure ownership, support/on-call, migration/rollback and acceptance plan. The HSF architecture review decides only the **shared interface and non-functional boundary**, not the external product's domain workflow.

Acceptance for an integration is not “HTTP 200”: require positive/negative authorization tests, cross-scope denial, schema/version compatibility, duplicate/replay handling, event provenance, load/rate-limit results, outage/recovery behavior, audit trail, data deletion/retention proof, end-to-end business-user sign-off and production runbook. Until then, the API/event envelope above remains a **target contract**, not a supported feature.
