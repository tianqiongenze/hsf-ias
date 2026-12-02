# ADR-HSF-037：SDL 即契约——以门禁强制"已发布文档 ↔ 子图实际 schema"一致

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 登记，待平台 owner / 接口 owner 认可；未部署） |
| 日期 | 2026-11-30 |
| 关联 | `docs/05` 卷首冻结声明（"本文 SDL 即线上契约"，A-05-3）、§3.1（`auditLogs`）、§2.2（分页口径）、§6.2（工单状态机）；`docs/25` §17.10（第七轮）；`docs/27` §6（契约一致性工具包，本件为第五件）、§1 CTR 行；`docs/28` AB-21、G-17；ADR-HSF-036（同轮，输入边界收敛）；ADR-HSF-035（同类"规则单一来源"先例）；ADR-HSF-034（self-proving gate 范式） |

## 背景

`docs/05` 卷首冻结声明自 v1.0 起就写着"**本文 SDL 是接口唯一事实源（SDD）**……**本文 SDL 即线上契约**（A-05-3）"。
但仓库此前**没有任何机制**保证文档里的 ```graphql 块与代码实际打印的 SDL 同步：`docs/27` §6 的"契约一致性工具包"
四件——机器可读契约（`contracts/partner_event_v1.0.schema.json`）、一致性向量（`test_partner_event_contract.py`）、
供应链出证（`supply_chain.py selftest`）、威胁模型对齐（`docs/28` TB-1/AB/G 清单）——分别管伙伴事件形状、事件校验、
依赖与镜像证明、威胁面，**没有一件比较 GraphQL 形状**。第七轮把这条冻结声明落成可执行门禁后，命中**三类真实漂移**：

| 漂移 | 文档声明 | 代码实际 | 按文档写客户端的后果 |
|---|---|---|---|
| `iam Query.auditLogs(userId:)` | `ID` | `String` | 传 `userId: 42`（裸整数字面量）被 GraphQL 校验直接拒绝，报 `Variable '$userId' of type 'Int!' used in position expecting type 'String'`——不是"宽松一点"而是硬失败 |
| `iam AuditLog.userId`（返回字段） | `ID` | `String` | 与 `party(id:)` 的键空间在类型层断裂：同一值在两个字段上类型不同，客户端类型生成（codegen）产出两份不兼容的模型 |
| `land/project/facility/iam` 12 处 `page/size` 可空性 + `facility Workorder.reporter` | `Int! = 1` / `Party!` | 文档写 `Int` / `Party` | 可空性与实际不符：`page: Int` 允许显式传 `null`，实现按非空处理，属文档过度承诺；`reporter` 有 `hsf_biz.workorder.reporter_id NOT NULL`（`04` 号 §4.2）与无条件解析器支撑 |

判定为**互操作缺陷**而非文风问题：前两处代码改判（`String → ID`，见下"决策 3"），第三处文档改判（`Int → Int!`、
`Party → Party!`）。

**一条必须留下来的过程事实**：`AuditLog.userId` 并不在首次盘点的 13 条命中里——首次运行时解析器还不认单行
`type X { … }` 写法，实体字段整面漏读（`fields=32`）。补上 `expand_inline` 后该漂移才进入比较面。
门禁自身的漏检方向是"少比较"而非"误报"，因此本 ADR 的每条命中路径都单独留了注入取证（见"验证"表 4 条 red 行），
避免"绿色 = 扫描器工作正常"的错误推断。

## 决策

1. **新增门禁 `hsf-ias/scripts/sdl_contract_check.py`**，退出码 0=一致、1=有漂移，接入 `scripts/ci.sh`
   （新 `contract` 模式，并纳入默认 `all`）与 `ci/pipeline.yaml`（`unit` 与 `supply-chain` 之间的 `contract` stage）。
   比较对象固定为 `docs/05` 的"## N. <svc> 子图"段内第一个 ```graphql 围栏 ↔ 该子图 `schema.as_str()`。
2. **比较口径有意不对称，三条都写进脚本 docstring 以免被当成漏检**：
   - `Query`/`Mutation` 根字段：**双向穷尽**（文档声明未实现 = 漂移；代码发布未声明 = 契约未评审，也是漂移）。
     联邦注入的 `_entities`/`_service` 计入 `federation_internals` 但不参与评审。
   - 其余 `type`（实体/分页载荷）：**只校验文档声明过的字段**——文档对实体是节选视图（省略 `@requires`/`@external`
     说明列与内部字段），对实体做穷尽会把"文档没抄全"误报成漂移。
   - `enum`/`input`：**双向穷尽**（第七轮补做）。客户端要 switch 取值、要按字段名构造入参，节选视图无意义。
   - **可空性参与比较，默认值不参与**：strawberry 对带默认值入参打印为 `Int! = 1`，文档写 `Int` 即为漂移；
     但 `= 1` 本身不比（文档另有用例语义说明）。
