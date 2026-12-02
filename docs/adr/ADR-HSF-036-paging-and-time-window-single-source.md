# ADR-HSF-036：分页与时间窗输入的边界钳制收敛为单一来源，负值与非日期不得进入 SQL

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 登记，待平台/安全 owner 认可；未部署） |
| 日期 | 2026-11-30 |
| 关联 | `docs/05` §2.2（分页与深页口径）、§3.2（审计查询面）；`docs/03` §5.7（FR-704 审计）；`docs/28` §6 G-10（已闭合的 iam 审计查询面）/G-16（并发大页可用性，新登记）；`docs/25` §17.9；ADR-HSF-035（同类"规则单一来源"先例）；ADR-HSF-026（网关查询护栏） |

## 背景

第六轮盘点时的三种并存形态（行号为收敛后调用点，`grep -n clamp_page` 复核）：

| 修复前形态 | 现调用点 | 修复前后果 |
|---|---|---|
| 只钳上界 `min(size, 100)` | `services/iam/app/schema.py:156,:171`、`services/land/app/schema.py:155`、`services/project/app/schema.py:160`、`services/facility/app/schema.py:96,:269,:281` | `?size=-3` 原样传到 `LIMIT %s`，`page=2` 时 `OFFSET` 亦为负 → MySQL/TiDB 1064 语法错误（未处理异常，非 VALIDATION 契约码） |
| 完全不钳 | `services/rs/app/repo.py:163 alerts_list`、`services/uplink/app/repo.py:67 tasks_list` | `?size=100000000` → `LIMIT 100000000` 全表拉取（登录即可触发，零成本可用性攻击）；`?page=0` → 负 OFFSET 同上 |
| 上下界都钳 `min(max(size,1),100)` | `services/iot/app/repo.py:672 _page`、`services/sim/app/main.py:75 _page` | 正确形态，但仍是两份本地副本 |

同期在把 `auditLogs` 查询面写成可执行矩阵时发现第二个边界缺陷：`services/iam/app/repo.py::_to_dt()`
只做**形状**检查（截 19 位后逐位比对 `-`/`:`/空格），因此

- `aaaa-bb-cc dd:ee:ff`、`2026-99-99T99:99:99` 通过校验，错误推迟到 DB 层变成未处理异常而非 `VALIDATION`；
- 尾部附加内容被静默截断丢弃（`2026-11-07T15:04:05+08:00' OR 1=1 --` 以"成功"返回）；
- 非 `+08:00` 的偏移量被当作本地时间原样使用，查询窗口最多错位 14 小时——审计取证时序不可信。

发现方式与 ADR-HSF-035 相同：把契约口径写成断言，失败用例即缺陷证据（本轮红→绿留痕见 `docs/25` §17.9）。

## 决策

1. 新增 `services/common/hsf_common/paging.py::clamp_page(page, size, max_size=DEFAULT_MAX_SIZE)`
   作为**唯一**的分页边界换算：`page ≥ 1`、`size ∈ [MIN_SIZE, max_size]`，越界静默取边界值（沿用 §2.2 口径，不新增错误码）。
2. 上限值仍由各端点显式传入：顶层列表 100、facility 嵌套工单列表 50。两种口径**不合并**为一个常量。
3. 钳制位置在服务的入口层（子图 `schema.py` / REST `main.py`），仓储层消费已钳制的值；
   `rs`/`uplink` 的钳制放在其列表函数内（该函数同时构造响应体，回显的 `page`/`size` 必须是钳制后的值）。
4. `services/iam/app/repo.py::_to_dt()` 改为"正则定形 + `strptime` 复核真实日期 + 偏移量归一到库内 +08:00"：
   形状不符或日期不存在（月 99、2 月 30）→ `VALIDATION`；带 `Z`/`±HH:MM` 的输入按 UTC 换算后落库比较；
   无偏移量的裸时间保持既有语义（原样比较），**不放宽也不收紧一期已交付的调用方行为**。
5. 静态门禁新增 `check_paging_single_source`（`scripts/static_gate.py`）：
   ① `paging.py` 必存在且含 `clamp_page`/`MIN_SIZE`/`DEFAULT_MAX_SIZE`；
   ② `services/*/app` 出现 `min(size` 或 `min(max(size` 即违规（只钳上界 / 本地副本）；
   ③ 构造 `OFFSET %s` 的服务必须 `import hsf_common.paging.clamp_page`（只认真实 import 语句，
   否则"调用点写了名字但没导入"的 NameError 会骗过规则——本轮实现时真实踩到，见 §17.9）。

## 安全含义（必须一并评审）

- 可用性：`size` 无上限的读面（rs `/alerts`、uplink `/tasks`）此前是**登录即可**触发的全表拉取，
  钳制后与其余列表同档（≤100 行/页）。这属于收紧，不新增任何可达性。
- 错误语义：负数入参从"未处理异常（可能 500 并泄漏驱动栈信息）"变为"边界值 + HTTP 200"，
  与 §2.2 的静默钳制口径一致；不改变鉴权与数据范围判定。
- 审计可信度：`_to_dt` 的偏移量换算修正的是**取证时间窗**，不改写已落库的日志；
  存量查询若曾依赖"裸时间原样比较"仍按原语义工作。
- 本改动**不授予任何新权限**，不改 ACL/NetworkPolicy/k6 阈值，`hsf/cmd` 仍关闭，`ACTUATION_ACCEPTED` 仍为 False。

## 备选方案

- A. 各服务本地把 `min(size, N)` 补成 `min(max(size,1), N)`：改动同样落在 9 处，但规则仍无单一来源，
  下一个新服务大概率再抄错（iot/sim 的正确形态此前就没被抄走）。**未采纳**。
- B. 在 GraphQL 网关层统一钳制：网关只见 supergraph 字段别名，无法按"顶层 100 / 嵌套 50"区分口径，
  且 REST 侧（rs/uplink/sim/iot）不经网关。**未采纳**；网关侧的查询深度/复杂度护栏仍按 ADR-HSF-026 独立生效。
- C. 对越界入参直接返回 `VALIDATION`：会改变已交付前端的既有行为（§2.2 明写"静默取上限"）。**未采纳**。

## 影响与验证

`services/common/hsf_common/paging.py`（新增）、`{iam,land,project,facility}/app/schema.py`、
`{iot}/app/repo.py`、`{sim}/app/main.py`、`{rs,uplink}/app/repo.py`、`scripts/static_gate.py`；
测试新增 `services/common/tests/test_paging.py`、`services/iam/tests/test_audit_access.py`、
`services/{rs,uplink}/tests/test_*_paging.py`，并在 land/project/facility 三个矩阵文件补分页边界用例。
`bash scripts/ci.sh all` → **exit=0，856 passed / 0 skipped，SUMMARY violations=0 files=219**；
`STRICT=1 python scripts/supply_chain.py all` → exit=1（与第五轮同档：sast 待 owner 复核 + sca/image/sign SKIP）。
