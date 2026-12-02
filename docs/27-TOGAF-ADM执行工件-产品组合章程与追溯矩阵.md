# 27 TOGAF ADM 执行工件：产品组合章程、追溯矩阵与契约一致性工具包

> 依据：`docs/02` §13（ADM 映射与架构原则）、`docs/05` §12（集成模式与 onboarding 清单）、
> `docs/06` §12.1/§12.3（追溯字段与八步生命周期）、`docs/25` §14~§16（实测门禁）、
> `ADR-HSF-029`（产品边界，已采纳）。
> 本文件是 **Phase E/F 的交付工件**（机会与解决方案 + 迁移规划）与 **Phase G 的合规证据索引**，
> 不新增运行时代码，不改变任何线上接口/表结构/ACL。
> 证据基线：2026-11-30 **第十六轮**本地工作区 `bash scripts/ci.sh all` exit=0（858 passed / 0 skipped，第十四/十五轮未新增任何用例，只新增门禁断言；
> static `files=228`（第十一轮 224 → 第十二轮 226 → 第十四轮 227 → 第十五轮 228，多出的是 ADR-HSF-041/042；本轮一度因门禁把语料写进工作树涨到 282，加「证据只能落在
> 第十四轮新增 MQTT 主题面门禁 `mqtt_topic_check.py` + `contracts/mqtt_surface.json`（ADR-HSF-041，首红 `violations=10`，TB-3 的假上行 `hsf/data/#` 是该命名空间 **acl: closed**（恒关、未开放）的文档漂移，已就地改回 `hsf/sensor/#`；第十五轮把参数纪律在四个离线门禁之间做成同源规则（ADR-HSF-042，取证矩阵见 §6 第十件）；本轮全部数字以 §1 表与 `docs/25` §17.17/§17.18 的现测为准。
> 证据目录」边界并清理后回到 226，见 §6 第八件），partner 段仍**五命令**，`clitest` 例数 18（第十轮）→
> 19（第十一轮补 `--help` 断言）→ **26**（第十三轮把参数纪律与语料面钉成断言）`cases=26 violations=0 modes=7/7`；
> **static 段文档面门禁** `doc_surface.py selftest`+`check` 现测 `cases=24` / `cases=26 files=59`
> （第十二轮 22/24 例 56 文件 → 第十三轮 57 → 第十五轮补 2 例参数纪律断言）；**contract 段 REST 面门禁** `rest_contract_check.py selftest`+`check`
> 现测 `cases=18` / `routes=33 doc_hits=129 doc_pairs=30 files=62 violations=0`（第十二轮 13 例与 59 文件，
> 第十三轮补两条**对门禁自己**的空面判定，`doc_hits`/`doc_pairs` 未变＝没有新增契约承诺）；
> 注入取证 8/8 变红且两个被改写文件均 `restored=True`，文档面另有管线级红证明（四条假命令 → `static` exit=1），
> REST 面另有管线级红证明（两条假端点 → `violations=2` → 改台账引用 → `violations=3` → 复原 `violations=0`、
> 台账 sha256 前后一致），第十三轮另有**错根红证明**（空仓库根 → REST exit=1 两条 BLIND 判定、SDL exit=2、
> `verify` 缺语料 exit=1）；日志 `hsf-ias/logs/ci_r13_f.txt`（回写后全量）、`logs/gates_solo_r13f.txt`（五段单跑）、`logs/table_audit_r13_glob.txt`/`table_audit_r13_glob2.txt`（取证脚本扩面前后）、`logs/gate_blind_matrix.txt`、
> `logs/conformance_clitest_red13.txt`、`logs/rest_blind_green.txt`、`hsf-ias/logs/ci_r12_all.txt`、
> `hsf-ias/logs/rest_redproof_r12.txt`、`logs/doc_surface_redproof.txt`、`logs/redproof_r10.txt`；
> 第九轮四命令原文见 `docs/25` §17.12.3）。
> 修订：本文件建表时声明"不新增运行时代码"；第四~十三轮按发现回修真实缺陷，已产生受控的运行时代码改动
> （权限谓词与解析规则收敛、分页/时间窗边界收敛、契约清单单一来源化、交付命令崩溃修复、补齐文档承诺的
> `--help` 出口、门禁空面与参数纪律），逐项见 `docs/25` §17.7~§17.16 与 ADR-HSF-035/036/037/038/039/040。

---

## 1. 八步生命周期（docs/06 §12.3）本轮实测状态

| 步骤 | 本轮事实 | 证据 | 状态 |
|---|---|---|---|
| 1 立项/愿景 | ADR-HSF-029 已采纳，边界与不做项成文 | `docs/00` §9、`docs/02` §13.4、`docs/26` | approved |
| 2 需求工程 | WP 表与追溯字段定义存在；外部需求方输入仍缺 | `docs/06` §12.1/§12.2 | in-progress |
| 3 架构与详细设计 | 控制影子层、伙伴事件契约、供应链门禁均有 ADR/契约文件；步骤 2/3 要求的威胁模型与滥用场景已落成 `docs/28`；第七轮把"本文 SDL 即线上契约"落成 ADR-HSF-037 + 可执行门禁 | ADR-030/031/033/034/037、`contracts/partner_event_v1.0.schema.json`、`docs/28` §3/§4 | in-progress（G-01~G-22 未闭合，其中 G-20/G-21/G-22 由第十四/十五/十六轮新增） |
| 4 实现 | 代码 + 单测落地，静态门禁 0 违规；交付后双轴审查修 6 项（含 2 严重）；第二轮修 4 项气象规格问题；第四轮修 1 项数据范围解析缺陷（多角色顺序依赖，ADR-035）；第五轮把该规则收敛进 `hsf_common/scope.py`（四处副本→一处）并修 1 项 iot 越权片段缺陷；第六轮修 2 项输入边界缺陷（rs/uplink 分页完全不钳制 → 全表拉取；审计时间窗只比形状 → 偏移错位 14h），收敛进 `hsf_common/paging.py` + 真实日期校验（ADR-036）；第七轮修 2 处契约类型漂移（`auditLogs.userId`/`AuditLog.userId` `String→ID`）与 13 处文档可空性漂移（ADR-037）；第八轮把契约阈值收敛为单一来源并删 2 个死错误码（ADR-038）；第九轮发现**已交付的伙伴命令 `check` 从未被执行过、带 `UnboundLocalError` 出厂**，改名修复并补 `samples`+`verify` 执行面；第十轮把同一规则推到**命令面**（新增 `clitest`），首轮实跑即抓到 `check <文件> --principal` 漏填写值抛 `IndexError` 出厂、以及新 helper 遮蔽既有 `_run` 两处真实缺陷；第十一轮把同一规则掉头指向**文档**（新增 `doc_surface.py`），首轮 `check` 即抓到 `docs/27` §6 承诺的 `conformance.py --help` **根本没实现**（已补）与 `manifest`/`fingerprint`/`supply_chain sast` 三个已发布模式全仓库无一条可复制调用；第十二轮把同一规则推到**REST 面**（新增 `rest_contract_check.py`，并把 `doc_surface.py` 的被检工具名单从手工白名单改为 `scripts/*.py` 自动发现），首轮空台账 `check` 即抓到 5 处文档写过的 `POST /sim/alerts/{id}/transition` 代码从未注册 + 1 条已注册却无人公开的 `GET /alerts/statistics`（`violations=6`）；第十三轮把同一条纪律推回给**门禁自己**（空面必红、参数不得被静默忽略、证据不得落进扫描面），`clitest` 由 19 例增至 26 例；第十四轮把同一条规则推到**MQTT 主题面**（新增 `hsf-ias/scripts/mqtt_topic_check.py` 与受审契约 `contracts/mqtt_surface.json`，空台账首轮即抓到 `docs/28` TB-3 的假上行与两处同形串误报，`violations=10`），第十五轮把参数纪律在四个离线门禁之间做成同源规则（`arity_error()` 由 `ARG_HINTS` 推导，无参模式多带参数即 exit=2） | static gate `violations=0 files=226`、REST gate `routes=33 doc_pairs=30 violations=0`、`docs/25` §17.4/§17.5/§17.7/§17.8/§17.9/§17.10/§17.11/§17.12/§17.13/§17.14/§17.15/§17.16 | in-progress（未 build/deploy） |
| 5 验证 | 全量 pytest **858 passed / 0 skipped** + 伙伴契约五命令自证（`fingerprint=PASS`、`selftest cases=66`、`clitest cases=26 modes=7/7`、`samples files=55 on_disk=55`、`verify cases=56 accepted=1 duplicates=1 rejected=53`）+ 文档面自证（`doc_surface selftest cases=22`、`check cases=24 files=57 violations=0`）+ REST 面自证（第十三轮补空面判定后 `rest_contract_check selftest cases=15`、`check routes=33 doc_hits=128 doc_pairs=30 ledger=1 files=60 violations=0`）+ **门禁自身自证**（第十三轮：错根、空语料、非法参数三类实测 exit≠0；第十四轮：MQTT 三面任一为空必红 `violations=3`、首红 `violations=10`、哑夹具假绿现场；第十五轮：参数纪律探针 `cases=7 silent_ignore=0` + 摘守卫反证三工具 exit=1）；权限矩阵与角色解析按文件现测 400 条：land 24 + project 95 + facility 64 + iot 44 + common/test_scope 173；iam 审计查询面 54 条；分页边界与深页 66 条；MQTT 主题面自证（现测 `selftest cases=32`、`check topics=3 doc_hits=79 namespaces=4 dropped=37 violations=0`）；SDL 契约门禁 **drift=0 / fields=140 / enum_input_members=37**；SBOM/SAST/自检出证；威胁模型对齐见 `docs/28` | §6 计数表、`docs/28` §4、`docs/25` §17.12.3/§17.13/§17.14/§17.15、`logs/conformance/*-verify.json`、`logs/conformance/*-clitest.json`、`logs/supply-chain/*.json`、`logs/contract_r11_verbose.txt`、`logs/doc_surface_r11.txt`、`logs/doc_surface_redproof.txt`、`logs/ci_r12b_all.txt`、`logs/ci_r13_c.txt`、`logs/gate_blind_matrix.txt`、`logs/rest_redproof_r12.txt` | in-progress |
| 6 发布 | 镜像扫描/签名仍未执行（无发布窗口与工具） | `image`/`sign` 状态 = SKIP | blocked |
| 7 运营 | retention=3d、SLO 未静默窗口重测 | `docs/25` §15 R-28/R-23 | blocked |
| 8 退役 | 未涉及 | — | n/a |

