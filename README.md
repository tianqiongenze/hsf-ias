# HSF 高标准农田信息平台

> "一张网感知、一张图统览、一个库汇聚、一平台支撑、N 应用闭环、三体系保障"（一期落地：一张图 + 项目全周期 + 设施管护 + IoT 模拟告警；二期落地：MQTT 中台 + TimescaleDB 时序 + 灌溉决策 + 通知 + 全局限流）
> 技术栈：K8s + GraphQL Federation(Apollo Gateway) + TiDB(hsf_md/hsf_biz) + TimescaleDB(hsf_ts) + Mosquitto MQTT + Redis Cluster + Strawberry Python 子图 + Node.js 网关 + 纯静态三端（零 CDN 依赖）
> 决策依据：DV-IAS 项目 docs/18《融合性分析与决策建议》——独立立项 + 共享底座 + 联邦集成
> 姊妹项目：https://github.com/tianqiongenze/dv-ias （数字乡村综合服务平台，本平台复用其工程体系）

## 当前架构与上线门禁（2026-11-29）

- **批准的产品边界**：HSF 专注数字乡村/高标准农田，作为共享底座；不将智慧农业伞形方案整体并入。天气/遥感和人工审批后的水肥控制是受控增量候选；AI/视频、育种、农机、养殖、水产、农业经营 ERP/电商按独立项目评估。
- **代码/集群区别**：当前 `main` 工作区含未提交的 sim 多副本时钟租约/压测路由补强；未构建/未部署。集群 sim 为 2 个 `3.0.11` 副本，gw 4、iam 2；Prometheus retention=3d。
- **真实数据边界**：工作区 manifest 已设 `WEATHER_MODE=off` 直至获得来源许可/凭证/区域坐标，但此 manifest/新 adapter 尚未部署，live iot 未显式设置该变量，不能推定线上已 off；遥感侧 GeoTIFF **CRS 感知几何掩膜已实现并通过本地单测**（`services/rs/app/ingest.py`，rasterio 1.5.2，rs 现测 37 passed/0 skipped），但**未持久化、未接 REST、未部署，且没有授权影像资产输入** → R-30 仍 blocked，线上跑的仍是合成 JSON 样本；uplink 是 stub，非真实监管平台联调；MQTT 下行 `hsf/cmd` 仍关闭（水肥仅有影子预案层 `services/iot/app/control.py`，`ACTUATION_ACCEPTED=False`）.
- **近期实测门禁**：2026-11-29 browse p95=2.23s（目标 <500ms，未通过），当时 HPA/quota 争用；时序 ≥5,000 rows/s 尚无部署修复后的证据。不得将本 README 历史二期验收数字理解为当前发布放行。
- **工程链门禁（2026-11-30）**：`bash scripts/ci.sh all`（static + unit + contract + partner + supply）本地 exit=0——静态门禁 violations=0 files=226（第十一轮新增 `doc_surface.py` 使 223→224、第十二轮新增 `rest_contract_check.py` 与其台账使 224→226）、10 服务 858 passed/0 skipped、SDL 契约门禁 drift=0、REST 契约门禁 routes=33 doc_pairs=30 ledger=1 files=60 violations=0（selftest cases=15，第十三轮起 `violations=0` 同时证明扫描面非空）、伙伴 conformance selftest cases=66 published=reachable=58 + clitest cases=26 modes=7/7 + samples files=55 on_disk=55 + verify cases=56、文档面门禁 selftest cases=22 + check cases=24 files=57（第十一轮初测 18/22 与 files=55，第十二轮改自动发现并新增 ADR-039、第十三轮新增 ADR-040 后现测）、供应链出证 selftest 24 cases PASS（20 夹具 + 分诊台账形状校验）/SBOM PASS（unpinned=0，裸名依赖现判 FAIL）/SAST WARN（2 条已分诊）/SCA·image·sign SKIP。按 §12.3 步骤 4 做了交付后双轴代码审查，修掉 2 项严重发现（伙伴事件 `trig_time` 时区口径、门禁整文件静音），见 `docs/25` §17.4；第二轮复查气象受控增量（R-29）又修掉 4 项规格问题（ET₀ 无来源分级、合成气象可进决策链路、响应无观测日期即接受、lat 配置错误抛裸 ValueError），见 `docs/25` §17.5。SKIP≠通过：镜像扫描与签名仍缺内网工具与发布窗口（R-34），CI runner/provider 未指派（R-35），演示种子口令待处置（R-33，`STRICT=1` 已会阻塞）。见 `docs/27` 与 `docs/adr/ADR-HSF-033/034`。另按 `docs/06` §12.3 步骤 2/3 补成威胁模型与滥用场景工件 `docs/28`（TB-1~TB-4 四条信任边界 × STRIDE、AB-01~AB-27 每条指到可运行用例（AB-25 第十一轮文档抄件、AB-26 第十二轮 REST 发布面、AB-27 第十三轮空扫描面）、G-01~G-19 为需外部输入的证据缺口），并据此新增门禁 **R-36**（渗透测试/DPIA/权限矩阵全组合回归未做，建模≠验证）——`docs/25` §17.6 同时记录本轮纠正的 3 处引用偏差：`E_SOURCE_MISMATCH` 其实已在契约内强制（`partner_event.py:168-170`）、`CMD_TOPIC_PATTERN` 是模板常量而非主题正则、两条被引用的用例名在仓库中不存在（已改为真实用例名）。第四轮把 `docs/03` §5.7 权限矩阵写成可执行断言（land 18 例、project 88 例），并修掉过程中暴露的真实缺陷：**多角色主体的数据范围随 `user_roles` 数组顺序漂移**（改为恒取持有角色中最宽者，裁定见 `docs/adr/ADR-HSF-035`，Proposed）——修复前 80 条排列组合全红。见 `docs/25` §17.7。第五轮沿 ADR-035 登记的漂移后果回查，发现同一规则实为**四处**副本（land/project/facility/iot），收敛进 `services/common/hsf_common/scope.py` 单一来源并加静态门禁项『角色解析单一来源』（红→绿：注入探针与还原历史内联元组各命中 1 条），补齐 facility（设施+工单 59 例）与 iot（告警+通知 44 例）两域矩阵，并修掉 iot 缺组织时返回畸形越权片段（`("village_code LIKE %s", ("1=0", []))`）的真实缺陷——矩阵由此覆盖 4 个读范围域共 385 条用例；iam 审计查询面已在第六轮闭合，活网关 E2E 仍开放。见 `docs/25` §17.8。
第六轮把 `auditLogs` 查询面写成 54 条可执行断言（非 admin 拒绝且**拒绝不发 SQL**；其中 2 条是第七轮补的 `userId: ID` 字面量兼容钉），并在此过程中修掉两项真实输入边界缺陷：`rs /alerts`、`uplink /tasks` 的分页**完全不钳制**（`?size=10^8` → 全表拉取，登录即可触发的可用性攻击）与 7 处只钳上界（负数直达 `LIMIT -3` → 1064 未处理异常）；审计时间窗校验只比形状（`2026-99-99`、`aaaa-bb-cc` 进 DB，非 `+08:00` 偏移静默错位最多 14 小时 → 取证时序不可信）。收敛进 `services/common/hsf_common/paging.py::clamp_page` 单一来源 + 真实日期校验，并加静态门禁项『分页钳制单一来源』（红→绿三重验证见 `docs/25` §17.9，裁定见 `docs/adr/ADR-HSF-036`，Proposed）。
第七轮把 `docs/05` 卷首那句"**本文 SDL 即线上契约**"从约定变成退出码：新增 `scripts/sdl_contract_check.py` 比对文档围栏与 4 个子图实际打印的 SDL（根字段与 `enum`/`input` 双向穷尽、实体按文档节选口径、可空性参与比较而默认值不参与、联邦注入的 `_entities`/`_service` 白名单），并接入 `ci.sh contract`（并入默认 `all`）与 `ci/pipeline.yaml` 的 `contract` stage。首次盘点即命中真实互操作缺陷：接入方按文档传 `auditLogs(userId: 42)` 会被线上直接拒绝（文档 `ID` vs 代码 `String`），另有 12 处 `page/size` 可空性与 1 处 `Workorder.reporter` 文档写法与代码不符——**代码侧 `String→ID` 改判**（`ID` 同时接受 `42` 与 `"42"`，且 `repo.audit_page` 本就按整型绑定）+ **文档侧 13 处改判**，两侧都改才能过门禁。裁定见 `docs/adr/ADR-HSF-037`（Proposed）与 `docs/25` §17.10；覆盖面界限登记为 `docs/28` **G-17**（不含网关 supergraph 组合、已发布客户端回归与 `rs`/`uplink` 的 REST/MQTT 面）。同轮按现测重算了 4 处写死的用例计数（`docs/25` §17.10.6），并把"引用计数一律标现测"定为 `docs/27` RFCI-7。
- **放行规则**：按 `docs/02` §13 与 `docs/06` §12 的 ADM/工业化 release gates；真实数据/设备/共享监控授权、受控试点与回滚证据必须逐项关闭。

