# HSF 架构决策记录（ADR）索引

> 依据：`hsf/docs/02-技术选型与总体架构.md` §9"架构治理"（目录承诺：编号 HSF-001 起步、§3 即 ADR 正文、
> 正式目录在实施期建库——本目录即该承诺的落地，2026-11-14 由 R-17 建库）。
> 体例：背景 / 决策 / 影响 三要素为最低要求（迁移登记件补"状态"共四要素），格式对齐 docs/02 §3
> （状态/背景/决策/理由/备选与不选理由/影响与限制/演进触发器/验证方式）与 DV-IAS `docs/adr/` 惯例。

## 1. 治理规则（激活条款，R-17 收口写入）

| 规则 | 内容 |
|---|---|
| 触发器（docs/02 §9 冻结，三项任一发生 → **先出 ADR 再实施**） | ① 新增有状态服务；② 跨子图新实体；③ NodePort 变更 |
| 契约冻结 | SDL（docs/05）+ DDL（docs/04）+ 状态机转移表（docs/03 §6）为唯一事实源，改动必须走 ADR |
| 编号 | 顺序递增不复用；**编号空缺如实保留**（见 §3 缺号说明），禁止倒序补位 |
| 审查对象 | 冻结清单增补（Secret 键/env/端口/DDL）、推翻既有 ADR、跨服务语义重载（如 alert_record 字段重载） |
| 存量豁免 | 差异声明 / manifest 头注 / 复核附录记载不替代 ADR——自本目录建立起一律以 ADR 留痕 |

## 2. 目录文件索引