**本轮可复核证据（真实命令输出）**：

```
$ bash scripts/ci.sh all            # PYTHON=<hsf/.venv-hsf>/Scripts/python.exe
✅ STATIC-GATE OK   SUMMARY violations=0 files=228
DOC-SURFACE PASS cases=24 violations=0 files=-
DOC-SURFACE PASS cases=26 violations=0 files=59
✅ pytest: common 274 / iam 69 / land 32 / project 106 / facility 71 / sim 40 /
            iot 179 / ratelimit 25 / rs 37 / uplink 25      合计 858 passed, 0 skipped
REST-CONTRACT PASS cases=18 violations=0
REST-CONTRACT OK routes=33 doc_hits=129 doc_pairs=30 ledger=1 files=62 violations=0
MQTT-TOPIC PASS cases=32 violations=0
MQTT-TOPIC OK topics=3 events=1 ns_roots=1 acl=4 acl_sys=1 doc_hits=79 namespaces=4 doc_pairs=5 ledger=1 files=62 dropped=37 violations=0
CONFORMANCE fingerprint=PASS df647b45944e845a…   （run_contract 用 --quiet，通过时无输出）
CONFORMANCE selftest=PASS cases=66 violations=0 codes=54/58 reachable=58 known_limitations=2
CONFORMANCE clitest=PASS cases=26 violations=0 modes=7/7
CONFORMANCE samples=PASS files=55 on_disk=55    CONFORMANCE verify=PASS cases=56 violations=0
✅ SUPPLY-CHAIN OK（SKIP/WARN 项已在证据中如实标注，不计为通过）   CI_EXIT=0
$ python scripts/sdl_contract_check.py
SDL-CONTRACT OK subgraphs=4 fields=140 enum_input_members=37 drift=0 federation_internals=8
$ python scripts/sdl_contract_check.py selftest          # 第十九轮（ADR-HSF-046）：四条比较口径自证
SDL-CONTRACT-SELFTEST PASS cases=15 violations=0
$ python scripts/sdl_contract_check.py check DUMMY → 用法红 exit=2（模式面自述后多余参数不再被静默忽略）
$ python scripts/conformance_redproof.py → 8/8 变红，restored=True ×2（exit=0）
$ python scripts/rest_contract_check.py check <空目录>      # 第十三轮错根红证明
REST-CONTRACT FAIL routes=0 doc_hits=0 doc_pairs=0 ledger=0 files=0 violations=2   exit=1
  E_REST_BLIND_ROUTES .../hsf-ias/services 下没读到任何路由…  E_REST_BLIND_DOCS 扫了 0 个文档…
$ python scripts/sdl_contract_check.py <路径> → SDL-CONTRACT USAGE …不接受仓库根参数  exit=2
$ python scripts/conformance.py verify <全新空目录> → CONFORMANCE verify=FAIL …缺 expected.json  exit=1
$ python scripts/mqtt_topic_check.py check <空目录>   # 第十四轮三条空面红
MQTT-TOPIC FAIL topics=0 events=0 ns_roots=0 acl=0 acl_sys=0 doc_hits=0 namespaces=0 doc_pairs=0 ledger=0 files=0 dropped=0 violations=3
$ python scripts/mqtt_topic_check.py selftest DUMMY   # 第十五轮参数纪律（修前 exit=0 即静默忽略）
用法: mqtt_topic_check.py [check [仓库根]] | [selftest]  ← `selftest` 的参数个数与广告不符（被忽略的参数就是假绿通道）  exit=2
$ python hsf-ias/logs/arg_probe.py → ARG-DISCIPLINE cases=7 silent_ignore=0（修前 silent_ignore=3）
$ STRICT=1 python scripts/supply_chain.py all → exit=1
❌ SUPPLY-CHAIN BLOCKED: sast(STRICT-OWNER-REVIEW),sca(STRICT-SKIP),image(STRICT-SKIP),sign(STRICT-SKIP)
```

日志：`hsf-ias/logs/ci_r13_f.txt`（第十三轮文档回写完成后的全量复跑，上面抄件取自它）、`hsf-ias/logs/ci_r13_c.txt`/`ci_r13_d.txt`（同轮回写前的两次全量）、`hsf-ias/logs/gate_blind_matrix.txt`（八条门禁的错根行为矩阵）、`hsf-ias/logs/conformance_clitest_red13.txt`（`clitest=FAIL cases=24 violations=5` 红证明）、`logs/rest_blind_red.txt`（`FAIL cases=15 violations=2`）与 `logs/rest_blind_green.txt`（错根 exit=1）、`logs/ci_r13_a.txt`/`ci_r13_b.txt`（本轮前两次全量，含 `files` 被误写语料抬到 282 的现场）、`hsf-ias/logs/ci_r12_all.txt`（第十二轮首跑）、`hsf-ias/logs/ci_r12b_all.txt`（本轮文档回写后复跑，
上面抄件取自后者；两次除文档面与 REST 面的引用计数外逐行一致）、
`hsf-ias/logs/rest_selftest.txt`（`cases=13`）、`logs/rest_check_r12.txt`（回写前 `check` 现测）、
`logs/rest_check_first.txt`（台账为空时的首轮现场：`ledger=0 violations=6`，即 R-37 与未公开端点的来源证据）、
`logs/rest_redproof_r12.txt`（第十二轮管线级红证明：注入两条假端点 → `REST_EXIT(red1)=1`（`violations=2`）→
把台账 `ref` 改成本轮不存在的引用 → `violations=3`（`E_REST_LEDGER_REF`）→ 删除注入并复原 →
`REST_EXIT(green)=0` 且台账 sha256 `ef5ec780ce6cdf02` 前后一致、`INJECTION_ABSENT=True`）、
`hsf-ias/logs/ci_r11_all.txt`（第十一轮全量，`CI_ALL_EXIT=0`）、
`logs/static_r11.txt`（第十一轮 static 段单独复跑）、
`logs/doc_surface_r11.txt`（`check` 现测）、
`logs/doc_surface_redproof.txt`（第十一轮管线级红证明：注入三条假命令 → `STATIC_EXIT(red)=1`，删除后 `STATIC_EXIT(green)=0`）、
`logs/contract_r11_verbose.txt`（drift 数字；第十一轮未改任何 SDL/schema 文件）、
`logs/strict_r11.txt`（STRICT 反证）、
`logs/redproof_r10.txt`（第十轮注入取证）、
`logs/clitest_1.txt`/`logs/clitest_2.txt`（第十轮修前现场，含 `IndexError` 出厂）、
`logs/check_before_fix.txt`（第九轮崩溃现场，exit=1 无结论行）。
上面 STRICT 段与 `files=219` 的第六轮版本是同两条命令在不同轮次的复跑，数值随新增文件变化，
按 `docs/27` §4 RFCI-7 只保留最新现测；历史值见 `docs/25` §17.11.4。

`docs/06` §12.3 里"`ci.sh all` 因缺 PyJWT 停止""尚未建立 SBOM/签名/SAST/SCA 门禁"两条陈述已被本轮证据取代，已回写。

## 2. 架构原则合规矩阵（docs/02 §13.2 逐条）

| # | 原则 | 本轮落点 | 可核对证据 |
|---|---|---|---|
| 1 | 业务边界优先 | 伞形能力全部落在 §5 独立章程，未变成 HSF 需求 | ADR-029 §决策3；本文件 §5 |
| 2 | 共享底座、独立领域 | 伙伴事件只投影到既有 `hsf_biz.alert_record`，无新库/新直连 | `hsf_common/partner_event.py`；schema `x-contract.projectionTarget` |
| 3 | 权威数据源唯一 | 投影行 `sensor_code = "PE-<sourceSystem>"` 前缀标记来源非 HSF 观测 | `test_partner_event_contract.py`（前缀与截断用例） |
| 4 | 接口用途分清 | 未新增 Federation 子图、未开放 `hsf/cmd`、uplink 仍 stub | SAST 规则 `cmd-downlink` + `CMD_ALLOWLIST`；README |
| 5 | 真实与合成严格隔离 | 契约 `x-contract.status = target-candidate`、`notPublished = true`；气象层输出带 `data_class=NONE/SYNTHETIC/REAL`，`advice_et0_mm()` 拒绝合成值进入灌溉建议 | schema 头；`services/iot/app/et0.py`、`test_et0.py`（含 AST 守卫证明写路径未接气象层） |
| 6 | 安全、隐私与人工责任内建 | 控制层 `ACTUATION_ACCEPTED = False` 硬闸 + 16 项 fail-safe 联锁 + 双人审批 | `services/iot/app/control.py`；`test_control.py` 54 例 |
| 7 | 渐进、可回滚 | 影子（shadow）先行：`dispatch()` 在 off/shadow 只产出计划不下发 | `control.py::dispatch`；`reconcile(channel="manual")` |
| 8 | 地图与地理数据合规 | rs ingest 保持 CRS 变换 + 绝对路径白名单，无外网底图 | `services/rs/app/ingest.py`；rs 现测 37 passed/0 skipped（rasterio 1.5.2 已装） |

