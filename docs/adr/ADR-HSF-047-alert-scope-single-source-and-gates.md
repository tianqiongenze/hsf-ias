# ADR-HSF-047：告警范围谓词单一来源（AB-35）、出站守卫（AB-39）、超图组合门禁（AB-37）、扫描面与写入口自证（AB-36/AB-38）、凭据扫描形状扩面（AB-40）

| | |
|---|---|
| 状态 | Proposed（2026-12-12~13 第二十轮落地；待 owner 批准后转 Accepted） |
| 关联 | docs/05 §2.4/§7.1（告警行与端点权限列）、docs/07 §4.5（notify 读取模型）、docs/28 AB-35~AB-40、G-02/G-08/G-10/G-17/G-19/G-21、R-33（轮换清单修订为 4 处落点）、**R-38（新登记，见下）**、ADR-HSF-035/036/038/039/040/041/042/044/045/046 |
| 落地物 | `hsf-ias/services/common/hsf_common/alert_scope.py`（新）、`hsf_common/outbound.py`（新）、`hsf_common/scope.py`（重写为纯算法）、`services/sim/app/main.py`+`repo.py`（告警四路由收口）、`services/iot/app/repo.py`（转发）、`services/rs/app/repo.py`（jwt_role 转发，新测试 4 例）、`services/sim/tests/test_alert_scope.py`（新 54 例）、`services/common/tests/test_outbound.py`（新 73 例）、`scripts/supergraph_check.py`+`supergraph_compose.js`（新）、`scripts/static_gate.py`（新 2 条规则 + 写入口台账）、`scripts/supply_chain.py`（扫描面自证 + 命令面 + SAST 扩面）、`scripts/ci.sh`（contract 段 +2 行）、`docs/04`（键 7）、`docs/05`（端点权限列补正）、`docs/28`（AB-35~AB-40 + G 行修订） |

## 1. 背景（本轮动机）

第二十轮为"文章⑥功能对照"做取证时，按 `docs/05` §2.4 的 `alerts（sim REST）` 行逐服务核对实现，
发现 sim 的四条告警读路由**从未实现过**该行——`require_login` 之后村范围完全取决于调用方自报的
`villageCode`。同一张 `alert_record` 在 iot REST 那一侧是按范围过滤的（44 例矩阵测试钉着），
在 sim 这一侧一行过滤代码都没有。这是 docs/28 建表之后漏出去的真实越权（登记 **AB-35**）。

追根是结构性问题：**同一条规则（角色 → 村集谓词）要求写两遍**——iot 一份、sim 一份。iot 写了，
sim 没写，没有任何门禁看得见"该写而没写"。ADR-HSF-035 把"角色怎么取"收敛进 `hsf_common.scope.py`，
但"角色 → 谓词"的映射当时刻意留在各子图（land/facility 里 keeper/coop 宽度不可比较）。告警域是
例外：iot 与 sim 读同一张表的同一列，规则一字不差——例外就该只有一份。

同轮把此前"代码域可自证、但从未被证明会红"的四件事写成判定（AB-36~AB-39），并给凭据扫描做
形状扩面（AB-40）。全部属于**收紧边界与加固门禁**，未放宽任何 ACL/NetworkPolicy/阈值/契约常量。

## 2. 决策

1. **AB-35（告警范围谓词单一来源）**：算法、查表 SQL 与进程内缓存从 iot 的 repo 上移到
   `hsf_common/alert_scope.py`（带 IO 的姊妹模块；纯算法的 `jwt_role` 留在 `scope.py`——后者被
   单测钉死 import 面只许 `__future__`）。iot 的 repo 只留转发属性（不是 `def`）；sim 的四条告警
   读路由统一 `_alert_scope(user)`，`repo.alerts_list/statistics` 的 `scope` 是**必填参数**（漏传
   在调用点抛 TypeError，不静默查全县）。入参 `villageCode` 只能与范围取**交集**；越权查询返回
   空集（§2.4 越权行：查询→空集，不是 403）。统计缓存键 7 增补范围摘要（SM3 前 16 位；admin
   键逐字不变）。静态门禁新增「子图自带告警范围谓词」「告警范围谓词来源缺失」两条判定。
   修复前红原件：sim 的 main/repo 换回 HEAD → 41 例翻红（`logs/ab35_red_r20.txt`）。
2. **AB-39（出站守卫）**：全仓唯一的服务端出站取数（气象适配器）统一经 `hsf_common/outbound.py`：
   仅 http/https、禁 userinfo、主机解析出的全部地址必须全球可路由、连接固定到已校验地址（SNI 与
   证书校验仍用主机名）、不跟随重定向、响应体 ≤1 MiB。守卫拒绝抛 `OutboundError`；`et0` 对守卫
   拒绝 fail-closed（抛 `RuntimeError`，不回退桩值、不入缓存）。网络层半边（egress 白名单）仍未
   闭合（G-02）。