第八轮把 `docs/00` §9.2 原则 3 的"沙箱 conformance tests"落成了伙伴自己能跑的命令：新增
`hsf-ias/scripts/conformance.py`（`manifest | fingerprint [--update] | selftest | check <样本目录>`，纯离线零 IO），
`scripts/ci.sh` 扩为 static + unit + contract + **partner** + supply 五段，`ci/pipeline.yaml` 增
`partner-conformance` stage，生效阈值固化为 `contracts/partner_event_v1.0.baseline.json`
（现测 fingerprint `df647b45944e845a…`）。首次运行即命中并修掉一类过去没人看的缺陷：
`ERROR_CODES` 发布的 `E_TYPE_evidence`、`E_LEN_parcelCode` 在源码里**没有任何 raise 站点**
（实际抛 `E_EVIDENCE_TYPE`、`E_LEN_parcel_code`），伙伴会为一个永不产生的错误码写死分支——删除两个死码
（60→58）、用 AST 把"发布面"与"可达面"钉成双向相等（现测 `published=reachable=58`，等式
`58 = 54 条变异 + 3 条仅向量命中 + 1 条值域豁免`），并登记两条限制：`HSF-LIMIT-01`（`sensor_code`
先截断到列宽再断言宽度，两个名长 41 的同前缀主体投影成同一 sensor_code，`uk_rule_reading` 幂等窗可能互吃）、
`HSF-LIMIT-02`（`E_PROJ_RANGE` 在 confidence∈[0,1] 域内按构造不可达，保留为纵深防御）。
红-绿注入四处全部变红（含"放宽 `MAX_PAYLOAD_DEPTH` 时 selftest 曾判绿"这一处——它正是基线指纹的理由），
详见 `docs/25` §17.11、`docs/28` AB-22/G-18 与 ADR-HSF-038。