## 3. 变更追溯矩阵（docs/06 §12.1 最小字段）

| requirementId | capability | owner | source/authority | dataClass | legalBasis | ADR | contractVersion | codePaths | unit evidence | integration/e2e | operationalSLO | deploymentVersion | rollback | status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CTR-01 水肥控制影子层 | 灌溉执行前置审批与联锁 | 待命名（农艺+设备安全 owner） | `docs/07` §智慧生产、ADR-030 | 业务+控制 | 需现场安全规程确认 | ADR-HSF-030（Proposed） | ctrl-policy-1.0 | `services/iot/app/control.py` | iot **179 passed**（含 54 控制例，现测） | 未做（无 HIL/台架） | 不适用（未上线） | 未构建 | 删除模块即回退（无调用方） | in-progress（门禁项未达 verified） |
| CTR-02 伙伴事件契约 | 外部域事件→HSF 告警投影 | 待命名（各产品数据 owner） | `docs/05` §12、ADR-029 §决策5 | 外部摘要+opaque ref | 数据许可逐案 | 无新架构决策（沿用 029）→ 契约载体见 ADR-034 | partner_event 1.0（target-candidate，未发布） | `hsf_common/partner_event.py`、`contracts/partner_event_v1.0.schema.json` | 一致性向量 **61 passed**（现测；早前"62 向量/68 passed"按 61+7 条 `test_jwt_r31` 重算闭合，当前 common 套件 274 passed） | 未做（无真实伙伴） | 未定义（伙伴 SLA 待签约） | 未构建 | 纯函数层，未被服务调用 | in-progress |
| CTR-03 供应链与发布证明门禁 | 依赖/镜像/签名可证明性 | 平台 owner（未指派） | `docs/06` §12.3 工具链差距 | 元数据 | — | ADR-HSF-034 | — | `scripts/supply_chain.py`、`scripts/supply_chain_fixtures.json`、`scripts/ci.sh`、`ci/pipeline.yaml` | selftest 24 cases PASS（含台账形状与夹具覆盖度校验） | STRICT=1 阻塞已验证（exit=1） | 每次流水线出证 JSON | 本地脚本 | 移除 ci.sh supply 段 | in-progress（image/sign 仍 SKIP） |
| CTR-04 依赖锁定单一来源 | 可复现构建 | 平台 owner | `CONVENTIONS` §2.1、ADR-015 | — | — | ADR-HSF-033（修订 015） | — | `services/{land,project}/requirements.txt` | sbom unpinned 16→0 | 镜像重建后需复验 | — | 未构建 | 还原原 manifest | verified（本地口径）/ 镜像层未验 |
| CTR-05 气象受控增量门禁 | ET₀ 来源分级 + 新鲜度/范围质量校验 | 待命名（农艺 owner + 气象数据 owner） | `docs/06` WP-3、`docs/07` §4.3、R-29 | 外部观测+派生值 | 气象数据许可逐案 | 无新架构决策（沿用 029 受控增量口径） | weather-canonical-1（未对外发布） | `services/iot/app/et0.py` | iot **179 passed**（et0 套件现测 17 例，红→绿实测） | 未做（无授权源与历史样本对照） | 未定义（源 SLA 待签约） | 未构建 | 缺省 `WEATHER_MODE=off` 即 M_net≡M_soil（等价 v1.0） | in-progress（R-29 blocked） |
| CTR-06 SDL 契约一致性门禁 | 文档即线上契约的可执行化（互操作性防漂移） | 平台 owner + 各子图 owner | `docs/05` 卷首冻结声明（A-05-3） | 元数据（无业务数据） | — | ADR-HSF-037（Proposed） | docs/05 SDL 即契约版本 | `scripts/sdl_contract_check.py`、`scripts/ci.sh::run_contract`、`ci/pipeline.yaml` | 现测 drift=0 / fields=140 / enum_input_members=37 / federation_internals=8；五面对齐注入证明见 `docs/25` §17.10.3 | 未做（网关 supergraph 组合与已发布客户端回归，G-17） | 每次流水线一个退出码 | 本地脚本（未部署） | 移除 `ci.sh` 的 contract 段即回退（不改线上） | in-progress（代码域可交付，覆盖面受限已登记） |
| CTR-07 边界规则单一来源 | 数据范围解析、分页钳制与时间窗校验不再各服务复制 | 平台 owner + iam/land/project/facility/iot owner | `docs/03` §5.7、`docs/28` AB-15~AB-20 | 权限元数据 | — | ADR-HSF-035/036（Proposed） | scope-1 / paging-1 | `hsf_common/scope.py`、`hsf_common/paging.py`（现测 11 处调用点：facility 3 + iam 2 + land/project/sim/iot/rs/uplink 各 1）、`services/iam/app/repo.py::_to_dt` | 按文件现测权限矩阵 227 例（land 24 + project 95 + facility 64 + iot 44）+ `test_scope` 173 + `test_paging` 33 + iam 审计面 54 | 未做（活网关越权写审计 E2E，G-10） | 未定义（需 §16.3 第 6 组窗口） | 未构建 | 还原各服务内联元组即回到修复前状态（已知 80 例全红，故不采纳） | in-progress（语义裁定待 owner） |
| CTR-08 伙伴沙箱 conformance | 伙伴可自证的接入前门禁：阈值基线指纹 + 契约发布面/可达面双向核对 + 样本逐条判定 | 平台 owner + 集成 owner | `docs/00` §9.2 原则 3 | 元数据（离线只读，无业务数据） | — | ADR-HSF-038（Proposed） | partner_event 1.0 阈值基线（指纹 `df647b45944e845a…`） | `hsf-ias/scripts/conformance.py`、`hsf-ias/scripts/conformance_redproof.py`、`hsf-ias/services/common/hsf_common/contracts/partner_event_v1.0.baseline.json`、`ci.sh::run_partner`、`ci/pipeline.yaml::partner-conformance` | 现测 `selftest=PASS cases=66 violations=0`；`published=reachable=58`（53 条变异覆盖 54 码 + 仅向量 3 码 + 豁免 1 码，等式 58=54+3+1）；四处红-绿注入见 `docs/25` §17.11.3 | 真实伙伴样本 `check` 对跑未做（`docs/28` G-18，需 pilot） | 每次流水线一个退出码 + `logs/conformance/*-selftest.json` | 未构建 | 移除 `ci.sh` 的 `partner` 段即回退（不改契约行为） | in-progress（门禁可执行，伙伴侧实证未达 verified） |
| CTR-09 文档↔命令面一致性门禁 | 文档写过的每条命令都必须存在于被引用工具的命令面，工具已发布的模式必须有至少一条可复制调用（互操作性防"照抄即失败"） | 平台 owner（文档侧）+ 各门禁工具 owner | `docs/00` §9.2 原则 3、`docs/05` §12、`docs/06` §12.3、本文 §6 | 元数据（离线只读，无业务数据） | — | ADR-HSF-038 决策 11（Proposed） | 无对外契约版本（内部工程门禁） | `hsf-ias/scripts/doc_surface.py`、`hsf-ias/scripts/ci.sh::run_static`、`hsf-ias/ci/pipeline.yaml::static` | 现测 `selftest=PASS cases=18`、`check=PASS cases=22 violations=0 files=55`；首轮 `check` 抓到 3 条真实漂移（`--help` 未实现、`manifest`/`fingerprint`/`sast` 无可复制调用）；管线级红证明注入四条假命令 → `violations=4`、`static` exit=1，删除后复绿（`logs/doc_surface_redproof.txt`） | 未做（`services/**` 注释、部署脚本、`static_gate.py`/`deploy.sh` 等仍不在白名单内；文档↔**行为**仍属 G-17） | 每次流水线一个退出码 | 本地脚本（未部署） | 移除 `run_static` 里的两行 `doc_surface.py` 调用即回退（不改任何工具行为） | in-progress（门禁可执行；第十二轮起工具名单改为 `scripts/*.py` 自动发现，"漏登记即静音"闭合，见 CTR-10 与 `docs/25` §17.15.2） |
| CTR-10 REST 发布面↔文档一致性门禁 | 文档写过的每条 `METHOD /path` 必须命中真实路由、每条已注册路由必须被文档写过、"文档有代码无"只能进带证据的台账（防接入方按文档撞 404、防未公开接口成盲区） | 平台 owner（门禁侧）+ 各服务 REST owner（文档侧）+ 集成 owner（台账裁定） | `docs/05` §7.1（冻结端点表）与卷首 A-05-2、`docs/06` §12.3、`docs/28` G-17/AB-26、本文 §7 R-37 | 元数据（AST 读源码 + 文档文本，无业务数据、不发请求） | — | ADR-HSF-039（Proposed）、ADR-HSF-037（GraphQL 同族） | 无对外契约版本（内部工程门禁） | `hsf-ias/scripts/rest_contract_check.py`、`hsf-ias/contracts/rest_doc_only.json`、`hsf-ias/scripts/ci.sh::run_contract`、`hsf-ias/ci/pipeline.yaml::contract` | 现测 `selftest=PASS cases=15`、`check=OK routes=33 doc_hits=128 doc_pairs=30 ledger=1 files=60 violations=0`；首轮（台账为空）`FAIL violations=6`——5 条 `E_REST_DOC_ONLY`（同一冻结端点被 5 处文档写过）+ 1 条 `E_REST_CODE_ONLY`；管线级红证明注入两条假端点 → `violations=2`、改台账引用 → `violations=3`、复原 → `violations=0` 且台账 sha256 前后一致（`logs/rest_redproof_r12.txt`） | REST 的**参数/响应形状/鉴权/错误码**仍无同类检查；MQTT 主题面与网关 supergraph 组合未闭合（G-17 剩余两半）；AST 读不到运行时动态注册路由 | 每次流水线 `contract` 段一个退出码 | 本地脚本（未部署） | 移除 `run_contract` 里两行 `rest_contract_check.py` 调用即回退；台账删除不影响其余门禁 | in-progress（门禁可执行，端点阶段矛盾待 R-37 裁定；第十三轮补两条 BLIND 判定后本行 `check` 同时证明扫描面非空） |
| CTR-11 门禁自身的扫描面与参数纪律 | 「violations=0」只有在确实扫到了东西时才等于通过；被静默忽略的参数等于「传哪个仓库都绿」 | 平台 owner（门禁侧） | `docs/06` §12.3 步骤 4（离线可复现）、`docs/28` AB-27/G-19、ADR-HSF-040 | 元数据（离线只读） | — | ADR-HSF-040（Proposed） | 无对外契约版本 | `hsf-ias/scripts/rest_contract_check.py`（两条 BLIND 判定）、`hsf-ias/scripts/sdl_contract_check.py`（用法红 + fields=0 红）、`hsf-ias/scripts/conformance.py`（`_corpus_target`、samples 回读磁盘、verify 不自造语料） | 现测 REST `selftest cases=15`、`clitest cases=26`；错根实测 exit=1/2/1/2（`logs/rest_blind_green.txt`、`logs/sdl_blind_red.txt`、`logs/ci_r13_b.txt`） | 未做（残面检测需运行时 OpenAPI/supergraph 对账，G-19） | 每次流水线两个段的退出码 | 本地脚本（未部署） | 去掉两条 BLIND 判定与 `_corpus_target` 即回退 | in-progress（全空面已闭合，残面待 G-19） |
| CTR-12 MQTT 主题面三方一致门禁 | 主题面可执行化：文档写过 / 代码有模板 / broker 放行是三条不同承诺，已声明 closed 的命名空间不得被读成可用通道 | 平台 owner（门禁侧）+ iot/sim owner | `docs/07` §2.1.1、`docs/28` AB-28/G-17 第三半边/G-20、ADR-HSF-041 | 元数据（离线只读，不订阅不发布） | — | ADR-HSF-041（Proposed） | `hsf-ias/contracts/mqtt_surface.json`（新增单一来源，无对外版本号） | `hsf-ias/scripts/mqtt_topic_check.py`、`hsf-ias/contracts/mqtt_surface.json`、被读面 `hsf-ias/k8s/30-mqtt.yaml` 与 `services/{sim,iot}/app/mqtt_*.py` | 现测 `selftest PASS cases=32` + `check OK topics=3 events=1 ns_roots=1 acl=4 acl_sys=1 doc_hits=79 namespaces=4 doc_pairs=5 ledger=1 files=62 dropped=37 violations=0`；首红 `violations=10`（`logs/mqtt_check_r2.txt`）、三条空面红 `logs/mqtt_blind.txt`、哑夹具假绿现场 `logs/mqtt_selftest_r1.txt` | 未做：真机 `+`/`#` 匹配语义、`$SYS` 边界、QoS/retain、`pattern … %u/#` 展开（G-20） | 每次 `contract` 段退出码（并入 `ci.sh all`） | 本地脚本（未部署，未起 broker） | 删 `ci.sh::run_contract()` 末两行即回退，无运行时耦合 | in-progress（离线三面闭合，真机面待 G-20） |
| CTR-13 门禁调用形状即契约 | 无参模式多带参数必 `exit=2`，上界从工具自身广告形状推导并在四个离线门禁之间同源 | 平台 owner（门禁侧） | `docs/28` AB-29/G-21、ADR-HSF-042、ADR-HSF-040（同纪律的第二半） | 元数据（离线只读） | — | ADR-HSF-042（Proposed） | 无对外契约版本 | `hsf-ias/scripts/doc_surface.py`、`mqtt_topic_check.py`、`rest_contract_check.py`（`arity_error()` + `main()` 前置守卫） | 现测 `doc_surface selftest cases=24`、`mqtt_topic_check cases=32`、`rest_contract_check cases=18`；探针 `cases=7 silent_ignore=0`（`logs/arg_matrix_r15_after.txt`）；摘守卫反证三者全部 exit=1（`logs/vac/`） | **第十七轮 shell 侧收敛**（ADR-HSF-044）、**第十九轮全量收敛**（ADR-HSF-046）：十把 Python 门禁全部 `ARG_SPEC` 结构化（`conformance check` 下界 `(1,1)`），`doc_surface` 新增 `E_ARG_SPEC_MISMATCH` 对账（键集合/文案可选数/min≤max），`sdl_contract_check` 补 `USAGE_MODES`+selftest 15 例；现测 `doc_surface selftest cases=28`、探针 `cases=12 silent_ignore=0`、`logs/vac_r19.py` → `VAC_R19 PASS cases=8 STRAY=0`；未做：真机调用矩阵（G-20）、`samples/verify` 下界 | 每次流水线 selftest 退出码 | 本地脚本（未部署） | 去掉守卫即回退（探针可复跑出 3 处 `SILENT-IGNORE`，见 `logs/arg_matrix_r15.txt`） | in-progress（代码域收口，真机侧待 G-20） |
| CTR-14 门禁环境自证（解释器 vs 锁定依赖） | 跑门禁的解释器必须逐条满足 `requirements-base.txt` + `services/*/requirements.txt`（含 `-r` 展开），否则门禁的绿只等于「PATH 先撞到了谁」 | 平台 owner（runner 侧） | `docs/28` AB-30/AB-31/G-22、ADR-HSF-043、ADR-HSF-034（锁与出证）、ADR-HSF-040/042（同纪律的前两段） | 元数据（离线只读） | — | ADR-HSF-043（Proposed） | 无对外契约版本 | `hsf-ias/scripts/ci_env.py`（`scripts/ci_env.py check` / `selftest`）+ `hsf-ias/scripts/ci.sh` 的 `choose_python`/`run_env` | 红灯原件 `hsf-ias/logs/ci_r16_all.txt`（collection 报错）与同树换解释器绿灯 `logs/ci_r16_final.txt`（exit=0）；`logs/cienv_r16_red.txt`（系统解释器 16 条违规、`E_ENV_MISSING=0`）；`logs/cienv_r16_green.txt`（venv `violations=0 specs=60 unique=16`）；`logs/cienv_r16_selftest.txt`；反证 `logs/vac/ci_env_vac.py` | 未做：不核「锁 vs 制品」（无哈希/SBOM 验签，R-34）、未核 Python 版本（无 `python_requires`/`.python-version`，G-22）、runner 未指派（R-35） | 每次流水线 `run_env` 退出码 | 本地脚本（未部署） | 去掉 `run_env` 即回退（裸命令重新由 PATH 决定结论，可用系统解释器复现，见 `logs/ci_r16_all.txt`） | in-progress（离线核版已闭合，锁 vs 制品与 Python 版本待 G-22） |
| CTR-15 shell 入口纪律 | 破坏性脚本必须在触达副作用工具之前拒绝未广告参数 | 运维/部署 owner（脚本属部署期工件，未上线） | `docs/28` AB-32/G-21、ADR-HSF-044、ADR-HSF-040/042（同纪律前两段） | 元数据（离线沙箱探测） | 不涉及个人数据 | ADR-HSF-044（Proposed） | 无对外契约版本（不新增端点/主题/表） | `hsf-ias/scripts/shell_surface.py` + `hsf-ias/scripts/{ci,deploy,build,gen-secrets,init-ts,smoke-import,seed_sim,dep-device}.sh` | `shell_surface.py selftest cases=14 scripts=8 tool_refs=10 violations=0`（现测）；`ci.sh static` 每轮跑 | 未做：真机调用矩阵（替身面只覆盖 16 个工具，属 G-20 运维窗口） | 不适用（未上线） | 未构建 | 去掉 7 个脚本的守卫块即回退（`git diff` 为纯插入，无参路径逐字未变） | in-progress（shell 半边闭合；**第十九轮 ADR-HSF-046 全量收敛**——十把 Python 门禁全部 `ARG_SPEC`，`doc_surface` 对账 `E_ARG_SPEC_MISMATCH`，`conformance check` 下界 `(1,1)`，详见 CTR-13 行） |
| CTR-16 门禁自证覆盖 | 每把门禁必须证明自己每一条规则都能变红，否则 `violations=0` 无法与「规则失效」区分 | 平台工程 owner | `docs/28` AB-33/G-21、ADR-HSF-045、ADR-HSF-040/041/042（同源口径） | 元数据（离线夹具，不触达真实数据） | 不涉及个人数据 | ADR-HSF-045（Proposed） | 无对外契约版本（不新增端点/主题/表/SDL 字段） | `hsf-ias/scripts/static_gate.py` + `hsf-ias/scripts/ci.sh` + `hsf-ias/scripts/supply_chain.py` | `static_gate.py selftest cases=14 rules=22 fired=21 violations=0`（现测 `hsf-ias/logs/sg_selftest_r18b.txt`）；`supply_chain.py selftest cases` 含 `stale-triage:*` 与 `triage-and-needles` 三条新断言；`ci.sh static` 每轮跑 | 未做：其余七把门禁的「规则名自述 + 损坏夹具」尚未铺开（G-21） | 不适用（治理工件） | 未构建 | 纯新增：去掉 `selftest` 与「扫描面为空」分支即回到第十七轮形状，`check` 的 14 个检查函数原序未动 | in-progress（SDL 已自证，规则级夹具自证余下门禁待后续轮。**第十九轮增补 ADR-HSF-046**：`sdl_contract_check.py` 补 selftest 15 例——四条比较口径逐条承重，合成文档+合成子图走同一组 parse/compare；现测 `SDL-CONTRACT-SELFTEST PASS cases=15`、`bash scripts/ci.sh all` exit=0（`logs/ci_r19_all.txt`））