| 编号 | 标题 | 状态 | 文件 |
|---|---|---|---|
| ADR-HSF-001 | GIS：TiDB 存 GeoJSON + 前端纯 SVG 渲染 | 已采纳 | `ADR-HSF-001-gis-tidb-geojson-svg.md` |
| ADR-HSF-002 | 时序：TiDB hsf_ts（不引 TimescaleDB/TDengine） | 已采纳（部分被 016 系列 Rejected→见 018 注记） | `ADR-HSF-002-timeseries-tidb.md` |
| ADR-HSF-003 | sim 独立 REST 服务（非 GraphQL 子图） | 已采纳 | `ADR-HSF-003-sim-rest.md` |
| ADR-HSF-004 | 一期无消息队列：Outbox 表 + 联邦引用 | 已采纳 | `ADR-HSF-004-outbox-no-mq.md` |
| ADR-HSF-010 | 三库分离 + hsf_app/hsf_ro 双账号 | 已采纳 | `ADR-HSF-010-three-databases.md` |
| ADR-HSF-011 | 命名空间/端口/NodePort 冻结 | 已采纳 | `ADR-HSF-011-namespaces-ports.md` |
| ADR-HSF-012 | 镜像仓库与 BASE 镜像 | 已采纳 | `ADR-HSF-012-image-registry.md` |
| ADR-HSF-013 | 缓存独立集群 hsf-redis 3 节点 | 已采纳 | `ADR-HSF-013-redis-cluster.md` |
| ADR-HSF-014 | 联邦实体四件套跨子图同名 | 已采纳 | `ADR-HSF-014-federation-entities.md` |
| ADR-HSF-015 | 依赖锁定版本 | 已采纳 | `ADR-HSF-015-dependency-pins.md` |
| ADR-HSF-016 | rs 遥感合成样本源（V-2 红线） | 已采纳（存量补立，决策日 2026-11-08） | `ADR-HSF-016-rs-synthetic-source.md` |
| ADR-HSF-017 | uplink 契约化 stub 上报（V-3 红线） | 已采纳（存量补立，决策日 2026-11-08） | `ADR-HSF-017-uplink-stub.md` |
| ADR-HSF-018 | mosquitto 最小授权 sim/iot 读写分离（R-20） | 已接受 | `ADR-HSF-018-mosquitto-minimal-acl.md` |
| ADR-HSF-019 | JWT 寿命 2h（R-08 决策 A） | 已采纳 | `ADR-HSF-019-jwt-ttl-2h.md` |
| ADR-HSF-020 | 设备接入框架正式编号 D-08-4 + deviceCode S 前缀契约回写（R-16） | 已采纳 | `ADR-HSF-020-device-code-s-prefix.md` |
| ADR-HSF-021 | NDVI 预警 trig_time 地块序号微秒偏移（R-13 方案 b） | 已采纳 | `ADR-HSF-021-ndvi-trig-time-offset.md` |
| ADR-HSF-022 | SM4 字段加密密钥外置与轮换（R-06） | 已采纳 | `ADR-HSF-022-sm4-field-key.md` |
| ADR-HSF-023 | 运行时密钥治理：真值出库 + fail-closed + prod/dev 分值（R-07） | 已采纳 | `ADR-HSF-023-secret-governance.md` |
| ADR-HSF-024 | 上报 payload 空间矢量增强 geoWkt + schemaVersion 1.2（R-24） | 已采纳 | `ADR-HSF-024-payload-geowkt-v1.2.md` |
| ADR-HSF-025 | 限流滑动窗口可选演进 RATE_MODE2（R-25） | 已采纳（默认仍固定窗口） | `ADR-HSF-025-ratelimit-sliding-window.md` |
| ADR-HSF-026 | GraphQL 深度/复杂度护栏（推翻 D-05-8，R-26） | 已采纳 | `ADR-HSF-026-query-depth-guard.md` |
| ADR-HSF-027 | JWT RS256 非对称签名演进（R-31） | 已采纳（HS256 兼容开关保留） | `ADR-HSF-027-jwt-rs256.md` |
| ADR-HSF-028 | sim tick v1.1 混合响应/发布池/单调时钟 | 已采纳；2026-11-29 多副本实现补强尚未部署 | `ADR-HSF-028-sim-tick异步化契约v1.1.md` |
| ADR-HSF-029 | HSF 产品边界与共享底座集成模式 | 已采纳（方向由 2026-11-29 用户明确；集成接口逐项目审查） | `ADR-HSF-029-product-boundary-and-integration.md` |
| ADR-HSF-030 | 水肥执行下行安全架构门禁 | Proposed；`hsf/cmd` 保持关闭 | `ADR-HSF-030-water-control-safety-gates.md` |
| ADR-HSF-031 | Sentinel-2 L2A 真实影像与地理参考 ingest | Proposed；需授权影像/对象存储/CRS 实测 | `ADR-HSF-031-sentinel2-geospatial-ingest.md` |
| ADR-HSF-032 | sim 多副本扩展与吞吐测量正确性 | 已采纳方向；工作区实现未部署/验收 | `ADR-HSF-032-sim-multi-replica-throughput.md` |
| ADR-HSF-033 | 依赖锁定单一来源（修订 015 落地口径） | Proposed；`land/project` 裸名依赖已收敛，sbom unpinned=0 | `ADR-HSF-033-dependency-single-source.md` |
| ADR-HSF-034 | 供应链出证门禁与分诊台账（self-proving gate） | Proposed；本地已实现并出证，image/sign 仍 SKIP（R-34） | `ADR-HSF-034-supply-chain-evidence-gate.md` |
| ADR-HSF-035 | 多角色主体的数据范围解析取最宽持有角色 | Proposed；规则已收敛为 `hsf_common/scope.py` 单一来源（land/project/facility/iot 四处副本归一），静态门禁加『角色解析单一来源』项，385 条用例，待 owner 认可 | `ADR-HSF-035-multirole-scope-resolution.md` |
| ADR-HSF-036 | 分页与时间窗输入的边界钳制收敛为单一来源 | Proposed；2026-11-30 工作区落地 `hsf_common/paging.py::clamp_page`，11 处列表调用点归一（含 rs/uplink 两处**原本完全不钳**的全表拉取面），`_to_dt` 改为真实日期校验 + 偏移量归一；静态门禁加『分页钳制单一来源』项，iam 审计查询面 54 例闭合 G-10，待 owner 认可 | `ADR-HSF-036-paging-and-time-window-single-source.md` |
| ADR-HSF-037 | SDL 契约一致性门禁（docs/05 ↔ 子图实际 schema） | Proposed；2026-11-30 工作区落地 `scripts/sdl_contract_check.py` + `ci.sh contract`（并入默认 `all`）+ `ci/pipeline.yaml` 的 `contract` stage。首次盘点命中 `auditLogs(userId)` 入参 `String↔ID` 漂移与 12 处 `page/size` 可空性漂移；实体侧 `AuditLog.userId` 同型漂移在解析器补上单行 `type` 展开后才进入比较面（漏检比误报更危险）。最终 2 处代码改判 `String→ID`、12 处 `page/size` + 1 处 `Workorder.reporter` 文档改判；根字段与 enum/input 双向穷尽（37 成员），实体按文档节选口径；网关 supergraph 组合未验（`docs/28` G-17） | `ADR-HSF-037-sdl-contract-consistency.md` |
| ADR-HSF-038 | 伙伴沙箱 conformance（`scripts/conformance.py`） | Proposed；2026-11-30 工作区落地 `conformance.py` 四模式（manifest / fingerprint / selftest / check）+ `ci.sh partner` 第五段 + `ci/pipeline.yaml` `partner-conformance` stage + `contracts/partner_event_v1.0.baseline.json`（fingerprint `df647b45944e845a…`）。首次运行命中契约发布面缺陷：`ERROR_CODES` 里 `E_TYPE_evidence`/`E_LEN_parcelCode` 两个码**无任何 raise 站点**（实际抛 `E_EVIDENCE_TYPE`/`E_LEN_parcel_code`），删除死码 60→58 并加 AST 双向核对；另登记两条限制 `HSF-LIMIT-01`（`sensor_code` 先截断再断言宽度→名长 41 的同前缀主体投影碰撞）与 `HSF-LIMIT-02`（`E_PROJ_RANGE` 在 confidence 属于 0~1 域内按构造不可达）。刻意不改 raise 站点以免破坏伙伴已持有的向量期望值。`check` 模式尚无真实伙伴样本对跑（`docs/28` G-18）。**第十三轮补**：`samples` 改为回读磁盘核对份数、`verify` 缺 `expected.json` 直接判红不再自造语料、四模式严格拒参、语料落点受 `_corpus_target()` 约束（ADR-HSF-040） | `ADR-HSF-038-partner-sandbox-conformance.md` |
| ADR-HSF-039 | REST 发布面↔文档一致性门禁（`scripts/rest_contract_check.py` + 受审台账） | Proposed；2026-11-30 第十二轮落地 308 行工具：AST 实读各服务路由装饰器（**不 import 服务**，需要环境才能跑的不配当门禁）、按 FastAPI 语义逐段通配匹配、六条判定双向对账（文档写了未注册 / 路径对动词错 / 注册了无人公开 / 台账失效 / 台账引用查不到 / 台账条目无人提及）。例外只能进 `hsf-ias/contracts/rest_doc_only.json` 且**台账本身被审**。首轮（台账为空）`violations=6` 全为真：告警状态推进端点被 5 份文档写过而代码 0 条路由（`docs/03`/`docs/05`/`docs/07` 三处阶段口径互相矛盾 → 升级 **R-37**，门禁不代为拍板），另有一条已注册兼容别名从未进过任何 `docs/**`。同轮把 `doc_surface.py` 被检工具名单改为 `scripts/*.py` 自动发现，闭合"漏登记即静音"。现测 `selftest cases=13`、`check routes=33 doc_pairs=30 ledger=1 files=59 violations=0`；红证明 `violations=2 → 3 → 0` 且台账 sha256 前后一致。剩余：参数/响应/鉴权/错误码、MQTT 主题面、supergraph 组合（G-17）。**第十三轮补**两条空扫描面判定 （`E_REST_BLIND_ROUTES`/`E_REST_BLIND_DOCS`，见 **ADR-HSF-040**）后判定为八条，现测 `selftest cases=15`、`check routes=33 doc_pairs=30 ledger=1 files=60 violations=0` | `ADR-HSF-039-rest-surface-contract.md` |
| ADR-HSF-040 | 门禁自身的扫描面与参数纪律（空面必红 + 参数不得被静默忽略 + 证据不得落进扫描面） | Proposed；2026-11-30 第十三轮落地。触发点：把 `ci.sh` 八条命令逐条指向一个不含 HSF 树的仓库根复跑（`hsf-ias/logs/gate_blind_matrix.txt`）得到的假绿矩阵——`rest_contract_check check` 全空面 exit=0、`sdl_contract_check.py <路径>` 静默吞参数后照常 `OK subgraphs=4`、`conformance samples` 无条件 return 0、`verify` 缺 `expected.json` 时现场重造语料再自验；同轮表格审计脚本报出 `TOTAL_BAD 0 files_checked=0` 且 exit=0。处置四类：REST 两条 `E_REST_BLIND_*`（放 `check()` 层而非只放 selftest）、SDL 非法位置参数 exit=2 + `fields=0` 红、`conformance.py` 新增 `_corpus_target()`（起因：本轮自己的 clitest 探针往仓库内写出 56 个语料文件，`files` 226→282）+ `samples` 回读磁盘 + `verify` 缺语料即 FAIL + 四模式严格拒参、把这些钉成永久断言（REST 13→15 例、`clitest` 19→26 例）。**未**另开「检查检查器的工具」。未闭合：只判全空面，「扫到 1 条本该 40 条」的残面需运行时 OpenAPI/supergraph 对账（`docs/28` **G-19**）；`supply_chain.py` 无 `check` 模式不在同构覆盖内 | `ADR-HSF-040-blind-surface-and-argument-discipline.md` |
| ADR-HSF-041 | MQTT 主题面是第三张契约面（`scripts/mqtt_topic_check.py` + `contracts/mqtt_surface.json`） | **Proposed**（2026-11-30 第十四轮落地，待平台 owner 认可）。三面离线对账：AST 实读 `TOPIC_*` 常量、`k8s/30-mqtt.yaml` 的 mosquitto `acl` 块、文档里全部 `hsf/…` 形串；11 条判定含`E_MQTT_ACL_OPEN_CONTRADICTION`（声明 closed 却出现可匹配的 read/write 行 = 下行通道最不该有的形态）与 `E_MQTT_CLOSED_CLAIM`（已关闭命名空间的主题缺关闭标记 → 影子层不得被读成已上线）。首轮真红 `violations=10`：`docs/28` TB-3 把上行写成 `hsf/data/#`（该命名空间 `acl: closed`、broker 不放开），代码与 ACL 实际都是 `hsf/sensor/…`——**改文档不放宽规则**。两处同形串（磁盘路径 `/opt/hsf/data/sentinel2`、`cut -d: -f1 passwd` 的用户名并列）按正向排除规则处理并留 `dropped` 计数，台账 `kind: not-a-topic` 登记且自身被审。本轮另抓到**哑夹具假绿**：`joinpath(*REL, …)` 把字符串拆成单字符目录，契约与 ACL 从未写进合成仓库 → `FAIL cases=25 violations=12`；修后加「夹具非空断言」。现测 `selftest PASS cases=32`（第十四轮 29 + 第十五轮参数纪律 3）、`check OK topics=3 events=1 ns_roots=1 acl=4 acl_sys=1 namespaces=4 ledger=1 violations=0`。未覆盖：真机匹配语义/QoS/retain/`%u` 展开（**G-20**，需维护窗口与 broker 凭证）、payload schema | `ADR-HSF-041-mqtt-topic-surface-gate.md` |
| ADR-HSF-042 | 参数个数也是契约：无参模式多带参数必须 exit=2（`arity_error()` 由 `ARG_HINTS` 同源推导） | **Proposed**（2026-11-30 第十五轮落地）。取证 `hsf-ias/logs/arg_matrix_r15.txt`：`conformance.py`/`supply_chain.py` 三模式已 `exit=2`，但 `doc_surface.py`/`mqtt_topic_check.py`/`rest_contract_check.py` 的 `selftest DUMMY_VALUE` `exit=0`＝**静默忽略**，绿灯不再等于「按广告的调用形状跑过」——AB-27/ADR-HSF-040 那条纪律只落了一半。处置：上界从既有 `ARG_HINTS` 的方括号个数推导（不再新写一张平行规格），守卫放在 `main()` 分派之前，删除 `mqtt_topic_check.py` 中 `check` 分支的局部 `len(argv) > 3`（同一上界不得两处）；三个工具 selftest 各 +3 例，含**实跑 `main()` 断言 exit=2**（只测纯函数不算门禁）。反证：把守卫改 `if False:` 后三者全部 `exit=1`（`hsf-ias/logs/vac/`）；修后探针 `silent_ignore=0`。未闭合：文案与规格仍同源于文本、shell 侧未纳入、`sdl`/`static` 的 argparse 模式未统一改造（**G-21**） | `ADR-HSF-042-arg-arity-single-source.md` |
| ADR-HSF-043 | 门禁的环境前提必须自证：解释器逐条核对锁定依赖，`ci.sh` 显式选择并声明选择理由 | **Proposed**（2026-11-30 第十六轮落地）。同型事故第三次：裸 `bash scripts/ci.sh all` 在 land 服务 collection 阶段抛 `MissingArgumentsAnnotationsError`，同树带 venv 解释器 exit=0。取证关键：**本机一个包都不缺**（系统解释器 `strawberry 0.327.7 / pydantic 2.13.4 / pytest 9.0.3`），偏离的只是锁外版本——所以「能否 import」的体检无效，必须按锁逐条核版。新增 `scripts/ci_env.py`（六条判定：`E_ENV_PIN_MISMATCH`/`E_ENV_MISSING`/`E_ENV_SPEC_UNSUPPORTED`/`E_ENV_NO_LOCK`/`E_ENV_BLIND_VERSIONS`/`E_ENV_SHADOWED`；锁面实读并展开 `-r`；`==X` 字面相等、`==X.*` 前缀相等、其余判红不猜）；`ci.sh` 解释器优先级 `PYTHON`→`VIRTUAL_ENV`→项目 venv→`python` 且 `run_env` 前置于分派。同轮把 `table_audit.py`/`arg_probe.py` 从一次性取证脚本升格为门禁，期间撞到**自指递归**（探针扫探针 → 1939 个进程），加「不扫自身 + `HSF_ARG_PROBE_DEPTH>=1 即 exit=3`」两道守卫。未闭合：锁 vs 制品（无哈希/验签，R-34）、未核 Python 版本（**G-22**）、shell 侧参数纪律（**G-21**） | `ADR-HSF-043-gate-environment-self-attestation.md` |
| ADR-HSF-044 | shell 入口的未广告参数必须 fail-closed：未广告参数 → 用法 + `exit 2`，且发生在触达副作用工具之前 | **Proposed**（2026-12-02 第十七轮落地）。补 G-21 的 shell 半边时抓到的不是文案漂移而是安全入口：`hsf-ias/scripts/*.sh` 八个脚本除 `dep-device.sh` 外无一读 `$#`，于是 `deploy.sh --dry-run`＝真部署、`gen-secrets.sh --rotate`＝真写新口令、`seed_sim.sh --dry-run`＝真写时序读数、`ci.sh static --only land`＝跑完整段。处置：新增离线门禁 `scripts/shell_surface.py`（沙箱 + 16 个副作用工具替身，七条判定含 `E_SH_NO_SHELL`，绿＝在假工具面前也没往前走一步）+ 7 个脚本 fail-closed 入口守卫 + `ci.sh` 的 `$#>1` 与 `HSF_PROBE=1` 两段守卫。现测：红基线 `violations=7` → 守卫后 `violations=0`、`selftest cases=14`、真树直跑 6 脚本 `--dry-run` 全 `exit=2`、四条单锚点反证各把对应夹具用例判红。未闭合：`ARG_SPEC` 结构化与 argparse 口径统一（G-21）、真机调用矩阵（G-20） | `ADR-HSF-044-shell-entry-arg-discipline.md` |
| ADR-HSF-045 | 每把门禁必须证明自己每一条规则都能变红：规则名从自己源码读、损坏夹具逐条命中、空扫描面显式判红 | **Proposed**（2026-12-02 第十八轮落地）。`static_gate.py` 新增 `selftest`（`rules=22 fired=21`，`BLIND_RULES` 仅「扫描面为空」，由空目录用例单独证明）+ 第 22 条规则「扫描面为空」+ `USAGE_MODES`/`ARG_HINTS`/`ARG_SPEC` 与 9 行参数矩阵；同轮把`supply_chain.py` 的分诊台账升级为「不承重即阻塞」（`_stale_triage`）与 `contains` 全命中语义。现测 `hsf-ias/logs/sg_selftest_r18b.txt`、`logs/arg_matrix_r18.txt`、`logs/vac_r18.py` → `VAC_R18 PASS cases=15`、`logs/vac_r18_stale.py` → `VAC_R18_STALE PASS cases=4`。未闭合：其余七把门禁与 `sdl_contract_check.py`（G-21）**→ 已由 ADR-HSF-046（第十九轮）收口** | `ADR-HSF-045-gate-self-coverage.md` |
| ADR-HSF-046 | 参数界全量结构化（`ARG_SPEC = {mode:(min,max)}`）+ 最后一把无自证门禁（`sdl_contract_check.py`）补齐 | **Proposed**（2026-12-02 第十九轮落地）。ADR-HSF-045「明确未做」两项收口：①七把门禁（`doc_surface`/`table_audit`/`arg_probe`/`ci_env`/`rest_contract_check`/`mqtt_topic_check`/`shell_surface`）+ `conformance.py` 全部从方括号文案迁到结构化 `ARG_SPEC`，`arity_error()` 读 max、`advertised_positional()` 数文案可选参数、selftest/clitest 断言 `max−min == 文案可选数`——结构与文案互相对账；`conformance check` 首次启用下界 `(1,1)`（`<文件或目录>` 至少 1 个是显式契约）。②`doc_surface.py` 升级为 ARG_SPEC 对账器：新判定 `E_ARG_SPEC_MISMATCH`（键≠USAGE_MODES / max−min≠文案 / min>max 任一命中即 `check` exit=1），selftest 24→28 例。③`sdl_contract_check.py` 补 `USAGE_MODES=("check","selftest")` + `ARG_SPEC` + **selftest 15 例**（合成文档+合成子图走同一组 parse/compare：根字段双向穷尽/enum-input 穷尽/实体节选/空面守卫四条口径逐条承重），历史形状 `--quiet` 保持 `exit=0`、多余参数 `exit=2`；接进 `ci.sh contract`（selftest 先于 check），`arg_probe` probes 11→12。现测 `hsf-ias/logs/vac_r19.py` → `VAC_R19 PASS cases=8 violations=0 STRAY=0`、`bash scripts/ci.sh all` exit=0（858 passed、`files=241`、`DOC-SURFACE cases=38 files=63`；终跑原件 `logs/ci_r19_final_all.txt`）。未闭合：真机侧调用矩阵（G-20）、`samples/verify` 下界（默认语料目录裁定） | `ADR-HSF-046-arg-spec-structured-and-sdl-selftest.md` |