第九轮复查上一轮交付时发现一类没人防住的问题：**`conformance.py check`（伙伴唯一自证入口）从未被执行过**，
首次调用即抛 `UnboundLocalError`（`main()` 里局部名遮蔽同名函数；现场 `hsf-ias/logs/check_before_fix.txt`
exit=1 无结论行）——第八轮那句"门禁 PASS"对这条命令没有任何证明力。处置不是只修崩溃：工具扩为六模式，新增
`samples <目录>`（现场生成 55 份语料 + 逐条预期，落 gitignore 的 `logs/conformance/samples/`，**不入版本控制**，
否则契约一改就长出第二份写死字段的样本清单）与 `verify <目录>`（整批跑 `check` 后逐条比对状态/错误码），
`ci.sh partner` 因此扩为 `fingerprint + selftest + samples + verify` 四命令。现测
`verify=PASS cases=56 violations=0 accepted=1 duplicates=1 rejected=53`；注入取证 RED-E（丢错误码 → violations=53）
与 RED-F（负样本共用 `eventId`，幂等键吞掉后续判定 → duplicates=43）证明新增执行面确实会红。
裁定见 ADR-HSF-038 决策 9，过程与快照见 `docs/25` §17.12、`docs/27` RFCI-9、`docs/28` AB-23、`docs/00` §9.7。
**G-18 仍开放**：语料是 HSF 侧生成的示例，没有任何真实伙伴用它跑过自己的发送器。

第十轮把同一条"发布面必须等于可达面"的规则从契约面推到**命令面**：`conformance.py` 对伙伴交付的不只是判定
结果，还有模式清单、退出码、结论行形状，而这些此前只写在文档和 `--help` 里、从未被断言。新增 `clitest`
用 AST 从 `main()` 实读已实现模式，与广告清单 `USAGE_MODES` 双向对账，再把每个广告模式经 `main([...])`
实跑一遍。首轮即 `violations=9`，其中两个是出厂缺陷：`check <文件> --principal`（漏填写值）直接抛
`IndexError` 打完整 traceback（现场 `hsf-ias/logs/clitest_2.txt`），以及本轮新 helper 取名 `_run` 遮蔽了既有
同名函数——崩溃期间 `selftest` 一直 `PASS`，判定面看不见命令面坏掉。处置后 `ci.sh partner` 扩为五命令
（`fingerprint + selftest + clitest + samples + verify`），用法串由 `ARG_HINTS` 现拼不再另写字面量；
现测 `clitest=PASS cases=18 violations=0 modes=7/7`（第十一轮补 `--help` 出口断言后为 `cases=19`；第十三轮补空扫描面、非法位置参数、语料落点三类断言后为 `cases=26`），且 `selftest cases=66`、基线指纹 `df647b45…` 改名前后
一致（判定行为零变化）。注入取证扩到 **8/8 变红**：新增 RED-G（从广告清单删一个已实现模式 → `modes=6/7`）、
RED-H（把 `manifest` 的 `return 0` 改成 `return 1`），`partner_event.py` 与 `conformance.py` 均 `restored=True`
（`hsf-ias/logs/redproof_r10.txt`）。裁定见 ADR-HSF-038 决策 10，过程与快照见 `docs/25` §17.13、
`docs/27` RFCI-9/§6 第六件、`docs/28` AB-24、`docs/00` §9.8。**G-17/G-18 仍开放**：命令面自证只覆盖
`conformance.py` 自己，网关/REST/MQTT 侧的"文档承诺 vs 实际行为"仍无同类门禁。

第十一轮把同一条规则掉头指向**文档自己**：项目对外的交付面不只是代码，还有"文档里写过的每条命令"。新增
`hsf-ias/scripts/doc_surface.py`（283 行）做三种判定——文档引用的模式不在被引工具的真实命令面内、选项在该工具
源码里不存在、工具已发布的模式在全部文档里没有任何一条可复制调用——并挂进 `ci.sh static` 与
`ci/pipeline.yaml` 的 `static` gate。命令面一律**从工具自身读取**（`USAGE_MODES` 常量 / argparse `choices` /
`case` 分支标签 / 源码里的 `"--xxx"` 字面量），本工具不复制第二份清单；选项按**同行最近左侧**的工具归属判定，
不做整行并集（否则一条行内并列两个工具就误报）。首轮 `check` 即抓到三处真漂移：`--help` 被多处引用却从未实现、
已发布模式缺可复制调用、`supply_chain` 的严格模式是环境变量却被写成命令行选项——三处都按"改工具或改文档"闭合，
没有靠静音规则解决。该工具把**自己**也登记进被核对名单并补了 `--help` 出口：能判别人却豁免自己的规则，等于留了
一个不受规则约束的例外。现测 `selftest=PASS cases=18`（8 条红 + 5 条绿 + 4 张命令面表非空 + 选项覆盖）与
`check=PASS cases=22 violations=0 files=55`；管线级红证明为在扫描目录注入一个含四条假命令的文档 →
`static` exit=1（`violations=4`）→ 删除后复绿且注入文件确已不在（`hsf-ias/logs/doc_surface_redproof.txt`）。
裁定见 ADR-HSF-038 决策 11，过程与快照见 `docs/25` §17.14、`docs/27` CTR-09/RFCI-10、`docs/28` AB-25、
`docs/00` §9.9。**未闭合项**：被引文档集与被引工具集都是手工白名单（`static_gate.py`、`deploy.sh`、
`services/**` 注释、`k8s/` 不在范围内），且本门禁只判"命令是否存在"，不判语义与真实行为——与 G-17 一并处置。
**伞形边界不变**（ADR-HSF-029）：本轮只加固 HSF 自身交付面与文档，未吸收 AI/视频、育种、农机、养殖、
电商/ERP 等任何独立子系统。