状态词严格按 §12.1 限定集；`verified` 只在"该字段范围内的证据可复核"时使用，跨阶段（部署/现场）一律标未达。

## 4. RFCI（架构需求影响）登记

| 项 | 影响 | 处置 |
|---|---|---|
| RFCI-1 | 新增可执行契约（partner_event v1.0）但**未发布** → 若直接对接真实伙伴会被误读为已支持 | schema `x-contract.notPublished=true`；§5 章程"接口契约"列一律写 `proposed` |
| RFCI-2 | 控制影子层引入 `hsf/cmd` 主题常量 | SAST 规则 `cmd-downlink` 把该主题发布路径钉死在 3 个白名单文件内；ADR-030 转 Accepted 前 `dispatch()` 抛 `ControlGateError` |
| RFCI-3 | CI 新增 stage 会扫描历史文件 | `static_gate.py` 对"规则定义文件"仅豁免 CDN/ioredis 两条引用型规则，其余检查照跑；`logs/` 出证目录不再入扫描面（文件数 238→208） |
| RFCI-4 | 演示种子口令 `hsf@2026` 入库 | 登记为 SAST `accepted-risk`（`ownerReview=true`）→ 新门禁项 **R-33**（见 §7），不得静默豁免 |
| RFCI-5 | 依赖清单收敛改变 `pip install -r` 解析路径 | Dockerfile 不安装依赖（基础镜像内置），构建面影响为零；镜像重建后需 `smoke-import.sh` 复验 |
| RFCI-6 | `contract` stage 让**文档改动具备破坏性**：改 `docs/05` 围栏或子图 schema 任一侧都会红 | 该 stage 只读、离线、无部署副作用；文档与代码必须在同一提交内成对变更，等价于把"以文档为准"写成退出码。门禁本身只比形状，故 supergraph 组合/REST/MQTT 面另立 G-17 跟踪 |
| RFCI-7 | 本文件与 `docs/25`/`docs/28` 里写死的用例计数会随套件漂移（现测发现三处：向量 62→61、iot 135→179、files 208→223） | 新规则：凡引用计数一律标"现测"并附测量命令；`docs/25` §17 的分轮快照保留原值不回改，但在 §17.10.4/§17.11.4/§17.12.3 统一登记与现测的差值来源 |
| RFCI-8 | 契约的**发布面与可达面**此前无核对机制：`ERROR_CODES` 两个码无 raise 站点、三个字面上限写在校验器调用参数里。第八轮已用 AST 双向核对 + 基线指纹闭合，但同类面（REST/MQTT、网关 supergraph、已发布客户端）仍无等价物。风险低-中：伙伴为永不产生的错误码写分支、阈值被放宽无人察觉 | 第八轮 `ci.sh partner` 段闭合本地面（证据落 `logs/conformance/`，该目录被 gitignore，出证存储属 R-34/R-35）；pilot 期用真实样本验证 `check`（G-18），并在 G-17 关闭时把 REST/MQTT/supergraph 并入同一比较面 |
| RFCI-9 | **交付的门禁命令若没有执行面，就会带着崩溃出厂**：第九轮发现 `conformance.py check`（伙伴唯一自证入口）从未被任何命令跑过，进入即 `UnboundLocalError`（`main()` 里局部名遮蔽了同名函数）。风险中：伙伴按文档执行首条命令即失败，且既往"门禁 PASS"记录对该命令毫无证明力 | `ci.sh partner` 扩为 `fingerprint + selftest + samples + verify` 四命令，`verify` 逐条比对 56 个判定，把 `check` 路径变成门禁；注入取证 `conformance_redproof.py` 的 RED-E/RED-F 证明该层会红（现测 violations=53 / duplicates=43，见 `docs/25` §17.12.2）；同类"命令已交付但无执行面"的面在第十轮闭合：`clitest` 用 AST 实读 `main()` 已实现模式与广告清单 `USAGE_MODES` 双向对账并把每个广告模式实跑断言退出码/结论行（现测 `cases=18 violations=0 modes=7/7`），注入 RED-G/RED-H 证明该层会红（`modes=6/7` / `violations=3`，见 `docs/25` §17.13.2）；第十一轮再推到**文档面**（见 RFCI-10）。剩余同类面是网关/REST/MQTT 侧的命令与真实端点行为（`docs/28` G-17） |
| RFCI-10 | **文档里写过的命令是第三种发布面，此前无核对机制**：`docs/00` §9.6、`docs/05` §12、`docs/06` §12.3、`docs/27` §6、README 每条 `python scripts/x.py <mode>` / `bash scripts/ci.sh <seg>` 都是伙伴会照抄的承诺。第十一轮首轮 `check` 抓到 3 条真实的：`conformance.py --help` 被本文 §6 引用却**从未实现**、`manifest`/`fingerprint`/`supply_chain sast` 无一条可复制调用；会话内另有两次同类漂移（文档写 `--strict`，工具只认 env `STRICT=1`；文档写"六模式"，工具已七模式）。风险中：伙伴/运维照抄即失败，且既往"门禁 PASS"对文档命令毫无证明力 | 新增 `hsf-ias/scripts/doc_surface.py`（283 行，纯离线只读）并入既有 `static` 段：`selftest`（现测 `cases=18`）+ `check <仓库根>`（第十一轮现测 `cases=22 files=55`）；命令面一律从工具自身现读（`USAGE_MODES` / argparse `choices` / `ci.sh` `case` 标签），脚本不复制清单，且**该工具把自身也登记进被核对名单**（不接受自己例外）；四条注入各命中一次（`E_DOC_MODE_UNKNOWN` ×3 含 `doc_surface.py auditdocs`、`E_DOC_FLAG_UNKNOWN` ×1，见 `docs/25` §17.14.3 与 `logs/doc_surface_redproof.txt`）；剩余面：只核对"存在性"不核对"语义与行为"，且引用点与被检工具均为白名单（`services/**` 注释、`k8s/`、`static_gate.py`/`deploy.sh` 等不在内），与 G-17 一并关闭（第十二轮更新：**被检工具**名单已改 `scripts/*.py` 自动发现，`static_gate.py` 等随之入内，见 RFCI-11；引用点清单与 shell 脚本仍在名单外） |
| RFCI-11 | **"文档即契约"此前只钉了 GraphQL，REST 面完全无人对账**：6 个服务注册 33 条路由，文档散在 6 处且含一处三方矛盾的冻结端点。第十二轮首轮 `check`（台账为空）即得 `violations=6`——`POST /sim/alerts/{id}/transition` 被 5 处文档写过而代码从未注册（`docs/03` 称冻结二期 P2、`docs/05` 称二期实现、`docs/07` 称二期不实现），`GET /alerts/statistics` 已注册却没人写过。风险中高：接入方按任一文档排期都会撞墙，未公开接口同时是攻击面与"谁在调"的盲区 | 新增 `hsf-ias/scripts/rest_contract_check.py`（现测 308 行，AST 实读路由、逐段通配匹配、不 import 服务）并入 `contract` 段：`selftest cases=13` + `check`（现测 `routes=33 doc_pairs=30 ledger=1 files=59 violations=0`）。例外只进 `hsf-ias/contracts/rest_doc_only.json`，台账本身被审（缺 reason / ref 查不到 / 已过期 / 死条目均红）；首轮自我命中两次（本工具两条 `E_MODE_UNDOCUMENTED`、ADR 初稿把假端点原样写进验证表）证明规则一视同仁。剩余：只判存在性与动词，不判参数/响应/鉴权/错误码；MQTT 主题面与网关 supergraph 组合仍开放（G-17）；`scripts/*.sh` 不在自动发现内；端点交付阶段属产品决策（**R-37**） |
| RFCI-12 | **门禁的绿可以是「没看」而不是「看过且干净」**：第十三轮把 `ci.sh` 八条命令逐条指向空仓库根复跑（`logs/gate_blind_matrix.txt`），四条本来就红，四条能假绿——`rest_contract_check check` 全空面 exit=0、`sdl_contract_check.py <路径>` 把参数当 `sys.path` 条目静默忽略后照常打印 `OK subgraphs=4`、`conformance.py samples` 无条件 return 0（不存在变红路径）、`verify` 缺 `expected.json` 时现场重造语料再自验；另有表格审计脚本同一轮报出 `TOTAL_BAD 0 files_checked=0` 且 exit=0，而我在 §17.15.3 恰好引用了这条空证据。风险中高：CI 的 ✅ 被当成「契约已核对」，而覆盖面已随目录改名或参数传错悄悄归零 | 本件把纪律推回门禁自己：空面 exit≠0（`E_REST_BLIND_ROUTES`/`E_REST_BLIND_DOCS`、`fields=0` 红、`verify` 缺语料红、`samples` 回读磁盘 MISSING/ORPHAN）+ 参数不被静默忽略（非法位置参数 exit=2）+ 证据不得写进扫描面（`_corpus_target`，起因见 `docs/25` §17.16.1 的 56 个误写文件）；全部钉成永久断言（REST 15 例、`clitest` 26 例），未另开「检查检查器」的工具。剩余见 **G-19** |