3. **AB-37（超图组合门禁）**：G-17 ① 的离线半边闭合——`scripts/supergraph_check.py check` 用网关
   自带的同版 `@apollo/composition` 组合五个真实子图 SDL（由服务 `_service { sdl }` 同一函数打印），
   拼不出即 `exit=1`；网关清单漂移 → `E_SUPERGRAPH_SET_DRIFT`；node/组合库不在 → SKIP 而非 PASS
   （STRICT=1 视为失败）；组合器自身出错必须打印 `E_SUPERGRAPH_COMPOSER`。接进 `ci.sh contract`。
4. **AB-36（扫描面自证）/ AB-38（写入口台账）**：`supply_chain.sast` 的 0 文件 / 读不出 / 受管
   漏扫三类各产生 high 级发现（git 不可用记 SKIP）；SBOM 空清单 FAIL。`static_gate` 以全仓 AST
   实扫与 `WRITE_ENTRY_FILES`（9 个文件）双向对账。G-21 收口：`supply_chain.py` 补齐
   `USAGE_MODES`+`ARG_SPEC`；`samples/verify` 默认语料目录裁定为**保留**（证据目录下 `samples/`，
   clitest 钉界与目录名本身）。
5. **AB-40（凭据扫描形状扩面）**：secret 规则从"赋值语句形"扩到"行内键名形"——反证当轮即命中
   两个性能脚本里从未被看见的演示口令字面量。全部进分诊台账（perf 两文件 accepted-risk +
   ownerReview），**R-33 轮换清单从 1 处修订为 4 处落点**（iam 种子 / `perf/locustfile.py` ×2 /
   `perf/stress.js` / iam DDL 注释引用）。
6. **rs 的 jwt_role 顺序依赖拆除**：`services/rs/app/repo.py` 曾写 `roles[0]`（按令牌数组顺序取
   首角色，ADR-HSF-035 修过的同型缺陷，docstring 却声称"对齐 iot 语义"）。改转发
   `hsf_common.scope.jwt_role`（FACILITY_PRIORITY 口径），新测试 `rs/tests/test_role_resolution.py`
   4 例。rs 的查询端点目前不按角色过滤（三期"登录态"口径，docs/08 §2.4），故本修正在当下零行为
   变化，只是拆雷。
7. **AB-41（同轮独立复核发现）**：rs GraphQL 子图的 GraphQLRouter 漏挂
   `context_getter=gql_context`（四个 sibling 子图都挂了）且 `rsVigor`/`rsVigorLatest` 未调
   `require_user`——两顶层字段**匿名可达**（docs/23 §5.1 的验收 curl 本身就不带 Authorization）。
   处置：router 挂共享上下文 + resolver 补登录态（docs/08 §2.4"登录态"口径对齐）；
   `rs/tests/test_graphql_auth.py` 4 例钉住。同批登记 **R-39**：rs REST/GraphQL 与 uplink
   `GET /tasks*` 的村范围口径未定义（§2.4 无 rs/uplink 行），是否收紧属契约变更待 owner 裁定。

## 3. 明确未做（不得推断为已满足）

- **R-38（新登记）**：sim 端点 2/3（`/sim/sensors`、`/sim/latest`）的契约权限仍是"登录"（05 §7.1
  端点 2/3 原文，§2.4 没有 sensors/latest 行），而 iot 二期的 `GET /devices` 读同一张
  `hsf_biz.sensor` 却按范围过滤。是否收紧属**契约变更**，须 owner 裁定；裁定前不得把端点 2/3
  当作"已按范围收口"引用。本轮刻意不顺手收口——扩权限面变更必须显式裁定，不是门禁能替作者修平的。
- REST 端点的**鉴权/范围口径机器检查**不存在（AB-35 即由此漏出）：`rest_contract_check` 只核
  端点存在性与动词。落法候选（读文档权限列 + AST 读路由实现）需另立门禁，本轮未做。
- 证据 URL 的解析校验（无服务端取数路径可做）与出网隔离（需集群窗口）：G-02 剩余半边。
- G-17 ① 的运行时半边（网关实际加载的超图 = 离线组合产物）与 ②（真实客户端查询回归）原样未闭合。
- `hsf/cmd` 下行、真实设备接入（G-09/R-19）、镜像 scan/sign（G-22/R-34/R-35）等外部输入项不变。

## 4. 影响

- sim 告警四条读路由对村/乡账号**收紧**（不传村码时由"全县"变为"本范围"）；admin 的调用形状、
  响应结构、缓存键逐字不变；E2E 用例 21（`GET /sim/alerts?state=OPEN`，admin 账号）零改动。
- 端点 5 与两条别名的权限列由"登录"补正为"登录（范围 §2.4 告警行）"——它们读同一张表，
  只收端点 4 等于没收。
- `docs/04` 键 7 的 `{scope}` 段定义扩展（admin 键不变）；`docs/05` §7.1 增补第二十轮补正段；
  `docs/28` AB-35~AB-40 与 G-02/G-08/G-10/G-17/G-19/G-21 行修订。
- 伙伴契约指纹 `df647b45…` 不变；`hsf/cmd` ACL、NetworkPolicy、探针、限流、阈值全部不变。