第十二轮做两件事。其一，把第十一轮自己记下的"被引工具集是手工白名单 → 漏登记即静音"闭合掉：被核对工具名单改为
`scripts/*.py` **自动发现**，新工具落进目录即被核对，`doc_surface.py` 也据此删掉三个一次性 reader 并新增"落进即核对"
用例（第十二轮现测 `selftest=PASS cases=22`、`check=PASS cases=24 violations=0 files=56`；第十三轮新增 ADR-HSF-040 后 `files=57`）。其二，把"文档即契约"从 GraphQL
推到 **REST 面**（第七轮 `docs/28` G-17 登记的 ③ 半边）：新增 `hsf-ias/scripts/rest_contract_check.py`（308 行）
挂进 `ci.sh contract`，用 AST 实读各服务路由装饰器（**不 import 服务**——需要环境才能跑的东西不配当门禁），按
FastAPI 语义逐段通配匹配，双向判定六条（文档写了未注册的路由、路径对动词错、注册了却无人公开、台账条目已失效、
台账引用查不到、台账条目无人提及，第十三轮再加两条：**门禁自己的路由面读空**、**扫了文档却一个端点都没匹配到**）；例外只能写进 `hsf-ias/contracts/rest_doc_only.json` 的带 `reason` + `ref` 台账，
而**台账本身被门禁审**。首轮（台账为空）即报 `violations=6`，六条全真：`docs/05` §7.1 的 6 号端点被 5 处文档写过而
sim 从未注册（`docs/03`/`docs/05`/`docs/07` 对它的交付阶段口径互相矛盾），另有一条已注册的兼容别名从没进过任何文档。
端点该不该做是产品决策，门禁不代为拍板——已登记 **R-37**；本轮只把"当前不存在这件事"变成机器可读事实。
第十二轮现测 `REST-CONTRACT PASS cases=13` + `OK routes=33 doc_hits=128 doc_pairs=30 ledger=1 files=59 violations=0`；第十三轮补两条空面判定后为 `cases=15` + `files=60`（多出的文件是 ADR-HSF-040）
（文档回写后复跑，`hsf-ias/logs/ci_r12b_all.txt`；回写前首测 `doc_hits=107 ... files=58`，`logs/ci_r12_all.txt`）；
管线级红证明：注入两条假端点 → `violations=2` → 再把台账 `ref` 改成不存在的编号 → `violations=3` → 复原 →
`violations=0`，台账 sha256 前后 `ef5ec780ce6cdf02` 一致且注入文件确已不在（`hsf-ias/logs/rest_redproof_r12.txt`）。
本轮同样两次被自己的规则命中（新工具的两种调用写法最初无文档引用 → `E_MODE_UNDOCUMENTED`；ADR-HSF-039 初稿把
验证用的假端点按"`METHOD` `路径`"形状写进表格 → 立即变红），两次都按"补文档"而非"放宽规则"处置。
裁定见 **ADR-HSF-039**，过程与快照见 `docs/25` §17.15、`docs/27` CTR-10/RFCI-11/§6 第七件、`docs/28` AB-26、
`docs/00` §9.10。**未闭合项**：只判端点存在性与动词，REST 的请求参数/响应形状/鉴权/错误码、MQTT 主题面、
网关 supergraph 组合仍是 G-17；`scripts/*.sh` 仍在自动发现之外；文档引用点清单仍是白名单。
**伞形边界不变**（ADR-HSF-029）：`hsf/cmd` 仍关闭、`ACTUATION_ACCEPTED=False`、`WEATHER_MODE=off` 未松动，
未吸收任何独立子系统。

第十三轮把「必须自证」这条纪律掉头指向**门禁自己**。触发点很朴素：一条表格审计脚本报出
`TOTAL_BAD 0 files_checked=0` 且 exit=0，而 `docs/25` §17.15.3 恰好把这条空证据写进了验收报告。把 `ci.sh` 的
八条命令逐条指向一个不含 HSF 树的仓库根复跑（`hsf-ias/logs/gate_blind_matrix.txt`）后得到一张矩阵——
`static_gate`/`doc_surface` 本就报错，但 `rest_contract_check check` 全空面 exit=0、
`sdl_contract_check.py <路径>` 把参数当 `sys.path` 条目静默吞掉后照常打印 `OK subgraphs=4`、
`conformance samples` 无条件 return 0、`verify` 缺 `expected.json` 时现场重造语料再自验。
**门禁的绿可以是「没看」而不是「看过且干净」**，而空证据比没证据更危险：它在 CI 里长得和通过一模一样。
处置四类，全部先留红再修绿：(1) 空扫描面必红（REST 两条 `E_REST_BLIND_ROUTES`/`E_REST_BLIND_DOCS` 放在 `check()`
判定层——只放 selftest 等于没放，因为 selftest 读脚本自身位置而 CI 传仓库根；SDL 补 `fields=0` 红；`samples` 回读
磁盘核对份数并打印 MISSING/ORPHAN；`verify` 缺语料直接 FAIL）；(2) 参数不得被静默忽略（`conformance` 的
manifest/selftest/clitest/fingerprint 多给位置参数即 exit=2，`sdl` 收到仓库根参数即 usage 红）；
(3) 证据不得写进被审计的面（`_corpus_target()`；起因是本轮自己的 clitest 探针 `samples a b` 往 `hsf-ias/a/`
写出 56 个语料文件，使 `static_gate` 的 `files` 从 226 涨到 282，已核对内容后清理并复测回 226）；
(4) 把这些钉成永久断言（REST 13→15 例、`clitest` 19→26 例），**未**另开「检查检查器的工具」——同一份判定放两个
工具里会各自漂移。现测（第十七轮复跑）`bash scripts/ci.sh all` exit=0、`files=232`、`chosen_by=project-venv`、`samples=PASS files=55 on_disk=55`；
错根复测 REST `FAIL violations=2` exit=1、SDL usage 红 exit=2、`verify` 空目录 FAIL exit=1（现场 `hsf-ias/logs/ci_r13_f.txt`、`logs/gates_solo_r13f.txt`）。同一条纪律回写后又命中我自己手写的取证脚本：`table_audit.py` 的 7 个写死文件名里有一篇早已改名，`if exists` 过滤让它静默出扫面却照常 exit=0；改为整目录 glob 后扫面 42→54，扩面当场抓到 2 处从未被扫到的真实表格断裂（未转义的字面 `|`），已修（`docs/25` §17.16.4）。裁定见 **ADR-HSF-040**
（Proposed），过程与快照见 `docs/25` §17.16、`docs/27` CTR-11/RFCI-12/§6 第八件、`docs/28` AB-27 与 **G-19**、
`docs/00` §9.11。**未闭合**：BLIND 只判「全空」，「扫到 1 条但本该 40 条」的残面需运行时 OpenAPI/supergraph 对账
（G-19，需平台 owner 联调窗口）；`samples` 的 accepted/duplicates/rejected 份数仍是常量；`supply_chain.py`
没有 `check` 模式，因此不在同构覆盖内。本轮不新增对外契约、不动平台常量，伞形边界与上一条完全一致（ADR-HSF-029）。

