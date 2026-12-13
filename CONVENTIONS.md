# gh-platform 工程约定（CONVENTIONS）

> 版本 v1.0（2026-12-13）｜ 对齐 HSF `CONVENTIONS.md` §2 形态，平台侧自主裁定量以【平台】标注。

## §1 命名与端口

- 服务/容器/镜像前缀 `gh-`；库名 `gh_md`（主数据）/`gh_biz`（业务）/`gh_ts`（时序，TimescaleDB）。
- 编码列最小 CHAR(16)（最长 18 位时 CHAR(20)，宁可宽不可窄）；保留字做列名必须反引号。
- 默认端口段 31000~31999（避开 HSF 30085~31214 与常用段）：gh-gw 31090、gh-iam 31091、
  gh-green 31092、gh-video 31093、gh-report 31094、gh-mqtt 31883/31883 TLS、gh-redis 31637。

## §2 凭据与密钥（R-07 同口径）

- 全部凭据 env 注入，**源码/示例/测试零可用凭据字面量**；env 缺失即 fail-closed 抛错，禁止内置回退。
- 数据库连接串无代码缺省 DSN（AB-42 整改口径）；口令不走 argv（进程列表/history 可见）。
- `scripts/gen-secrets.sh` 生成 `k8s/gen/gh-secrets.env`（gitignored）。

## §3 鉴权与数据范围（AB-35/41 教训制度化）

- 权限列与实现**双向机器对账**（`scripts/endpoint_auth_check.py`）：`contracts/endpoint_auth.yaml`
  为真值源，路由实现缺 scope/require_login 即红；未登记路由即红。
- `gh_common/scope.py` 单一来源：五类角色（park_admin/zone_lead/device_admin/safety_inspector/operator）
  优先级表 + `resolve_role/widest_of/jwt_role` 只许在此定义；子图自定义同名函数即红。
- 越权查询返回空集，写操作 403 + 审计 `result=DENIED`；审计全程哈希链（prev_hash）。

## §4 门禁纪律（继承 ADR-040/042/045/046/047）

- 五段 CI（static/unit/contract/partner/supply）；空面必红；参数纪律（未广告模式/参数 exit=2）；
  规则必须配红证明夹具；SKIP≠PASS。
- 文档即契约：`docs/31-接口契约.md` 的 SDL 为线上契约，`sdl_contract_check` 每轮比对；
  离线超图组合 `supergraph_check` 每轮跑（网关同版 @apollo/composition）。
- SAST 扫描面自证（0 文件/读不出/受管漏扫=high 阻塞）；写入口台账机器对账。

## §5 缓存键（gh-redis）

| 键 | TTL | 说明 |
|---|---|---|
| `gh:stat:alerts:{dim}:{scopeTag}:{villageOrPark}` | 300s | 范围摘要入键（AB-35 教训） |
| `gh:md:park:{code}` | 300s | 园区主数据 |
| `gh:iam:org:tree:v{n}` | 600s | 棚体树（多副本删旧键竞态防护同 HSF） |

## §6 错误码（HTTP 映射对齐 docs/05 §2.1）

`UNAUTHENTICATED` 401 / `FORBIDDEN` 403 / `VALIDATION` 400 / `NOT_FOUND` 404 / `INTERNAL` 500 /
`RATE_LIMITED` 429。GraphQL 通道 HTTP 200 + errors[0].extensions.code。

## 【平台】新增约定

- 指标字典表 `gh_md.gh_metric` 为指标全集唯一来源（ADR-048 方案 A：隔离不汇入 HSF）；
  扩指标 = INSERT 字典行 + 值域复核记录，不改代码。
- 下行 `gh/cmd/#` ACL 恒关直至 HAZOP/ADR/双签/人工审批齐备（受控增量口径）。
- 地图/GIS：不引无资质底图/前端明文密钥；任何底图变更先境内合规审查（HSF 红线继承）。