## 3. 编号空缺说明（如实留档，禁止补位）

- **HSF-005 ~ HSF-009 无决策内容**：docs/02 §3 仅成文 001~004，§3.5"既定决策登记表"编号固化自
  010 起——005~009 为登记表建立时的跳号空缺，从未承载决策。按"编号顺序递增不复用"规则保留空缺，
  不回填、不复用（避免两份文档对同一编号给出不同语义）。
- **HSF-002 与 ADR-HSF-016 系列的关系注记**：docs/24 §4 R-17 原计划由"TimescaleDB+Mosquitto 引入"
  决策占用 HSF-016（推翻 ADR-HSF-002"不引 TimescaleDB"）。该推翻事实由本目录登记为
  **018 注记 + 002 影响列更新**（"TimescaleDB 已于二期引入，推翻'不引'结论，细节见
  docs/07 §1.2 / CONVENTIONS-P2 T-1/T-2 / docs/24 R-17 现状行"），不再单开编号——二期引入决策
  以差异声明+manifest 头注留痕在先（2026-11-08），按存量豁免口径不倒序补立新编号；本目录建立后
  同类变更必须新开编号（见 §1 审查对象）。
- gw NodePort 30090→30099 顺延（docs/24 R-17 原拟 HSF-017 事项）：实际记录以
  `hsf-ias/k8s/20-services.yaml:6-8` 头注 + docs/16 处 R-16 修复为准（2026-11-07 决策），ADR-011
  影响列同步更新，不倒序补立。