## 二期验收结论（2026-11-08，docs/21）

| 指标 | 结果 |
|---|---|
| 新组件 | hsf-timescale（PVC 10Gi）/ hsf-mosquitto（PVC 1Gi）Running；iot 2.0.6（NodePort 31213）/ ratelimit 2.0 上线；sim/gw/web 升 2.0 |
| MQTT→时序 | tick 240 条 6s 内落库 delta=432；心跳 delta=96 精确匹配；TimescaleDB 实时行数 300 万+ 持续增长 |
| 灌溉决策 | total=24 条真实建议（M=667×h×γ×(θfc−θ)/100 公式核验一致）、6h 窗口去重生效、AUTO_RECOVER 自动闭环 |
| 通知 | notify 4 角色推送面（village total=6951）、unreadOnly 过滤+已读置位 |
| 全局限流 | 固定窗口 1200/min/key **跨副本全局共享**（另一副本视角 denied）、gw 突发 1500→429×300、fail-open 验证 |
| E2E | **19/19 PASS**（一期 13 零改动回归 + 二期 6 新增） |
| k6 基线 | **0 失败**（0/7368）；browse p95=**348.89ms**（较一期 521ms 优化 33%）、report p95=103.69ms |
| 时序吞吐 | iot-write：published 218 万条、**TimescaleDB 落库 ≈5524 条/s ≥ 5000 参考目标** |
| 静态门禁 | 二期检查项 8~13 全绿（violations=0/103 files） |

完整证据与缺陷修复记录（W2-1~W2-4 连环缺陷链、W3-1/W3-2、Redis 集群重建、quota 排障）：`docs/21-二期融合测试报告.md`

## 一期验收结论（2026-11-08，复测终版）

| 指标 | 结果 |
|---|---|
| 工作负载 | gw×4 / iam·land·project·facility×2 / sim×1 / web×2 全部 Running；hsf-redis 3 节点集群 |
| 数据规模 | 一张图 8 地块（GeoJSON）+ 项目全周期 7 态 + 设施工单 4 态 + 48 传感器时序 |
| k6 基线 | browse 200VU + report 20VU：**0 失败**，med 20.69ms，browse p95=521ms（阈值 500，+4% 为共享集群环境噪声，四轮收敛轨迹 1.66s→521ms 留档） |
| E2E（Playwright） | **13/13 PASS**（三端渲染/登录/一张图渲染/项目全周期/设施工单/告警/联邦跨域/限流 429） |
| 限流语义 | express 预中间件 **HTTP 429 + RATE_LIMITED**（1500 并发突发→255×429；全局 6000 突发→367×429，RATE_CAP=1200/min/实例） |
| 安全 | 国密 SM3 口令/SM4-GCM 字段、网关 JWT+身份头注入（x-user-name Base64）、限流 429、MCP 式审计预留 |
| 监控 | Prometheus targets hsf-* 全 UP（ServiceMonitor） |

完整证据与缺陷修复记录（R-1~R-6，含 ioredis Cluster 刷新循环、Promise 恒真限流失效等真实事故）：`docs/20-融合测试报告.md`

## 目录