## 5. 独立产品章程（Phase A/B 骨架，逐项对齐 docs/05 §12.3）

统一约定：**HSF 只裁定"共享接口 + 非功能边界"**，行业域工作流由产品自身 owner 负责。
所有 `与HSF接口` 一律走 §6 的 `partner_event v1.0`（target-candidate），`hsf/cmd`、HSF 数据库、
HSF Secret 均不对任何外部产品开放。状态全部为 `proposed`（缺 owner/许可/预算）或 `blocked`。

| 字段 | P1 AI 感知+视频（病虫害/苗情） | P2 育种/基因组 | P3 智能农机/北斗 | P4 畜禽养殖 | P5 水产养殖 | P6 电商/ERP/供应链 | P7 多模态农业数据平台 |
|---|---|---|---|---|---|---|---|
| 产品 owner | 未指派（`docs/26` ③+①合并立项） | 未指派 | 未指派 | 未指派 | 未指派 | 未指派 | 未指派 |
| 数据 owner / 权属 | 视频与模型归产品方；HSF 仅收事件+opaque ref | 种质/表型数据受科研伦理与出境限制约束 | 轨迹归装备/农机厂商平台 | 养殖主体 | 养殖主体 | 企业经营的客户/订单/结算数据 | 训练语料与标注权属是首要合规项 |
| 用户与价值指标 | 县农技/合作社；误报率、处置时效 | 育种周期缩短率 | 作业面积核算准确率、调度命中率 | 死淘率、疫病预警时效 | 溶氧/投喂响应 | 订单履约与库存周转 | 数据集复用率、标注成本 |
| 法律/数据基础 | 视频采集告知同意、等保、地图合规 | 人类遗传资源/生物安全法规 | 北斗定位合规、道路与作业许可 | 动物防疫法、追溯要求 | 水域滩涂养殖许可 | 电子商务法、财税凭证留存 | 数据出境、个人信息保护、许可链 |
| 架构/上下文边界 | 独立子系统：边缘盒子+模型仓库+对象存储；**不进 HSF 微服务** | 独立科研平台 | 独立装备平台（厂商侧已有） | 独立行业产品 | 独立行业产品（不与 P4 合并） | 独立经营系统 | 独立数据平台，HSF 为数据提供方之一 |
| 威胁/隐私评审 | HSF 侧边界义务已成文（`docs/28` §5）；DPIA + 摄像头资产清单仍未做 | 同（`docs/28` §5） | 同（含控制面风险） | 同 | 同 | 同 | 同 |
| 容量与预算 | GPU/边缘盒子、影像存储 | 计算与存储（基因组级） | 高频轨迹写入 | 环境传感器规模 | 水质传感器规模 | 交易峰值/对账存储 | PB 级 |
| 与 HSF 的集成契约 | `partner_event v1.0` 事件 + 告警投影；地块/设施以 `LandParcel.code`/`Facility.code` 引用 | 同（仅引用+任务回执） | 同（作业摘要）；**不得复用 HSF 身份写库或下发控制** | 同（环境告警） | 同 | 同（订单/履约事件，方向相反） | 只读导出 + 事件订阅，不共享库 |
| 故障责任 | 模型误报由产品方承担；HSF 只保证告警投递 | 科研结论责任在平台方 | 作业控制责任在装备侧 | 生物安全处置在场内 | 场内 | 交易与结算在 ERP | 数据集质量在平台 |
| 支持/on-call | 未建立 | 未建立 | 未建立 | 未建立 | 未建立 | 未建立 | 未建立 |
| 迁移/回滚与验收计划 | 未起草；验收=§6 一致性向量 + docs/05 §12.3 十条证据 | 同 | 同 | 同 | 同 | 同 | 同 |
| 状态 | proposed | blocked（缺科研治理） | proposed | proposed | proposed | proposed | blocked（缺许可与预算） |