## 4. 迁移登记表（HSF-001~015，从 docs/02 §3/§3.5 迁移，正文见对应文件）

| 编号 | 决策一句话 | 冻结来源（不再论证） |
|---|---|---|
| ADR-HSF-001 | GIS：TiDB 存 GeoJSON + 前端纯 SVG 渲染（vendored 轻量库增强） | `CONVENTIONS.md` §2.12、docs/02 §3.1 |
| ADR-HSF-002 | 时序：TiDB `hsf_ts`（不引 TimescaleDB/TDengine）**[二期已推翻"不引"，见 §3 注记]** | `CONVENTIONS-P2.md` T-1/T-2、docs/02 §3.2 |
| ADR-HSF-003 | sim 为独立 REST 服务（FastAPI，非 GraphQL 子图） | docs/05 §0 D-05-3、docs/02 §3.3 |
| ADR-HSF-004 | 一期无消息队列：领域事件=Outbox 表 + 联邦引用 | docs/02 §3.4、docs/03 §4.6 |
| ADR-HSF-010 | 三库分离 `hsf_md`/`hsf_biz`/`hsf_ts`；账号 `hsf_app`(rw)/`hsf_ro`(ro)；双池 host 同为 `tidb.infra.svc.cluster.local:4000` | `CONVENTIONS.md` §1/§2.9、docs/00 C2 |
| ADR-HSF-011 | 命名空间 hsf-prod/hsf-dev；子图端口 8091~8095；gw 8090+9090；web 80；NodePort gw 30099/web 31210/sim 31211（`ss -tln` 核验，冲突顺延并记录） | `CONVENTIONS.md` §1、docs/00 C6 |
| ADR-HSF-012 | 镜像 `10.167.2.175:30500/hsf/<svc>:<tag>`，BASE=`szxc/base:1.2` | `CONVENTIONS.md` §0/§1、docs/00 C5 |
| ADR-HSF-013 | 缓存独立集群 `hsf-redis` 3 节点（infra，`base/redis:8-alpine`，headless `hsf-redis-h`） | `CONVENTIONS.md` §1、docs/00 C3 |
| ADR-HSF-014 | 联邦实体四件套跨子图同名：`Party`(@key id)/`LandParcel`(@key code)/`FarmProject`(@key code)/`Facility`(@key code)；Schema 显式 types 列表 | `CONVENTIONS.md` §1/§2.4 |
| ADR-HSF-015 | 依赖锁定 `pydantic==2.10.6`、`strawberry-graphql==0.254.1`、`graphql-core==3.2.5` 等（完整清单见 `CONVENTIONS.md` §2.1） | `CONVENTIONS.md` §2.1 |