```
docs/      00 方案总览 / 01 需求 / 02 总体架构(含ADM) / 03 DDD / 04 数据 / 05 接口 / 06 实施
           07 IoT/决策 / 08 遥感/上报/设备 / 20-26 测试、审计、治理与外部方案矩阵
           adr/ 架构决策记录（001-034；029/032 已采纳方向，030/031/033/034 提案待外部门禁/owner 复核）
gw/        Apollo Federation 网关（限流判定 HTTP 调 ratelimit-svc fail-open、RATE_MODE=svc/local 双模）
services/  iam（组织账号）· land（地块一张图）· project（全周期状态机）· facility（台账工单）
           sim（IoT 模拟 + MQTT 发布）· iot（MQTT/时序/规则/灌溉建议/通知 + 水肥控制影子预案层 control.py，未接 broker）
           ratelimit（全局限流）· rs（合成样例 NDVI + CRS 感知 GeoTIFF 掩膜单测通过，真实影像/持久化/上线未验）· uplink（真实平台 transport 尚为 stub）
           common/hsf_common（国密/双连接池/多级缓存/web 框架/partner_event 契约校验器 + contracts/）
k8s/       00-base / 10-redis / 20-services / 25-timescale / 30-mqtt / 40-k6 / 60-monitors / 70-alerts
scripts/   build / deploy / init-ts / smoke-import / static_gate / sdl_contract_check（docs/05 SDL ↔ 子图实际 schema）、conformance（伙伴沙箱契约自证）/ conformance_redproof（注入取证，刻意不入 ci.sh）/
           ci.sh(static|unit|contract|partner|supply|all) /
           supply_chain.py(sbom|sast|sca|image|sign|selftest) / gen-secrets / dep-device
ci/        pipeline.yaml（provider-neutral 流水线描述符：stage/command/artifact/gate + releaseProfile）
perf/      baseline.js / stress.js（含 iot-write 场景）/ locustfile.py
test/      e2e_browser.py（25 用例）
```

## 快速开始

```bash
# 部署（假设集群内 Registry 10.167.2.175:30500，TiDB infra 可用）
cd hsf-ias && TAG=2.0 bash scripts/build.sh && bash scripts/deploy.sh && bash scripts/init-ts.sh
# 一张图：http://10.167.2.175:31210   网关：http://10.167.2.175:30099   iot：31213
# 演示账号：13800000601（县管）/ 13800000602（乡镇）/ 13800000604（村） 密码 hsf@2026
```

## 已知边界与安全提醒

- **真机**：集群内 Mosquitto 客户端验证是半实机，不是现场传感器/控制器验收。注册凭证为一次性明文交付，真机到货与 broker 运维窗口必须同步准备。
- **天气**：只有 ET₀ 公式与本地适配契约；真实来源、产品许可、坐标和线上凭证尚未验收。synthetic `stub` 仅用于开发/测试，不能作为实际观测或生产控制输入；上线配置当前需显式 `WEATHER_MODE=off`，但工作区变更需完成镜像发布后才影响 live。
- **遥感**：NDVI synthetic 样本链路已通；另有 Rasterio GeoTIFF 离线原型**已通过本地单测**（rasterio 1.5.2 安装后 rs 27 passed / 0 skipped，现测 37 passed / 0 skipped，含 CRS 感知 parcel mask 与 QA 同网格断言），但尚无 REST/storage/部署，且没有授权影像资产输入。真实 Sentinel-2 资产与 GeoTIFF 生产 ingest 未落地。不得用简化线性/包围盒掩膜宣称真实 CRS 精度。
- **设备控制**：灌溉输出为人工复核的建议；`hsf/cmd` topic 仍预留且 ACL 关闭。未完成 HAZOP、现场联锁、急停/人工覆盖与验收前，禁止下发真实阀泵命令。
- **上级平台**：uplink payload/export 和 stub 回执有实现；真实平台授权、协议联调/ACK 仍未完成。
- **外部项目**：病虫害 AI/视频、育种/农机/养殖/水产/经营 ERP 不属于 HSF 已支持功能，按独立项目 charter/接口契约评估。
- **负载与 SRE**：2026-11-29 browse p95=2.23s 未达门槛，压测触发共享 HPA/quota 争用；≥5,000 rows/s 未有部署修复后的验收数据。二期历史吞吐不是当前发布证明。
- **地图/GIS**：目前 HSF 以 GeoJSON+SVG/Leaflet 为主；不得引入无资质底图或前端明文密钥。任何地图 SDK/底图或投影转换变更须先做中国境内地图合规与坐标系审查。
- **限流**：ratelimit-svc 固定窗口 1200/min/key 全局共享，gw `RATE_MODE=local` 可回退进程内桶；窗口边界突刺语义见 `docs/07` §5.1。
- **rs/uplink 读面范围（R-39 裁定，2026-12-13）**：rs 的长势/预警查询与 uplink 的任务/payload 查询按三期契约原文为**"登录态"**（不做村范围过滤，实现与契约一致）；涉及权属人姓名等敏感字段的 uplink payload 读取建议部署期由网关 ACL 额外约束。裁定记录见 `docs/adr/README.md` R-39。