> **不做项（明确排除）**：任何外部产品不得写入 `hsf_md/hsf_biz/hsf_ts`、不得持有 HSF JWT 签名密钥、
> 不得订阅 `hsf/cmd`、不得把 SAMPLE/stub 数据标为真实观测。

## 6. 契约一致性工具包（Phase G 门禁的可执行形态）

伙伴接入 HSF 的最小验收不再是"HTTP 200"，而是以下**六件**同时通过（1–3 为接入必备，4–6 为评审必备）：

1. **机器可读契约**：`services/common/hsf_common/contracts/partner_event_v1.0.schema.json`
   （Draft 2020-12，`additionalProperties:false`、深度 ≤4、`x-disallowedKeys` 含控制意图与媒体正文、
   `maxBodyBytes=32768`、`sensorCodePrefix="PE-"`、
   `trigTimeZone="local-naive(A-04-3, 容器 TZ=Asia/Shanghai)"`——2026-11-30 代码审查修正：投影必须与
   `alert_record` 既有行的写入口径一致（`services/iot/app/repo.py:157 _naive`），UTC-naive 会造成全表
   8 小时混编并破坏 `uk_rule_reading` 去重窗）。
2. **一致性向量**：`services/common/tests/test_partner_event_contract.py` —— 覆盖正/负授权、跨 scope 拒绝、
   重复/回放幂等 `(principal,eventId)`、控制意图拒收、证据引用不透明性、列宽与 `alert_record`
   `uk_rule_reading` 投影兼容、schema↔校验器同步、"校验器无 IO 依赖"AST 证明。
   **现测 61 条**（`--collect-only` 与 `-q` 双验：61 collected / 61 passed）；本行早前写"62 向量 + common 68 passed"，
   现按同口径重算闭合：61 向量 + 7 条 `test_jwt_r31.py` = 68（当时的 common 套件），
   加上第四~六轮新增的 173 条 `test_scope.py` 与 33 条 `test_paging.py` 后为 **274 passed**。
   这一处 off-by-one 与第七轮 SDL 门禁发现的是同一类缺陷：**文档里写死的计数会与套件漂移**，
   故本节凡引用用例数一律标注现测命令。
3. **供应链出证**：`scripts/supply_chain.py selftest`（20 条夹具 + 台账/白名单形状校验 = `cases=24`，
   证明每条规则真会命中且分诊条目不得通配，防"命中 0 即通过"与"整文件静音"）
   + `sbom/sast/sca` 证据 JSON 落 `logs/supply-chain/`；`ci/pipeline.yaml` 规定产物与门禁，
   `STRICT=1` 把 SKIP 与待 owner 复核的 WARN 一并变阻塞（已实测 exit=1）。

新成员接入 HSF 的**基础入口**是这三件；其上再叠第四~六件（威胁模型对齐、SDL 契约一致性、伙伴沙箱
conformance）。六件任一未通过，接入在架构评审阶段直接判 `blocked`。
第四件是**威胁模型对齐**：接入方须逐条核对 `docs/28` §3 TB-1 与 §4 的 AB-01~AB-05、AB-11~AB-14，
不适用的项必须写明理由（空白视为未评审）；G-01~G-22 由安全/数据 owner 判定，代码侧不得自行关闭。
第五件是**SDL 契约一致性**（第七轮新增）：`bash scripts/ci.sh contract`（已并入默认 `all` 与 `ci/pipeline.yaml` 的
`contract` stage）比对 `docs/05` 已发布围栏与 4 个子图实际打印 schema，现测 **drift=0 / fields=140 /
enum_input_members=37**；接入方按 `docs/05` 写客户端即视为按线上门禁写，两者不一致时门禁直接失败而非人工对表。该门禁覆盖面界限于 GraphQL 类型形状，**不含网关 supergraph 组合与 MQTT 面**（`docs/28` G-17）；REST 面的端点存在性与动词自第十二轮起由下文的**第七件**核对，参数/响应形状/鉴权仍无人核对。
第六件是**伙伴沙箱 conformance**（第八轮新增，第九轮补判定执行面，第十轮补命令面自证，第十一轮补文档面自证）：`bash scripts/ci.sh partner`（已并入默认 `all` 与 `ci/pipeline.yaml` 的 `partner-conformance` stage）五命令依次跑——核对生效契约与已提交基线指纹（现测 `df647b45944e845a…`）、66 条自证用例（要求 `ERROR_CODES` 与 AST 可达码**双向相等**，现测 58=58；每个已发布码都有可执行证据；两条已登记限制 `HSF-LIMIT-01` 投影碰撞、`HSF-LIMIT-02` `E_PROJ_RANGE` 值域不可达仍被探针确认）、`samples` 现场生成 55 份语料（1 合法 + 53 负 + 1 重复）并回读磁盘核对份数（现测 `files=55 on_disk=55`），`clitest`（第十轮新增）用 AST 从 `main()` 实读已实现模式与广告清单 `USAGE_MODES` **双向**对账、再把每个广告模式经 `main([...])` 实跑一遍断言退出码与结论行（第十二轮现测 `cases=19`，第十三轮把参数纪律与语料面钉成断言后 `cases=26 violations=0 modes=7/7`；修前现场 `logs/clitest_1.txt` 报 `violations=9`、`logs/clitest_2.txt` 抓到 `check <文件> --principal` 漏填写值抛 `IndexError` 出厂），最后 `verify` 整批跑伙伴入口 `check` 并逐条比对预期（现测 `cases=56 violations=0 accepted=1 duplicates=1 rejected=53`）。伙伴侧不需要 pytest，直接 `python scripts/conformance.py selftest|clitest|samples|verify|check <样本目录>|--help` 即可自证。第九轮之所以补 `verify`：`check` 在第八轮**一次都没被执行过**，带着一个 `UnboundLocalError` 出厂（修前留痕 `hsf-ias/logs/check_before_fix.txt`）——命令没被跑过就等于门禁不存在；第十轮之所以再补 `clitest`：命令的**形状**（模式清单、退出码、结论行）此前只写在 `--help` 和文档里没人断言，而伙伴的接入脚本正是按这份形状写的。界限于 `partner_event` 事件面，**不含 REST/MQTT 与真实伙伴样本回归**（`docs/28` G-17、G-18）。