3. **两处 `String → ID` 以代码改判落地**（不是文档改判）：`userId` 与 `party.id` 是同一键空间，`ID` 标量同时接受
   `42` 与 `"42"`，因此改判严格放宽入参、不破坏任何既有客户端；`repo.audit_page()` 内部本就 `int(user_id)`。
   全仓 `grep` 复核另一处消费方 `perf/locustfile.py:111` 不传该参数，无连带改动。
4. **每个子图在独立子进程打印 schema**（`CHILD` 常量）：各服务模块名同为 `app.schema`，同进程导入会互相污染。
   子进程环境强制 `PYTHONIOENCODING=utf-8`——子图 SDL 含中文描述，Windows 默认 cp936 会让父进程按 utf-8 解码崩溃
   （该崩溃曾在还原文档之前发生，见"被否决的替代方案"下方的事故记录）。
5. **文档缺失即 fail-closed**：`SUBGRAPHS` 里登记但文档找不到对应围栏 → 直接 `SystemExit`，不允许"没有可比对象"
   被统计成通过。这条沿用 ADR-HSF-034 的 self-proving 原则：**0 findings 不能等于"扫描器坏了"**。

## 被否决的替代方案

- **A. 以代码为唯一源，自动从子图生成文档 SDL 块**。否决：`docs/05` 的 SDL 块承载中文描述、编码规则行注释
  （`code: String! # F+6位…`）与 §11 映射示例的评审上下文，评审是以文档为对象进行的；自动生成会把评审语义冲掉，
  并把"契约变更"降级成"代码副产物"。
- **B. 用 `rover subgraph check` / Apollo graph check**。否决：需要 Graph API key 与云端 graph-id，而 CI runner 与
  平台尚未指派（`docs/25` R-35）；把契约判定外包给托管服务后，本地无法复现门禁结果，违反 `ci/pipeline.yaml`
  的 provider-neutral 前提。
- **C. 只比较根字段**。否决：`enum` 取值集合与 `input` 字段恰是接入方的构造面，漏检方向危害更大；实测该面干净
  （4 个枚举 + 3 个 input、37 个成员零漂移），成本低，故纳入。
- **D. 对实体类型也做穷尽比较**。否决：见决策 2 第二条，会产生大量"文档没抄全"的噪声，噪声会让人关掉门禁。
- **E. 在 `static_gate.py` 里加一条文本规则**。否决：静态门禁是单文件正则面，无法打印 schema，也不该为它引入
  子进程编排。

## 后果

**收益**：`docs/05` 卷首的"本文 SDL 即线上契约"从冻结声明变成 `ci.sh all` 的一个退出码；契约变更必须同时改代码与文档才能过门禁，
等价于把"接口评审"变成合并前置条件。

**代价与已知限制（如实登记）**：

- 比较器是**受限的 SDL 文本解析器**，不是完整 GraphQL parser：多行参数列表、跨行嵌套类型可能读不到；
  `scalar`（含 `_Any`）不在比较面。漏读方向是"少比较"而非"误报"，且已用注入法证明三条命中路径真实有效。
- `docs/05` 的围栏切分依赖"段内第一个 ```graphql 围栏"约定；若有人在子图段落里先插别的 graphql 示例块，
  会比较错对象（`doc_blocks` 的 docstring 记录了为何不能用"标题 zip 围栏"）。
- 新增子图需同步登记 `SUBGRAPHS` 与文档段落，否则 fail-closed 报错。
- 本门禁只覆盖 4 个 GraphQL 子图的**形状**，不覆盖网关侧 supergraph 组合、不覆盖 REST/MQTT 面：
  登记为 `docs/28` **G-17**，需网关窗口或 `rover` 类离线 supergraph 校验补做（属外部输入依赖，不由本件宣称完成）。

## 验证（第七轮真实输出，均为工作区执行，未部署）