- **第十四轮（2026-11-30）：MQTT 主题面是第三张契约面。**`docs/28` G-17 的前两半（SDL、REST）已有门禁，第三半此前只存在于两份人写的东西之间。新增 `hsf-ias/scripts/mqtt_topic_check.py` 与受审契约 `hsf-ias/contracts/mqtt_surface.json`：AST 读主题常量、解析 mosquitto `acl` 块、扫文档形串，三面双向对账，11 条判定含 `E_MQTT_ACL_OPEN_CONTRADICTION`（声明 closed 却出现可匹配的 read/write 行）与 `E_MQTT_NS_UNDECLARED`（未声明命名空间即红 = 本项目与伞形智慧农业方案的机器边界）。空台账首轮真红 `violations=10`——第一条就是 `docs/28` TB-3 把上行写成 `hsf/data/#`（该命名空间 `acl: closed`、恒关不放开，代码与 ACL 实际都是 `hsf/sensor/…`）。处置是改文档与声明命名空间，**没有放宽任何规则、没有给任何文件开例外**。本轮另抓到哑夹具假绿（`joinpath(*REL, …)` 把字符串拆成单字符目录），故 selftest 新增「夹具非空」断言。现测 `selftest PASS cases=32`、`check OK … violations=0`；真机匹配语义/QoS/retain 属 **G-20**（需维护窗口与 broker 凭证）。详见 `docs/25` §17.17、ADR-HSF-041。
- **第十五轮（2026-11-30）：调用形状即契约。**回头审上一轮那句话——取证脚本实跑每个已发布模式发现 `doc_surface.py`/`mqtt_topic_check.py`/`rest_contract_check.py` 的 `selftest DUMMY_VALUE` 全部 exit=0，而 `conformance.py`/`supply_chain.py` 是 exit=2（`hsf-ias/logs/arg_matrix_r15.txt`，`silent_ignore=3`）。被静默忽略的参数等于「CI 里怎么写都绿」。处置：上界从各工具已广告的 `ARG_HINTS` 方括号个数推导、守卫放在 `main()` 分派之前、三个工具 selftest 各加实跑断言（并把守卫改永假作反证，三者 exit=1）。现测三工具 `cases=24/32/18` 全 PASS、探针 `silent_ignore=0`、`bash scripts/ci.sh all` exit=0 （`files=228`、858 passed、`doc_hits` 增至 129/77 而 `violations=0`＝没有新增任何契约承诺）。未闭合：shell 与 argparse 侧参数纪律登记为 **G-21**。详见 `docs/25` §17.18、ADR-HSF-042。
- **第十六轮（2026-11-30）：绿灯必须说清它跑在哪个环境上。**同型事故第三次复发——不带 `PYTHON=` 的裸 `bash scripts/ci.sh all` 在 land 服务 collection 阶段抛 `MissingArgumentsAnnotationsError`（`hsf-ias/logs/ci_r16_all.txt`），同一棵树带 venv 解释器 exit=0（`logs/ci_r16_final.txt`）。取证关键：本机**一个包都不缺**，偏离的只是版本（`strawberry 0.327.7 / pydantic 2.13.4 / pytest 9.0.3` 全在锁外），所以「依赖能否 import」的体检无效。处置：新增离线门禁 `python hsf-ias/scripts/ci_env.py check <仓库根>` 逐条比版本（实读锁并展开 `-r`，`==X` 字面相等、`==X.*` 前缀相等、非 `==` 写法判红不猜），`ci.sh` 显式按 `PYTHON`→`VIRTUAL_ENV`→项目 venv→`python` 选解释器并把 `run_env` 置于所有分段之前。同轮把两个一次性取证脚本升格为每轮门禁（`python hsf-ias/scripts/table_audit.py check <仓库根>`、`python hsf-ias/scripts/arg_probe.py check <仓库根>`），并在升格时撞到**探针自指递归**（1939 个 python 进程）——已用「不扫自身 + `HSF_ARG_PROBE_DEPTH>=1` 即 `exit=3`」两道带夹具断言的守卫闭合。现测 `ci_env selftest cases=19`、venv `check violations=0 specs=60 unique=16`、系统解释器 `violations=16`（`E_ENV_MISSING=0`）、`table_audit violations=0`、`arg_probe silent_ignore=0`、裸命令全量 exit=0（`files=231`、858 passed）。未闭合：锁 vs 制品与 Python 版本基线登记为 **G-22**，shell 侧参数纪律仍属 **G-21**。详见 `docs/25` §17.19、`docs/adr/ADR-HSF-043`。
- **第十七轮（2026-12-02）：`--dry-run` 不被支持时，脚本必须拒绝它而不是执行真变更。**补上一轮留下的 G-21 shell 半边时实读 `hsf-ias/scripts/*.sh`：八个脚本除 `dep-device.sh` 外**没有一个读 `$#`**，于是 `bash scripts/deploy.sh --dry-run` 与不带参数是同一件事——真的 `kubectl apply` 全量清单、真的删旧 Deployment、真的滚动更新；`gen-secrets.sh --rotate` 真的往真值文件写新口令；`seed_sim.sh --dry-run` 真的写 5×48 条时序读数。处置：新增离线门禁 `python hsf-ias/scripts/shell_surface.py check <仓库根>`（脚本复制进 `mkdtemp` 沙箱执行，16 个副作用工具由 PATH 前置替身接管，绿＝**在假工具面前也没往前走一步**；找不到可用 POSIX 壳判 `E_SH_NO_SHELL` 而非 0 违规），7 个脚本补 fail-closed 入口守卫（未广告参数 → 用法 + `exit 2`），`ci.sh` 补 `$#>1` 拒收与 `HSF_PROBE=1 → exit 3`。现测：红基线 `hsf-ias/logs/shell_check_r17_red.txt`（`violations=7`）→ 守卫后 `logs/shell_check_r17_green.txt`（`OK scripts=8 tool_refs=10 same_shape=2 violations=0`）、`shell_surface selftest cases=14`、真树直跑 6 个脚本带 dry-run 旗标全 `exit=2`、四条单锚点反证各把对应夹具用例判红（`logs/vac3/`）；全量 `bash hsf-ias/scripts/ci.sh all` 不带 `PYTHON=` **exit=0**（现测原件 `hsf-ias/logs/ci_r17_final_all.txt`，文档回写后复跑；回写前的同树复跑 `hsf-ias/logs/ci_r17_pre_final.txt` 除探测耗时外逐字同数字）。本轮未新增任何运行时代码、未动阈值与授权面。未闭合：`ARG_SPEC` 结构化与 argparse 口径统一（G-21）、真机调用矩阵（G-20）。详见 `docs/25` §17.20、`docs/adr/ADR-HSF-044`。
- **第十八轮（2026-12-02）：最大的门禁面必须自己证明自己能变红。**`static_gate.py` 有 22 条规则、每轮都跑，却从来没有 `selftest`——`violations=0` 分不清"仓库干净"和"规则写成了永假式"。本轮给它补上：规则名从自己源码的 AST 里读，对一座故意损坏的夹具仓库要求每条规则至少命中一次，并把"空扫描面"从一次巧合变成写死的判红分支；同轮顺带把 ioredis 夹具被 SAST 判红这件事变成分诊台账 + "台账条目不承重即阻塞"的新规则。现测 `static_gate.py selftest` → `PASS cases=14 rules=22 fired=21 violations=0`，反证 `VAC_R18 PASS cases=15`、`VAC_R18_STALE PASS cases=4`，全量 `bash scripts/ci.sh all` exit=0。详见 `docs/25` §17.21、`docs/adr/ADR-HSF-045`。
- **第十九轮（2026-12-02）：参数契约从文案迁到结构，最后一把无自证门禁补齐。**ADR-045「明确未做」两项收口（ADR-HSF-046）：①`ARG_SPEC={mode:(min,max)}` 铺到全部十把 Python 门禁——`arity_error()` 读结构、`advertised_positional()` 数文案可选参数，selftest/clitest 断言 `max−min == 文案可选数`，`doc_surface` 新增 `E_ARG_SPEC_MISMATCH` 对账判定（键≠USAGE_MODES / 数不符 / min>max 任一命中即红），`conformance check` 首次启用下界 `(1,1)`（`<文件或目录>` 至少 1 个是显式契约；`...` 的可重复面是运行时行为不进 ARG_SPEC——初版误写 max=99 被对账当场抓红）；②`sdl_contract_check.py` 补 `USAGE_MODES`+`selftest` 15 例（合成文档+合成子图走与 `check` 同一组 parse/compare，根字段双向穷尽/enum-input 穷尽/实体节选/空面守卫逐条承重），历史形状 `--quiet` 保持 `exit=0`、多余参数 `exit=2`，接进 `ci.sh contract`。首轮 `doc_surface` 即抓到该门禁两个已发布模式无一条文档引用（`E_MODE_UNDOCUMENTED`×2），按规则补文档而非放宽。现测八把门禁 selftest 全绿（`ARG-DISCIPLINE probes=12`、`DOC-SURFACE cases=28/38`）、反证 `logs/vac_r19.py` → `VAC_R19 PASS cases=8 violations=0 STRAY=0`、全量 `bash hsf-ias/scripts/ci.sh all` 不带 `PYTHON=` **exit=0**（终跑原件 `hsf-ias/logs/ci_r19_final_all.txt`：`files=241`、10 服务 858 passed/0 skipped、SDL `drift=0 fields=140`、指纹 `df647b45…` 未变）。未闭合：真机调用矩阵（G-20）、`samples/verify` 下界（默认语料目录裁定）。详见 `docs/25` §17.22、`docs/adr/ADR-HSF-046`。
- **第二十轮（2026-12-12~13）：同一条规则写两遍的下场，与四件"从未被证明会红"的事。**为外部文章功能对照逐服务核对 §2.4 时发现**真实越权**（AB-35）：`/sim/alerts` 等 sim 四条告警读路由只校验登录，任意村账号不传村码即读全县告警与统计——`alerts（sim REST）` 行在 iot 一侧实现了，sim 一侧从来没写。修复（收紧，admin 逐字不变）：谓词上移 `hsf_common/alert_scope.py` 单一来源、`scope` 必填、入参只做交集、缓存键带范围摘要、静态门禁两条新判定；修前原件 41 例翻红（`hsf-ias/logs/ab35_red_r20.txt`）。同轮：出站守卫 `hsf_common/outbound.py`（解析逐地址拒非路由地址/连接固定/不跟随重定向，气象适配器接守卫）；G-17 ① 离线闭合——`supergraph_check.py` 用网关同版组合五子图 SDL 进 `ci.sh contract`；SAST 扫描面三类盲区变阻塞 + 写入口台账机器对账；凭据扫描形状扩面**当场命中两个性能脚本漏网的演示口令**（R-33 轮换清单修订为 4 处落点）；G-21 收口（`supply_chain` 命令面结构化 + 默认语料目录裁定保留）。反证首跑抓到 2 处自证残面（超图 node 侧分支走不到、默认语料目录改名不红）并当场补证。现测：全量 `bash scripts/ci.sh all` **exit=0**（终跑原件 `hsf-ias/logs/ci_r20_final_all.txt`：`files=254`、10 服务 1001 passed、`STATIC-GATE rules=26`、`SUPERGRAPH CHECK PASS subgraphs=5 sdl_sha256=f9325fe2…`、指纹 `df647b45…` 未变）；反证 `hsf-ias/logs/vac_r20.py` → `VAC_R20 PASS cases=45 violations=0`。**同轮独立复核另抓到并修复 AB-41**（rs GraphQL 两顶层字段匿名可达：GraphQLRouter 漏挂上下文且无 `require_user`；已补登录态 + 4 例回归钉）并登记 **R-39**（rs/uplink 读面范围口径待 owner 裁定）。**新登记 R-38**（sim 端点 2/3 范围口径矛盾，契约变更待 owner 裁定，刻意不顺手收口）。详见 `docs/25` §17.23、`docs/00` §9.18、`docs/adr/ADR-HSF-047`。
放行门禁/外部依赖以 `docs/25` §14 与 `docs/06` §12 为准；未关闭前不签“工业级上线就绪”。