第六件在第十一轮长出一条**文档面**延伸（属内部工程门禁，不新增伙伴义务）：`bash scripts/ci.sh static` 现在除
`static_gate.py` 外还跑 `doc_surface.py selftest` + `check <仓库根>`，把 README、`docs/*.md`、`docs/adr/*.md`、
`ci.sh`、`pipeline.yaml` 里写过的每条 `python scripts/<tool>.py <mode>` / `bash scripts/ci.sh <seg>` 与工具自身
命令面双向对账（第十一轮现测 `selftest cases=18`、`check cases=22 files=55 violations=0`，ADR-HSF-038 决策 11，
且该工具把自身也登记进被核对名单；第十二轮把被检工具名单从手工白名单改为 `scripts/*.py` 自动发现后
第十二轮现测 `selftest cases=22`、`check cases=24 files=56 violations=0`；第十三轮新增 ADR-HSF-040 后`check cases=24 files=57 violations=0`）。
首轮即抓到本文 §6 曾引用的 `conformance.py --help` 并未实现（第十一轮补）——**本文件的命令抄件从此也是被机器核对的对象，不再靠通读维护**。

第七件是**REST 发布面↔文档一致性**（第十二轮新增，ADR-HSF-039）：`bash scripts/ci.sh contract` 现在除
`sdl_contract_check.py` 外还跑 `rest_contract_check.py selftest` + `check <仓库根>`（现测 `cases=15`、
`routes=33 doc_hits=128 doc_pairs=30 ledger=1 files=60 violations=0`）。它用 AST 实读 `services/**` 的
路由装饰器（**不 import 服务**：需要环境才能跑的东西不配当门禁），按 FastAPI 语义逐段通配匹配文档里的
`METHOD` + 路径，双向判定八条：文档写了没注册的路由、路径对但动词错、注册了却从未公开、台账条目已失效、
台账引用查不到、台账条目无人提及、**门禁自身的扫描面为空**（路由一条没读到、或扫了文档却一个端点写法都没匹配到 → `E_REST_BLIND_ROUTES`/`E_REST_BLIND_DOCS`，第十三轮补）。例外只能写进 `hsf-ias/contracts/rest_doc_only.json`，而**台账本身被审**——
缺理由、引用在文档里查不到、或已不再生效的条目都是违规。首轮（台账为空）即抓到六条真实漂移：
一处端点被 5 份文档写过却从未注册，且三份文档对它的交付阶段口径互相矛盾（已升级为 **R-37** 待产品裁定，
门禁与台账不代为决定）；另一处端点已注册、代码注释自称"兼容别名"，却没有任何一份 `docs/**` 公开过它。
本轮自身也被规则命中两次（新工具的两种调用写法最初无人引用 → `E_MODE_UNDOCUMENTED`；ADR 初稿把验证用的假端点
按 `METHOD 路径` 形状写进表格 → 立即变红），均按"补文档而不是放宽规则"处置。剩余：只判存在性与动词，
不判参数/响应形状/鉴权/错误码；MQTT 主题面与网关 supergraph 组合仍开放（`docs/28` G-17），只判「有没有」不判「看没看全」的残面上界见 **G-19**。

第八件是**门禁自身的扫描面与参数纪律**（第十三轮新增，ADR-HSF-040）：前七件都在核对「契约 ↔ 代码」，
本轮把同一条纪律转向**检查器自己**——`violations=0` 只有在确实扫到了东西时才等于通过，被静默忽略的参数
等于「传哪个仓库都绿」。触发点是把 `ci.sh` 的八条命令逐条指向一个不含 HSF 树的仓库根复跑
（`hsf-ias/logs/gate_blind_matrix.txt`）：`static_gate`/`doc_surface` 本就报错，`rest_contract_check check`
在路由与文档两端全空时照样 exit=0，`sdl_contract_check.py <路径>` 把参数塞进 `sys.path` 后照常打印
`OK subgraphs=4`，`conformance.py samples` 无条件 return 0，`verify` 缺 `expected.json` 时现场重造语料再自验。
同轮一个表格审计脚本报出 `TOTAL_BAD 0 files_checked=0` 且 exit=0，而 `docs/25` §17.15.3 恰好引用过这条空证据——
空证据比没证据更危险，因为它长得像通过。处置共四类，全部按 TDD 先留红再修绿：
(1) 空扫描面必红（REST 两条 BLIND 判定放在 `check()` 层而非只放 selftest；SDL 补 `fields=0` 红；
`samples` 改为回读磁盘核对份数并打印 MISSING/ORPHAN；`verify` 缺语料直接 FAIL 不再自造）；
(2) 参数不得被静默忽略（`conformance` 的 manifest/selftest/clitest/fingerprint 多给位置参数即 exit=2，
`sdl` 收到任何仓库根参数即 usage 红）；
(3) 证据不得写进被审计的面（`_corpus_target` 拦住把语料落在仓库内的调用——本轮自己的 clitest 探针
`samples a b` 曾往 `hsf-ias/a/` 写出 56 个文件，使 `static_gate` 的 `files` 从 226 涨到 282，已清理并复测回 226）；
(4) 把这些钉成永久断言（REST selftest 13→15 例、`clitest` 19→26 例），**未**另开一个「检查检查器的工具」。
本轮不新增对外契约、不动平台常量，伙伴义务不变（伞形边界同 ADR-HSF-029）。未闭合：BLIND 只判全空面，
「扫到 1 条但本该 40 条」这类残面需运行时 OpenAPI/supergraph 对账（G-19，需平台 owner 联调窗口）；
`samples` 的 accepted/duplicates/rejected 份数仍是常量；`supply_chain.py` 无 `check` 模式。
详见 `docs/25` §17.16、ADR-HSF-040。

第九件是**MQTT 主题面的三方一致**（第十四轮新增，ADR-HSF-041）：G-17 在前两轮只闭合了 GraphQL SDL 与 REST 端点两半，第三半（主题面）此前只存在于两份人写的东西之间——`docs/07` §2.1 的主题表与 `hsf-ias/k8s/30-mqtt.yaml` 的 mosquitto 授权块，加上代码里三个 `TOPIC_*` 常量。本轮把它写成退出码：

(1) 三面各从真实来源读取（AST 读常量、授权块按 `acl` 键解析且注释行不算、文档面按正则抓形串再走**正向排除**——能在仓库里解析成路径的、带源文件扩展名的、只有两段的命名空间词，都计入 `dropped` 而不是当成主题）；
(2) 例外只有两条路且两条路自身被审：契约声明 `acl: closed`（随后由 `E_MQTT_CLOSED_CLAIM` 管住文档措辞）或台账 `kind: not-a-topic`（同时豁免假主题与它带出的命名空间，免得台账变成越补越红的洞）；
(3) 安全优先的判定：`E_MQTT_ACL_OPEN_CONTRADICTION` 盯「声明 closed 却出现可匹配的 read/write 行」——这正是下行通道在 ADR-HSF-030 转 Accepted 之前最不该出现的形态；`E_MQTT_NS_UNDECLARED` 是 ADR-HSF-029 伞形边界的机器看门人，外部方案想在 HSF 的 broker 上另起一段命名空间，必须先在契约里写明理由与可回溯引用；
(4) 三面任一为空必红（接第十三轮 ADR-HSF-040 口径），且**夹具自身也是门禁**：本轮第一版 selftest 用 `root.joinpath(*REL, "k8s")` 建目录，`REL` 被当成字符序列拆开，契约与授权文件从未写进合成仓库 → `FAIL cases=25 violations=12`；修好后加「夹具非空」断言，哑夹具比哑门禁更隐蔽。