| 步骤 | 命令 | 结果 |
|---|---|---|
| 首次盘点（发现漂移） | `python scripts/sdl_contract_check.py` | `exit=1 drift=13 fields=32`（`hsf-ias/logs/sdl_r7_red.txt`）：`auditLogs(userId)` 1 条 + `page/size` 可空性 12 条 |
| 解析器自身缺陷 | 同上 | `drift=30 fields=0`（`sdl_r7_c.txt`）——单行 `type X { … }` 未展开 + `tname not in code_f` 误用；`sdl_r7_b.txt` 为同轮的 `too many values to unpack` 崩溃 |
| 注释/描述噪声 | 同上 | `drift=9`（`sdl_r7_d.txt`）→ `drift=3`（`sdl_r7_e.txt`）：`#` 行注释与后置描述串（`areaMu: Float "亩"`）剥离后剩 `areaMu`/`createdAt` 两条描述串残留 + `Workorder.reporter` 真漂移 |
| 修复后（根字段/实体面） | 同上 | `exit=0 SDL-CONTRACT OK subgraphs=4 fields=140 drift=0 federation_internals=8`（`sdl_r7_f.txt`、`sdl_r7_drift.txt` GREEN 段） |
| 文档侧注入 ①（`Party!`→`Party`） | 同上 | `DRIFT \| facility.Workorder.reporter 文档=Party 代码=Party!`（`sdl_r7_drift.txt` RED-A 段） |
| 根字段穷尽性注入 ② | 同上 | 双向各命中一条（`Query.me 代码已发布但文档未声明` / `Query.meX 文档声明但代码未实现`，`drift=2 fields=141`，`sdl_r7_drift.txt` RED-B 段） |
| 实体返回类型注入（补漏检面） | 仅把 `AuditLog.userId` 退回 `str` 后跑门禁 | `rc=1 drift=1`：`iam.AuditLog.userId 返回类型 文档=ID 代码=String`（`sdl_r7_entity_red.txt`），还原后 `RESTORED_EXACT=True` |
| `ID` 改判的测试回归钉 | 把两处 `strawberry.ID` 退回 `str` 后跑 `pytest tests/test_audit_access.py` | `rc=1`，54 例中 51 例失败于 `Variable '$userId' of type 'ID' used in position expecting type 'String'`（`sdl_r7_userid_red.txt`）；还原后 `restored=True` |
| `enum`/`input` 面的红-绿 | 向 `docs/05` 注入"多一个枚举值 + 漏一个 input 字段 + 字段类型/可空性漂移" | `rc=1 drift=3 enum_input_members=38`（`sdl_r7_enum_red.txt`），三条分别命中"文档声明但代码未实现""代码已发布但文档未声明""字段类型 文档=String! 代码=Int"；还原后 `RESTORED_EXACT=True` |
| 带默认值的假漂移修正 | 同上 | 首轮 9 条"文档声明但代码未实现"实为 `holderId: ID = null` 的 `=` 截断类型组所致；剥默认值后 `drift=0 enum_input_members=37`（`sdl_r7_enum.txt`） |
| 全量回归 | `PYTHON=../.venv-hsf/Scripts/python.exe bash scripts/ci.sh all` | `exit=0`；`static SUMMARY violations=0 files=220`；**858 passed**（common 274 / iam 69 / land 32 / project 106 / facility 71 / sim 40 / iot 179 / ratelimit 25 / rs 37 / uplink 25）；`contract` 段静默通过；`supply` selftest PASS、sast WARN(2 分诊) blocking 0（`hsf-ias/logs/ci_r7.txt`） |
| 发布窗口口径 | `STRICT=1 python scripts/supply_chain.py all` | `exit=1`（image/sign 在 STRICT 下阻塞，符合预期，见 R-34；`hsf-ias/logs/supply_r7_strict.txt`） |

> 证据文件位置说明：`hsf-ias/logs/` 被 `hsf-ias/.gitignore` 排除，故本轮结论的关键数字已逐条抄录在上表，
> 原始输出仅在本地工作区；把门禁证据持久化到可追踪产物存储属平台 owner 决策（R-34/R-35 同一缺口），本件不代为认定。

`iam` 套件新增 2 例：`test_user_id_accepts_string_and_int_literals["42"/42]` 钉住"`String → ID` 只放宽入参、
两种字面量都归一到同一个整型绑定值"，使决策 3 成为可回归的断言而不是口头承诺。

**未做**：未部署、未提交、未改任何 ACL/NetworkPolicy/k6 阈值；`hsf/cmd` 仍关闭，`ACTUATION_ACCEPTED` 仍为 `False`；
网关 supergraph 组合验证见 G-17。