> 二期/三期增补决策（TimescaleDB/Mosquitto/ratelimit-svc/iot/rs/uplink 引入与镜像 tag 口径）冻结于
> `CONVENTIONS-P2.md` T-1/T-2、`CONVENTIONS-P3.md` U/V/X/Y——以约定文件为冻结源，不逐一拆分 ADR 编号；
> 其后触犯触发器的**行为级变更**自 018 起逐件立卷（018 mosquitto ACL、024 geoWkt、025 滑窗、
> 026 深度护栏、027 RS256）。

## 5. 当前提案与实施跟踪

| 项目 | 状态 |
|---|---|
| ADR-HSF-028 多副本 sim correctness 补强 | ADR 契约已采纳；2026-11-29 工作区补强（时钟租约、unique MQTT client ID、状态路由与正确压力测量）尚未 build/deploy/E2E。实现不得被误记为生产验收。 |
| ADR-HSF-030 水肥控制 | Proposed；真实设备/HAZOP/现场 owner 与急停/override 责任尚未确认，`hsf/cmd` 和 broker ACL 继续关闭。2026-11-30 工作区落地**影子预案层** `services/iot/app/control.py`（16 项 fail-safe 联锁 + 双人审批 + hash-chain 审计，`ACTUATION_ACCEPTED=False`，无任何 transport/broker 依赖，iot 135 passed）；属"设计门禁内的可回退工件"，不构成下发能力。 |
| ADR-HSF-031 Sentinel ingest | Proposed；没有获准影像包、对象存储和目标 CRS/AOI 输入，`geotiff_bands` 仍 placeholder。2026-11-30 补正：`rasterio 1.5.2`（`services/rs/requirements.txt` 已锁定项）装入 `.venv-hsf` 后 rs 套件 **27 passed / 0 skipped**，CRS 感知几何掩膜与 QA 同网格断言均已真实执行——此前"1 skipped / 未获验证"的陈述作废；仍**未部署、无真实影像**，R-30 依旧 blocked。 |
| R-01 性能专项/≥5,000 rows/s | 以 docs/25 §14 状态为准；专用窗口与新版部署/排空/对账未完成。 |
| R-19 真机 | 容器“半实机”不等于现场设备；硬件与现场联调仍 blocked。 |
| R-23 k6 环境治理 | 冻结判据未变；2026-11-29 run p95 未达且发生 HPA/quota 争用。需独占/获批容量窗口后重跑，不能改阈值代替治理。 |
| R-28 retention | Prometheus retention 仍 3d；共享监控栈负责人授权未获，不做 patch。 |
| R-29 气象源 | 本地 adapter 与默认 off；真实数据许可、字段映射、分村坐标、回测与部署尚未通过。 |
| R-33 演示种子口令（ADR-034 分诊派生，2026-11-30） | `services/iam/app/repo.py:13 DEFAULT_PASSWORD`（docs/04 §9.1 演示基线）被供应链门禁记为 `accepted-risk / ownerReviewRequired`，sast 因此停在 WARN。生产放行前须改为部署期 env 注入并轮换 15 个演示账号，由 iam 业务 owner 签字；不得靠加静音豁免关闭。 |
| R-34 发布证明工具缺口 | 安装环境无 `trivy/grype`、`cosign/gpg`、`pip-audit` → image/sign/sca 记 SKIP（STRICT=1 时阻塞，已实测 exit=1）。需平台 owner 指定发布机与内网离线工具包。 |
| R-35 CI runner/provider 未指派 | `ci/pipeline.yaml` 为 provider-neutral 模板（stage/command/artifact/gate + releaseProfile + notCoveredByThisPipeline）；runner、产物存储、审批人未定，不假定任何外部托管 CI。 |
| ADR-HSF-035 解析规则收敛 | 已采纳方向（Proposed 待批）；2026-11-30 工作区落地 `hsf_common/scope.py` + 四域矩阵 385 例 + 门禁项，并修掉 iot 缺 org 时的畸形越权片段。属代码域可交付项，**不代表 owner 已认可该语义裁定**，也不改变 §5.7 未写死的 iam 审计可见边界。 |
| ADR-HSF-036 边界钳制收敛 | 已采纳方向（Proposed 待批）；2026-11-30 工作区落地 `clamp_page` 单一来源 + 门禁项 + `test_audit_access.py` 54 例（含"拒绝的请求不发 SQL"断言）。属代码域可交付项，**不代表渗透测试或可用性验证已完成**（`docs/28` G-15 仍 open），也不改变 R-33 演示口令待轮换。 |
| ADR-HSF-037 SDL 契约门禁 | 已采纳方向（Proposed 待批）；2026-11-30 工作区落地并三处改判（2 处代码 `String→ID`、文档 12 处 `Int→Int!` + 1 处 `Party→Party!`），`ci.sh all` 现为 static+unit+contract+supply 四段（858 passed / drift=0）。属代码域可交付项，**不代表网关 supergraph 组合与已发布客户端回归已完成**（`docs/28` G-17 仍 open），也不代表 `rs`/`uplink` 的 REST 面与 MQTT 面已进入同一比较面。 |
| ADR-HSF-039 REST 发布面↔文档一致性门禁 | 已采纳方向（Proposed 待批）；2026-11-30 第十二轮工作区落地 `scripts/rest_contract_check.py`（308 行，AST 实读路由、逐段通配匹配、不 import 服务）并入既有 `contract` 段（该段现为三命令），六条判定双向对账，例外只能写进 `hsf-ias/contracts/rest_doc_only.json` 且台账本身被审。现测 `selftest cases=13`、`check routes=33 doc_pairs=30 ledger=1 files=59 violations=0`、`bash scripts/ci.sh all` exit=0（`files=226`）。首轮（台账为空）`violations=6` 全为真，属**离线文本对账**：**不代表 REST 参数、响应形状、鉴权与错误码已对齐**，也不含 MQTT 主题面与网关 supergraph 组合（`docs/28` G-17 剩余两半），更不裁定端点该不该做（见 R-37）。**第十三轮补记**：判定由六条增至八条（新增两条空扫描面判定），现测 `selftest cases=15`、`check routes=33 doc_pairs=30 ledger=1 files=60 violations=0`——`violations=0` 从此同时证明扫描面非空。 |
| ADR-HSF-040 门禁自证纪律 | 已采纳方向（Proposed 待批）；2026-11-30 第十三轮工作区落地四类处置（空面必红、非法位置参数 exit=2、语料与证据不得写进被审计的面、判定钉成永久断言），现测 `bash scripts/ci.sh all` exit=0、`files=226`、REST `cases=15` + `files=60`、`clitest cases=26`、`samples files=55 on_disk=55`、858 passed / 0 skipped、基线指纹 `df647b45…` 未变。属**离线门禁加固**：**不代表**残面（扫到 1 条本该 40 条）已覆盖（**G-19**，需平台 owner 联调窗口），不代表端点交付阶段矛盾已裁定（R-37），也不代表任何伙伴已通过自检（G-18）。 |
| ADR-HSF-041 MQTT 主题面三方一致门禁 | 已采纳方向（Proposed 待批）；2026-11-30 第十四轮工作区落地 `hsf-ias/scripts/mqtt_topic_check.py` 与 `hsf-ias/contracts/mqtt_surface.json`，并入既有 `contract` 段（该段现为三工具六命令）。属**离线文本/AST 对账**：证明「文档写过的主题、代码里的模板、broker 授权块」三方互证且已关闭命名空间未被写成可用通道；**不代表**真机 broker 以同一语义匹配（G-20），不代表 QoS/retain/payload schema 已约束，不代表 `hsf/cmd` 下行可用（`ACTUATION_ACCEPTED=False` 未变，本门禁反而把它钉成`E_MQTT_ACL_OPEN_CONTRADICTION`），也不代表气象/遥感/视频等外部方案可以另起命名空间接入——`E_MQTT_NS_UNDECLARED` 即 ADR-HSF-029 伞形边界的机器看门人。 |
| ADR-HSF-042 参数纪律同源 | 已采纳方向（Proposed 待批）；2026-11-30 第十五轮工作区把 ADR-HSF-040 的「参数不得被静默忽略」从 `conformance` 扩到 `doc_surface`/`mqtt_topic_check`/`rest_contract_check` 三个离线门禁，并把断言实跑化。属**门禁自身加固**：不新增对外契约、不动阈值与授权面；**不代表** shell 侧与 argparse 类工具的参数纪律已统一（G-21），也不代表 G-17 的 supergraph 半边已闭合。 |
| ADR-HSF-043 门禁环境自证 | 已采纳方向（Proposed 待批）；2026-11-30 第十六轮在工作区新增 `hsf-ias/scripts/ci_env.py` 并把它接在 `ci.sh` 每个分段之前。属**门禁自身加固**：证明「跑门禁的解释器满足被锁定的依赖」，不新增对外契约、不动阈值与授权面；**不代表**锁文件与交付制品一致（无哈希/SBOM 验签，R-34），不代表 Python 解释器版本已基线化（无 `python_requires`/`.python-version`，G-22），也不代表 runner 已指派（R-35）——它只保证「绿灯出现时，环境是被核对过的那一个」。 |
| ADR-HSF-044 shell 入口纪律 | 已采纳方向（Proposed 待批）；2026-12-02 第十七轮在工作区新增 `hsf-ias/scripts/shell_surface.py`，并给 7 个部署脚本与 `ci.sh` 加上“未广告参数即 `exit 2`”的入口守卫。属**发布/运维面入口加固**：不新增对外契约、不动阈值与授权面，`bash -n` 通过且 0 参数路径逐字未变。**不代表**真机侧已验证（替身面只覆盖 16 个工具，真集群调用矩阵待 G-20 窗口），也不代表 `ARG_HINTS` 已结构化为 `ARG_SPEC`（G-21 剩余）；它只保证“打错一个旗标不再等于变更已发出”。 |
| ADR-HSF-045 门禁自证覆盖 | 已采纳方向（Proposed 待批）；2026-12-02 第十八轮在工作区给 `hsf-ias/scripts/static_gate.py` 加上 `selftest` 与「扫描面为空」判红，并给 `supply_chain.py` 加上分诊台账承重规则。属**质量门禁可信度加固**：不改任何运行时代码、阈值、契约常量与授权面，伙伴契约指纹 `df647b45…` 未变。**不代表**真机侧已验证（自证只覆盖离线夹具面），也不代表其余七把门禁已同样自证（G-21 剩余，**已由 ADR-HSF-046 第十九轮收口**）。 |
| ADR-HSF-046 参数界结构化 + SDL 自证 | 已采纳方向（Proposed 待批）；2026-12-02 第十九轮在工作区把 `ARG_SPEC={mode:(min,max)}` 铺到全部十把 Python 门禁（含 `conformance` 首次启用下界），`doc_surface` 新增 `E_ARG_SPEC_MISMATCH` 对账判定，`sdl_contract_check.py` 补齐命令面自述与 `selftest` 15 例并接进 `ci.sh contract`。属**门禁自身加固**：不改任何运行时代码、阈值、契约常量与授权面，伙伴契约指纹 `df647b45…` 未变。**不代表**真机侧调用矩阵已验证（G-20），也不代表 SDL 的 supergraph 组合半边已闭合（G-17）。 |
| ADR-HSF-047 告警范围单一来源 + 出站守卫 + 超图门禁 + 扫描自证 + 凭据扩面 | 已采纳方向（Proposed 待批）；2026-12-12~13 第二十轮在工作区落地：①sim 四条告警读路由此前只校验登录（任意村账号可读全县告警与统计，**AB-35 真实越权修复**），谓词上移 `hsf_common/alert_scope.py` 单一来源，`scope` 必填、入参只做交集、缓存键带范围摘要，静态门禁两条新判定；②服务端出站取数统一经 `hsf_common/outbound.py`（**AB-39**）；③G-17 ① 离线半边闭合：五子图 SDL 经网关同版组合，`ci.sh contract` 每轮跑（**AB-37**）；④SAST 扫描面三类盲区变阻塞、SBOM 空清单 FAIL、写入口台账机器对账（**AB-36/38**）；⑤凭据扫描形状扩面，R-33 轮换清单修订为 4 处落点（**AB-40**）；⑥rs `jwt_role` 顺序依赖拆除。属**边界收紧 + 门禁加固**：admin 调用形状与响应逐字不变，伙伴契约指纹 `df647b45…` 未变。**不代表**：sim 端点 2/3 权限已裁定（**R-38** 新登记，契约变更待 owner）、REST 鉴权口径已有机器检查、出网隔离已实施（G-02 网络层半边）、网关运行时超图与离线组合一致（G-17 运行时半边）。 |
| R-38 sim 端点 2/3 的范围口径矛盾（ADR-047 登记 pending 裁定，2026-12-13） | `docs/05` §7.1 端点 2/3（`GET /sim/sensors`、`GET /sim/latest`）的权限列为"登录"，而 iot 二期的 `GET /devices` 读同一张 `hsf_biz.sensor` 却按 §2.4 范围过滤——同一份数据两个读面两种口径。`/sim/alerts` 已由 AB-35 收口（§2.4 有告警行），端点 2/3 无 §2.4 行可依，是否收紧属**契约变更**：需产品 + 后端 owner 裁定"维持登录 / 收紧为范围并同步 §2.4 与 §7.1"。裁定前不得把端点 2/3 当作"已按范围收口"引用，也不得为了让口径一致而顺手改实现。**2026-12-13 裁定（随 docs/29/31 批准，设施农业园区管控平台联动）：维持登录**——大屏/机器流量直连场景，范围由前端选择器约束；gh 前缀面独立实现，不经 HSF。 |
| R-39 rs/uplink 读面的范围口径未定义（ADR-047 登记 pending 裁定，2026-12-13） | rs 的 REST/GraphQL 长势与预警查询按 `docs/08` §2.4 为"登录态"（不做村范围过滤——三期契约原文如此，实现一致）；uplink 的 `GET /tasks`、`GET /tasks/{batch}/payload` 同为"登录即可"，payload 含各地块权属人姓名。§2.4 矩阵没有 rs/uplink 行，是否补行并收紧属**契约变更**：需产品 + 数据 owner 裁定。AB-41（rs GraphQL 匿名可达）是**实现缺陷**已修复；本条裁定的是"登录后范围多大"，两者不可混为一谈。**2026-12-13 裁定（随 docs/29/31 批准）：维持登录态**——三期契约原文如此、实现一致；HSF README 已知边界补明示；gh 前缀面同口径。 |
| R-40 新立项"设施农业园区管控平台"的批准与资源（2026-12-13，`docs/26` §6.4 → `docs/29` 立项书） | 文章⑥对照的"独立立项"结论已落成文：`docs/29`（四期分配 34 功能点、八项 HSF 对接契约、风险登记册 R1~R6、owner 填写项**留空即阻塞开工**）。**2026-12-13 用户会话批准：R-40 → Active**，`docs/29` 状态同步转 Active（批准记录见其 §8）。**开工前置条件仍为 docs/29 §7 四项（负责人/团队/预算/代码库）落定**——批准≠开工；落定前可先行的仅为规划工件（平台仓库脚手架与 P1 设计文档草案，无代码无采购）。指标冻结扩展边界已起草 **ADR-HSF-048**（方案 A 隔离/方案 B 白名单汇入/方案 C 拒绝，三选一待批）；**总体设计与 P1 详细设计已成文——`docs/30`**（五级棚体领域模型 DDL、GraphQL 子图×4+REST×3 契约、三条 HSF 对接通道规格、MQTT `gh/#` 前缀与 18 行指标字典、部署形态、CI 骨架含 endpoint_auth_check）；**P1 实施包已成文——`docs/31`**（仓库脚手架目录树、首周任务 W1-1~W1-7 带判据、依赖锁定清单、endpoint_auth_check 设计要点、HSF 侧联动四项含建议裁定：R-38 维持登录/R-39 维持登录态/告警导出桥小增量需 HSF 侧 ADR）。 |
| ADR-HSF-048 指标冻结扩展边界 | **Active——方案 A 隔离不汇入（2026-12-13 用户批准，随 docs/29/31）**（2026-12-13 起草，与 docs/29/30/31 联动）。三方案：A=隔离不汇入（**已勾选**，HSF 冻结面零变更；docs/30 §5 与 docs/31 §5 均按 A 落地）/ B=白名单汇入（需四面同轮改+红绿证明，强制条件四条）/ C=拒绝汇入。平台指标按方案 A 执行（gh_metric 字典表+自有时序），不得向 HSF 写任何新指标；不变量：`hsf/cmd` 恒关、6 类既有指标逐字不变。详见 `ADR-HSF-048-metric-freeze-boundary.md` |
| ADR-HSF-038 伙伴沙箱 conformance | 已采纳方向（Proposed 待批）；2026-11-30 工作区落地五段门禁（static+unit+contract+partner+supply，`files=222`、858 passed、drift=0、selftest `cases=66 violations=0`、published=reachable=58）与四处红-绿注入取证。属**离线契约自检**：不建 receiver、不写库、不开 topic，**不代表任何伙伴已通过接入自检**（`docs/28` G-18 仍 open，需 pilot 样本），也不改变 `docs/05` §12.2 controls 六项与 §12.5 release gate 的启用前提。**第十三轮补记**：`clitest` 19→26 例（参数纪律 + 语料落点 + 空面），`samples` 现测 `files=55 on_disk=55`，`verify` 缺语料现场实测 FAIL exit=1（`hsf-ias/logs/ci_r13_b.txt`）。 |
| R-36 安全与隐私验证缺口（`docs/28` §6 G-04/G-10/G-15 派生，2026-11-30） | 渗透测试、DPIA 与字段级敏感标注、`docs/03` §5.7 权限矩阵全组合回归均未执行。`docs/28` 只完成威胁建模与既有代码/用例对齐——**建模不等于验证**；需安全 owner 排期与授权，不得以"已有单测"替代或据文档推断为已满足。 |
| R-37 告警状态推进端点的交付阶段矛盾（ADR-039 首轮命中，2026-11-30） | 同一端点在 `docs/03` 称"冻结为二期 P2"、`docs/05` §7.1 称"二期实现"、`docs/07` 称"二期不实现"，而代码从未注册该路由（`rest_contract_check.py` 首轮 `E_REST_DOC_ONLY` ×5）。门禁与台账只把"当前不存在"变成可读事实，**不代为决定未来**；需产品 + 集成 owner 裁定"实现 / 废止 / 继续冻结"，据裁定同步三份文档与台账条目。裁定之前任何排期不得把该端点当作可用能力，也不得为了让门禁变绿而删除文档行或把它塞进 `docs/**` 冒充已交付。 |

所有 Proposed 决策需经架构评审/业务及运行 owner 批准后才可转 Accepted；接受仅代表设计批准，不代表实现、上线或现场验收完成。