本轮**改文档不放宽规则**：`docs/28` TB-3 的假上行（该命名空间 `acl: closed`、恒关不放开）就地改回真实上行，报告与 ADR 里凡写下已关闭主题的行都补上事实性关闭措辞，而不是给任何文件开后门。详见 `docs/25` §17.17、ADR-HSF-041；真机语义（broker 匹配、QoS/retain、`%u` 展开）不在本门禁射程内，登记 **G-20**。
第十件是**调用形状即契约**（第十五轮新增，ADR-HSF-042）：第九件交付后先回头审上一轮那句话——「非法参数即 exit=2」到底在哪几个门禁里成立。取证脚本把每个已发布模式用「模式名 + 一个无意义参数」实跑，结果 `conformance.py`/`supply_chain.py` 是 exit=2，而 `doc_surface.py`/`mqtt_topic_check.py`/`rest_contract_check.py` 的 `selftest DUMMY_VALUE` 全部 exit=0（`hsf-ias/logs/arg_matrix_r15.txt`，`cases=7 silent_ignore=3`）。静默忽略的参数等于「CI 里怎么写都绿」，与第九件的假上行同类。处置三条：上界从工具自身已广告的 `ARG_HINTS` 方括号个数推导（不新写平行规格，避免同一上界两处不同源）、守卫放在 `main()` 模式分派之前、三个工具 selftest 各加实跑断言；反证是把守卫改成永假后三者全部 exit=1（`hsf-ias/logs/vac/`）。上界仍源自文案、shell 侧与 argparse 类工具未统一，登记 **G-21**；详见 `docs/25` §17.18、ADR-HSF-042。本轮同样**未新增任何运行时代码、未动阈值与授权面**。
第十一件是**门禁的环境前提自证**（第十六轮新增，ADR-HSF-043）：本轮不是回头补上轮的引用偏差，而是撞上同型事故的第三次——`bash scripts/ci.sh all` 不带 `PYTHON=` 时在 land 服务 collection 阶段抛 `MissingArgumentsAnnotationsError`（`hsf-ias/logs/ci_r16_all.txt`），同一棵树带 venv 解释器 exit=0。取证显示这台机器**一个包都不缺**：系统解释器上 `strawberry-graphql 0.327.7 / pydantic 2.13.4 / pytest 9.0.3` 全在锁外（`==0.254.1 / ==2.10.6 / ==8.*`），所以「能否 import」的体检无效，只有逐条核版有效。处置：新增 `scripts/ci_env.py`（锁面实读并展开 `-r`、PEP 503 规范化包名、`==X`/`==X.*` 两种语义、其余写法判红不猜），`ci.sh` 显式选解释器并导出 `CI_ENV_SOURCE`，`run_env` 前置于模式分派。同一轮把第十五轮两个一次性取证脚本升格为门禁（`scripts/table_audit.py`、`scripts/arg_probe.py`）并接进 `ci.sh static`——升格时它们先抓到了我自己：`E_MODE_UNDOCUMENTED` 三条（新工具的调用式没写进文档）与一次**自指递归**（探针扫探针 → 1939 个 python 进程），前者按「补文档不放宽规则」处置，后者加「不扫自身 + `HSF_ARG_PROBE_DEPTH>=1 即 exit=3`」两道守卫并各带夹具断言。未闭合：锁 vs 制品、Python 版本基线、runner 指派（**G-22**）与 shell 侧参数纪律（**G-21** 剩余半边）。修复后复跑为**不带 `PYTHON=` 的裸命令 exit=0**（文档回写后最终复跑 `hsf-ias/logs/ci_r16_final_all.txt`，首次转绿 `logs/ci_r16_bare3.txt`：`chosen_by=project-venv`、static `files=231`、unit 858 passed、契约两段 `violations=0`、partner 五命令全 PASS、基线指纹 `df647b45…` 未变）；同一轮 `table_audit.py check` 的第一次全仓运行把本轮自己的 docs/28 回写判红（AB-30/AB-31 两行 `||` 分隔 → 6 格，且 AB 登记表被一处空行切成两张表），逐行取证见 `hsf-ias/logs/rowdiag.out`，按「改文档不改口径」处置——这条残留纪律（表不得被空行切分，否则多数派随切法而变）与 G-21/G-22 一起登记在 `docs/25` §17.19.5。
## 7. 外部输入需求与不可关闭门禁（保持 docs/25 §16.3 口径）

第十二件是**shell 入口纪律**（第十七轮新增，ADR-HSF-044）：补齐 §17.19.5 留给本轮的 G-21 剩余半边时，抓到的不是文案漂移而是安全入口——`hsf-ias/scripts/` 八个脚本里除 `dep-device.sh` 外没有一个读 `$#`，于是 `bash scripts/deploy.sh --dry-run` 与不带参数是同一件事：真的 `kubectl apply` 全量清单、真的删旧 Deployment、真的滚动更新（`gen-secrets.sh --rotate` 真的写新口令、`seed_sim.sh --dry-run` 真的写时序读数）。处置是新增离线门禁 `scripts/shell_surface.py`：脚本复制进 `mkdtemp` 沙箱执行，16 个副作用工具由 PATH 前置替身接管，**绿＝在假工具面前也没往前走一步**；七个脚本补 fail-closed 入口守卫（未广告参数 → 用法 + `exit 2`，用法文案写清“本脚本不支持 dry-run 旗标”而非假装支持），`ci.sh` 另加 `$#>1` 拒收与 `HSF_PROBE=1 → exit 3`。门禁自己也被环境咬过一次：裸 `bash` 解析到 WSL 桥接壳（带 rancher-desktop 发行版 rc=1 报错），当时五个夹具全红，看着像脚本有问题，实际是“壳起不来”被误读成“脚本拒收了参数”——现在 `resolve_bash()` 必须先跑通 `printf ok`，一个都不通则判 `E_SH_NO_SHELL` 而不是 0 违规。证据链：真树红基线 `hsf-ias/logs/shell_check_r17_red.txt`（`violations=7`）→ 守卫后 `logs/shell_check_r17_green.txt`（`OK … violations=0`）→ 真树直跑 6 个脚本 `--dry-run` 全 `exit=2`；反证四份 `logs/vac3/shell_surface_*.out`每条把对应夹具用例判红，并留下一条方法教训：变异锚点必须写成永假式（`if not []:` 恒真是反向加强）。未闭合：`ARG_HINTS` 仍是 arity 上界的唯一来源、`sdl_contract_check.py`/`static_gate.py` 的模式仍走 argparse `choices`（G-21），真机调用矩阵属 G-20。

第十三件是**门禁自证覆盖**（第十八轮新增，ADR-HSF-045）：本轮把第十七轮那句「没跑过的命令不是门禁」掉头指向门禁自己——`static_gate.py` 是全仓规则最多的一把（22 条），却从没被证明过「每一条都能变红」。现在它用 AST 从自己源码里读出规则名，对一座故意损坏的夹具仓库逐条要求命中，`fired=21` + `BLIND_RULES` 一条 + 空目录用例把缺口说清楚；「扫描面为空」第一次成为写死的判红分支，因为第十三轮那次红来自别的规则巧合。本轮另外三条现学：`--root .` 被自己的 arity 守卫误判（旗标取值当成位置参数）、`selftest` 因未捕获的 `SystemExit` 整体蒸发且零输出、以及永假的守卫会让自证无限自我调用（上界守卫同时是递归边界）。顺带抓到的真红是 `❌ SUPPLY-CHAIN BLOCKED: sast`：ioredis 夹具字面量在检测器源码里同样是命中——处置是精确到行的分诊台账（`contains` 支持一组标识符且全部命中才算）加一条新规则：**一轮都不命中任何发现的台账条目按阻塞处理**，静音面不得无人使用地留在台账里。

本轮**没有**、也**不能**关闭的门禁（需外部输入或授权窗口）：R-19 真实设备、R-23 browse p95（阈值冻结不得放宽）、
R-28 retention（共享监控栈 owner）、R-29 气象源（CMA 申请与字段映射）、R-30 遥感资产（CDSE token + 项目内绝对路径）、
≥5,000 rows/s 写入、WP-8 凭据轮换窗口。

新增登记：

- **R-33 演示种子口令处置**（本轮 SAST 分诊产生）：`services/iam/app/repo.py:13 DEFAULT_PASSWORD`
  为 docs/04 §9.1 冻结的演示口令。生产放行前须改为部署期 env 注入并轮换 15 个演示账号，
  由 iam 业务 owner 签字；在此之前该项在供应链证据中保持 `accepted-risk / ownerReviewRequired`。
- **R-34 发布证明工具缺口**：`trivy/grype`、`cosign/gpg`、`pip-audit` 未在安装环境提供 →
  image/sign/sca 记 SKIP，需平台 owner 指定发布机与工具来源（内网离线包）。
- **R-35 CI runner/provider 未指派**：`ci/pipeline.yaml` 是 provider-neutral 模板，
  runner、产物存储、审批人未定；本文件不假定任何外部托管 CI。
- **R-36 安全与隐私验证缺口**（`docs/28` §6 的 G-04/G-15 派生，2026-11-30 第三轮登记）：
  渗透测试、DPIA 与字段级敏感标注、`docs/03` §5.7 权限矩阵的全组合回归（G-10）均未执行。
  `docs/28` 只完成"威胁建模 + 既有代码/用例能否对上"，**建模不等于验证**：
  该项需安全 owner 排期与授权，代码侧不得以"已有单测"替代，也不得由本文件推断为已满足。
- **R-37 告警状态推进端点的交付阶段矛盾**（第十二轮 `rest_contract_check.py` 首轮命中，2026-11-30 登记）：
  `POST /sim/alerts/{id}/transition` 被 5 处文档写过而代码从未注册，且 `docs/03`（冻结为二期 P2）、
  `docs/05` §7.1 端点 6（二期实现）、`docs/07`（二期**不实现**，避免双入口，人工闭环列三期）三处口径互斥。
  现登记在 `hsf-ias/contracts/rest_doc_only.json`（`kind=deferred`，`ref=A-05-2`）使门禁可读地表达"当前不存在"，
  但**门禁与台账都不替产品决定它将来要不要存在**：需产品 + 集成 owner 三选一并留下裁定（实现 / 废止并从
  `docs/05` 端点表移除 / 继续冻结且统一到同一阶段），裁定后同步修订三处文档与台账。未裁定前接入方不得据此端点排期。

## 8. Phase H：复核触发器与回退

| 触发 | 动作 |
|---|---|
| 任一伙伴产品 charter 获批（owner+许可+预算齐） | 更新 §5 状态列；按 §6 工具包六件（含 `ci.sh contract` + `ci.sh partner`）+ `docs/28` TB-1 滥用场景做 conformance；先影子/只读再接告警 |
| ADR-HSF-030 转 Accepted（HAZOP+HIL+现场 owner） | `ACTUATION_ACCEPTED` 翻真需另附实施记录；`hsf/cmd` ACL 开通需 ADR-018 同类评审 |
| 依赖清单或 Secret 键变更 | 按 `CONVENTIONS` §2.20 先出 ADR；`ci.sh supply` 的 sbom 差异即证据 |
| 发布窗口完成 image/sign | 把 SKIP 换成真实结果并重跑 `STRICT=1`，否则不得放行 |
| 回退 | 本轮全部为本地工件（新增文件/清单收敛），无运行时耦合：删除对应文件或还原 manifest 即回退 |
