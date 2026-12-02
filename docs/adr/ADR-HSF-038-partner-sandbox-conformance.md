# ADR-HSF-038：伙伴沙箱 conformance——把"版本化契约 + 沙箱测试"做成伙伴自己能跑的命令

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 登记，待平台 owner / 集成 owner 认可；未部署，未与任何真实伙伴对跑） |
| 日期 | 2026-11-30 |
| 关联 | `docs/00` §9.2 原则 3（版本化接口契约 + 沙箱 conformance tests）、§9.6；`docs/05` §12（伙伴事件契约与 controls）；`docs/06` §12.2 WP-6、§12.3；`docs/25` §17.11（第八轮）；`docs/27` §6（契约一致性工具包第六件）、CTR-08、RFCI-8；`docs/28` AB-22、G-18；ADR-HSF-029（伙伴数据走版本化 adapter、外部模型结果不得触发执行）、ADR-HSF-034（self-proving gate 范式）、ADR-HSF-035/036（规则单一来源先例）、ADR-HSF-037（同族契约门禁）；**ADR-HSF-040**（第十三轮把 `samples`/`verify`/多余参数三类「假绿通道」钉成 `clitest` 断言，并禁止把证据写进被扫描的面） |

## 背景

`docs/00` §9.2 原则 3 承诺："每个伙伴接入前要有版本化接口契约……**沙箱 conformance tests**"。
`docs/06` §12.2 WP-6 落地的是 HSF 侧的契约校验器（`hsf_common/partner_event.py`）与一致性向量
（`services/common/tests/test_partner_event_contract.py`，现测 61 条）。但一致性向量是**仓库内部 pytest**：
伙伴拿不到、跑不了，它只能证明"HSF 的校验器符合 HSF 自己的期望"，**证明不了伙伴的发送器符合契约**。
接入前自检因此退化成了人工读文档 + 事后靠线上拒收发现不合规——与原则 3 的原意不符，也与 TOGAF
"契约先于集成"（ADR-HSF-029 §4）不符。

同一轮盘点还暴露出契约发布面自身的问题：`ERROR_CODES` 是 `contract_manifest()` 对外自述的错误码全集，
也是伙伴客户端 `switch` 分支的依据，但仓库里**没有任何机制**保证"发布的码都真的会产生"或"会产生的码都真的发布"。

## 决策

1. **新增伙伴可直接执行的 CLI**：`hsf-ias/scripts/conformance.py`（第八轮 729 行/六模式，第九轮加
   `samples`+`verify`，第十轮加 `clitest`，第十一轮补 `--help` → 现测 **913 行、七种模式 + 一条用法出口**）——
   `manifest`（打印契约自述，供客户端离线 diff）、`fingerprint [--update]`（阈值基线核对/重生成）、
   `selftest`（变异自证 + 错误码证据面核对）、`clitest`（命令面自证：广告模式↔AST 实读集合双向对账 +
   逐模式实跑断言退出码与结论行）、`check <文件或目录>... [--principal f --spec f]`
   （逐条判定伙伴样本，产出证据 JSON 到 `logs/conformance/`）、`samples [目录]`（现场生成示例语料
   与逐条预期）、`verify [目录]`（整批跑 `check` 并逐条比对预期）、`--help`（第十一轮补：打印与 `USAGE`
   同源的用法并 exit=0）。退出码 0=通过、1=契约违规、2=用法错误。
   纯离线、零 IO：不建 receiver、不写库、不开 topic、不加 Secret/port（延续 `docs/05` §12.2 controls 与
   ADR-HSF-029 的边界，生产启用仍受 release gate 约束）。
2. **规则单一来源**：脚本不得复制任何阈值——长度、深度、枚举、禁用键、列宽、时间窗一律读
   `partner_event` 常量与 `contract_manifest()`。为此把原先写在校验器调用参数里的三个字面上限提升为命名常量
   `MAX_EVENT_TYPE_LEN=64`、`MAX_COUNTY_CODE_LEN=12`、`MAX_VILLAGE_CODE_LEN=16`（**数值不变**，只换表达位置），
   并把 `lengthLimits`/`trigValueMax`/`sensorCodePrefix`/`controlIntentKeys`/`maxFutureSkewSeconds`/
   `defaultMaxAgeSeconds` 一并发布进 `contract_manifest()`（键数 9→17）。
3. **发布面必须等于可达面**：`selftest` 用 AST 枚举 `partner_event.py` 中所有 `_require` /
   `ContractError` 的码字面量，并按 `_bounded_text` 的字段实参展开 f-string 模板，得到"可达码集合"，
   要求与 `ERROR_CODES` **双向相等**；同时要求每个已发布码都有可执行证据（本工具某条变异命中，
   或出现在一致性向量文件里）。
4. **阈值基线工件**：`services/common/hsf_common/contracts/partner_event_v1.0.baseline.json` 固化
   `contract_manifest()` 的规范化 SHA-256（现测 `df647b45944e845a…`）。放宽任何阈值必须显式
   `fingerprint --update` 并随 PR 评审，否则 `ci.sh partner`/`ci.sh all` 判 FAIL。
5. **CI 接入**：`scripts/ci.sh` 扩为 **static + unit + contract + partner + supply** 五段
   （`bash scripts/ci.sh partner` 跑 `fingerprint` + `selftest`），`ci/pipeline.yaml` 新增
   `partner-conformance` stage，产物 `logs/conformance/*-selftest.json`。
6. **两处限制登记而非静默修复**（`KNOWN_LIMITATIONS`，探针每轮确认限制仍在，一旦修好反而报错以逼文档同步）：
   - `HSF-LIMIT-01`：`to_alert_projection` 的 `sensor_code = 前缀 + sourceSystem` **先截断到列宽再断言宽度**，
     断言按构造不可达；两个前 17 字符相同、名长 41（允许 64）的主体投影出同一 `sensor_code`，
     在 `hsf_biz.alert_record` 里不可区分，且可能让 `uk_rule_reading` 幂等键互相吃掉对方的告警。
   - `HSF-LIMIT-02`：`E_PROJ_RANGE` 无法由任何合法输入触发（`trig_value` 只取契约域内 `confidence`，
     \|\| ≤ 1，上限 9,999,999.999）。保留断言作为纵深防御，但把它从"必须有变异"的证据面豁免。
7. **删除两个死错误码**：从 `ERROR_CODES` 移除 `E_TYPE_evidence` 与 `E_LEN_parcelCode`（源码无 raise 站点，
   实际抛出的分别是 `E_EVIDENCE_TYPE`、`E_LEN_parcel_code`）。`ERROR_CODES` 60→58。
   **刻意不改 raise 站点**：`E_EVIDENCE_TYPE` 由一致性向量 `test_partner_event_contract.py:211` 钉住，
   改码名会变更已持有向量的伙伴所见的错误码字符串——那是兼容性破坏，需另走 ADR 裁定。
   清单（manifest）收窄只是停止广告一个永不产生的码，属收紧方向。
8. **profile 只能收窄授权**：`check --principal` 的外部 profile 只允许在沙箱主体基础上做子集收窄，
   出现沙箱未登记的 `allowedEventTypes` 直接拒绝。授权范围是 HSF 侧授权表决定的，伙伴自带 profile
   不得自我扩权（延续 ADR-HSF-035 的多角色范围解析口径）。
9. **第九轮补 `samples`/`verify`：`check` 自身必须被执行过**。登记决策 1 之后复查发现：伙伴唯一入口
   `check` 在仓库里**从未被任何执行面跑过**——`selftest` 走的是 `mutations()` 的直接调用路径，
   `ci.sh` 只跑 `fingerprint` + `selftest`。于是 `check` 带着一个真实缺陷出厂：`main()` 里
   `check = fingerprint_check(report)` 使 `check` 成为局部名，任何 `check` 调用都抛
   `UnboundLocalError`（复跑现测 `logs/check_before_fix.txt`，exit=1 无结论行）。处置：
   - 改名为 `fp`（判定行为零变化，只让命令可用）；
   - 新增 `samples <目录>`：由 `mutations()` 现场生成 55 份语料（1 条合法 + 53 条负样本 + 1 条重复）
     与 `expected.json` 逐条预期；每条负样本换用唯一 `eventId`，否则先落地的样本占住幂等键，
     后续负样本会被判成 `DUPLICATE` 而不是它本该命中的错误码；
   - 新增 `verify <目录>`：整批跑 `check` 后逐条比对状态/错误码并核对总数，把 `check` 路径变成有证据的门禁；
     `ci.sh partner` 因此扩为 `fingerprint + selftest + samples + verify` 四命令；
   - **语料不入版本控制**（生成物落 `logs/conformance/samples/`）：一旦提交，就又长出一份写死字段的
     样本清单，契约改动时它会静默过期——与决策 2 的单一来源口径冲突。时间戳钉在固定基准 `NOW`，
     语料不会随日期变成全红。
10. **第十轮补 `clitest`：命令面（模式清单/退出码/结论行形状）也必须等于广告**。决策 9 让 `check` 可被执行，
   但伙伴真正拿到的交付物是**一份命令接口**：有哪几个模式、成功返回 0 还是 1、结论行前缀写什么。这些
   此前只存在于 `--help` 字符串和 `docs/00`/`docs/05` 的叙述里，没有任何断言。新增 `clitest` 后首轮实跑即
   `clitest=FAIL cases=18 violations=9`（`logs/clitest_1.txt`），抓到两处真实缺陷：`check <文件> --principal`
   漏填写值直接抛 `IndexError` 打完整 traceback（`logs/clitest_2.txt`），以及本轮新 helper 与既有
   `_run(event, principal, specs, seen)` 同名遮蔽（期间 `selftest` 仍全程 `PASS`——判定面看不见命令面坏掉）。处置：
   - `USAGE_MODES` + `ARG_HINTS` 成为唯一命令面来源：`USAGE` 与缺参报错文案都由它现拼，不再各写一份字面量
     （延续决策 2 的单一来源口径）；
   - 用 AST 从 `main()` 实读 `mode == "…"` 字面量当作"已实现集合"，与广告集合**双向**比对，多一面少一面都算违规；
   - 每个广告模式经 `main([...])` 实跑并断言退出码与结论行；一般异常记为 `rc=CRASH` 的失败判定而非中断；
   - `clitest` 在临时目录里临时改 `LOG_DIR`/`BASELINE` 两个全局量并在 `finally` 还原，因此不写仓库、不碰基线；
   - `ci.sh partner` 扩为 `fingerprint + selftest + clitest + samples + verify` 五命令，`ci/pipeline.yaml` 同步；
   - 注入取证补 RED-G（从广告清单删掉一个已实现模式）与 RED-H（把 `manifest` 的 `return 0` 改成 `return 1`），
     现测 8/8 变红、两个被改写文件均 `restored=True`。界限于 `conformance.py` 自身的命令面，
     不含网关/REST/MQTT 侧的 CLI 与真实端点行为（`docs/28` G-17 原样）。
11. **第十一轮补 `doc_surface.py`：文档写过的命令也是发布面**。决策 10 把命令面变成断言，但那只覆盖
   `conformance.py` 自己**运行时**的广告；伙伴与运维实际拿到的是**散落在文档里的命令抄件**——
   `docs/00` §9.6、`docs/05` §12、`docs/06` §12.3、`docs/27` §6、README 里每条 `python scripts/x.py <mode>`
   和 `bash scripts/ci.sh <seg>` 都是承诺，而本仓库此前从未机器核对过。会话内已发生两次同类漂移
   （文档写 `--strict`，工具只认 env `STRICT=1`；文档写"六模式"，工具已是七模式）。新增
   `hsf-ias/scripts/doc_surface.py`（现测 283 行，纯离线只读、不写文件）：
   - 三条判定 `E_DOC_MODE_UNKNOWN`（文档写了工具不存在的模式）/ `E_DOC_FLAG_UNKNOWN`（文档写了工具没有的长选项）
     / `E_MODE_UNDOCUMENTED`（工具已发布的模式全仓库文档一次没提过）；
   - 命令面**一律从工具自身读取**，脚本不复制清单：`conformance.USAGE_MODES`、`supply_chain.py` 的 argparse
     `choices`（AST）、`ci.sh` 的 `case` 标签（正则）、`sdl_contract_check.py` 的 argparse 选项、
     `conformance_redproof.py`（无模式）、`doc_surface.py` 自身（模式读它自己的 `USAGE_MODES`，用法文案由该常量现拼，
     并补 `--help` 出口）；长选项取各工具源码 AST 的 `"--xxx"` 字符串常量。
     **本工具把自己也登记进被核对名单**：能判别人却豁免自己的规则，等于留了一个不受规则约束的例外；
   - 长选项**归属按同行左侧最近的工具引用**而非整行并集（并集版把 `docs/28:126` 同行两个工具串判成假违规），
     红/绿各留一例钉住"按位置判定"；
   - 引用点为白名单：`README.md`、`docs/*.md`、`docs/adr/*.md`、`scripts/ci.sh`、`hsf-ias/ci/pipeline.yaml`
     （现测 55 个文件）；代码注释与部署脚本内的命令不在范围，见"未覆盖"；
   - 接入既有 `static` 段（不新增 CI 分段、不加端口/Secret/依赖）：`bash scripts/ci.sh static` 先
     `doc_surface.py selftest` 再 `doc_surface.py check "$ROOT/.."`，`ci/pipeline.yaml` 的 `static` stage
     门槛文案同步声明；新脚本进被扫描清单 → `files` 223→**224**；
   - **首轮 `check` 报出 3 条真实缺陷并全部按"改工具/改文档"闭合，不靠关规则**：`docs/27` §6 引用的
     `conformance.py --help` 当时**并未实现** → 补实现（`clitest` 随之 18→19 例）；`manifest`、
     `fingerprint`、`supply_chain sast` 无一条可复制调用 → 在 `docs/05`/`docs/06` 各补命令块，
     并在 `docs/06` 明写严格模式是 `STRICT=1` 环境变量；
   - `selftest` 18 例（8 红 + 5 绿 + 4 张命令面表非空 + `conformance` 选项覆盖），另以**管线级红证明**补上
     `clitest` 到不了的层：临时 `docs/zz-redproof.md` 四条假命令（`conformance.py frobnicate`、`ci.sh deploy`、
     `doc_surface.py auditdocs`、`supply_chain.py all --strict`）使 `ci.sh static` 由 1 变红
     （`violations=4`，四个来源各命中一次）、删除后复绿（`logs/doc_surface_redproof.txt`，含
     `INJECTION_FILE_ABSENT=True`）。

## 备选与理由

| 方案 | 否决理由 |
|---|---|
| A. 把一致性向量导出成 pytest 给伙伴跑 | 向量依赖 `hsf_common` 内部 fixture 与 `spec_lookup` 构造，伙伴拿到的是 HSF 私有结构；且"HSF 校验器自洽"≠"伙伴发送器合规" |
| B. 在沙箱里起 HTTP receiver 让伙伴真发 | `docs/05` §12.2 controls 六项与 `docs/06` §12.5 release gate 未满足（无 owner 批准的端口/Secret/topic 变更），会新增攻击面；本 ADR 明确不启用任何端点 |
| C. 直接改 raise 站点统一到 `E_TYPE_evidence` | 破坏伙伴已持有的向量期望值（决策 7 的理由），需要兼容期与版本化，不在本轮范围 |
| D. 立即修 `sensor_code` 截断（超长即拒） | 改变伙伴可见的投影结果与既有行的键空间，属契约收紧 + 数据迁移问题；先登记限制并出证，交集成 owner 裁定 |
| E. 只在文档里写"伙伴请自检" | 与"0 违规 ≠ 扫描器工作"的既有纪律冲突：无可执行门禁的承诺不构成证据 |
| F. 把 55 份语料提交进仓库当夹具 | 契约一改语料就静默过期，等于在 `docs/05` §12 之外长出第二份写死字段的样本清单；改为 `samples` 现场生成 + `verify` 逐条比对 |
| G. 只修 `UnboundLocalError` 不加 `verify` | 崩溃是这一轮撞上的，不是被测出来的；没有执行面覆盖，下一次改 `check` 仍会静默出厂 |
| H. 只修 `IndexError` 不加 `clitest` | 与 G 同一否决理由，只是对象从判定面换成命令面：模式清单与退出码无人断言，下一个新增的模式照样能"文档里有、跑起来崩" |
| I. 只在文档里贴命令、不做门禁 | 文档抄件是伙伴实际拿到的接口，但它会随工具演进静默过期：本会话内同类漂移已真实发生两次（`--strict` 与"六模式"），而通读没有发现任何一次。承诺必须由机器核对，否则与备选 E 同罪 |
| J. 把模式与选项清单再抄一份进 `doc_surface.py` 当权威 | 复制即漂移——正是决策 2 的单一来源口径所否决的。改为从 `USAGE_MODES`、argparse `choices`、`ci.sh` 的 `case` 标签现读，工具改了自己就会红 |

## 验证

| 检查 | 现测结果 | 命令 |
|---|---|---|
| 全量门禁（第十一轮复跑） | exit=0，五段全过：`violations=0 files=224`（第十一轮新增 `doc_surface.py` 进被扫描清单，第八~十轮均为 223）；`DOC-SURFACE PASS cases=18 violations=0`（selftest）+ `DOC-SURFACE PASS cases=22 violations=0 files=55`（check）；858 passed / 0 skipped；partner **五命令**（第十轮插入 `clitest`）`fingerprint=PASS` + `selftest=PASS cases=66 violations=0 codes=54/58 reachable=58 known_limitations=2` + `clitest=PASS cases=19 violations=0 modes=7/7`（第十一轮补 `--help` 断言，18→19）+ `samples=PASS files=55` + `verify=PASS cases=56 violations=0 accepted=1 duplicates=1 rejected=53`；supply `selftest=PASS`（sast WARN：`violations=2 blocking=0 triaged=2 ownerReviewRequired=1`）。注：`ci.sh` 的 contract 段用 `--quiet`，通过时无输出，`drift=0 / subgraphs=4 / fields=140 / enum_input_members=37 / federation_internals=8` 取自同轮直跑（`logs/contract_r11_verbose.txt`；第七~十一轮未改任何 SDL/schema 文件） | `bash scripts/ci.sh all`（日志 `hsf-ias/logs/ci_r8_all.txt`、`logs/ci_r8b_all.txt`、`logs/ci_r9_all.txt`、`logs/ci_r10_all.txt`、`logs/ci_r11_all.txt`） |
| 发布面↔可达面 | `reachable=58 == published=58`（删除两个死码后）；证据等式 `58 = 54 + 3（仅向量：E_CODE_COUNTY、E_TYPE_FOREIGN、E_TYPE_eventId）+ 1（豁免 E_PROJ_RANGE）` | `python scripts/conformance.py selftest` |
| 语料自证（第九轮） | `samples` 出 55 份（1 合法 + 53 负 + 1 重复）；`verify` 整批比对逐条预期 `cases=56 violations=0 accepted=1 duplicates=1 rejected=53` | `python scripts/conformance.py samples logs/conformance/samples && python scripts/conformance.py verify logs/conformance/samples` |
| 命令面自证（第十轮） | `clitest` 双向核对广告清单与 AST 实读模式集合（`modes=7/7`），并把每个广告模式经 `main([...])` 实跑断言退出码与结论行：现测 `clitest=PASS cases=18 violations=0`（第十一轮补 `--help` 断言后为 `cases=19`，见上）。修前现场 `logs/clitest_1.txt`（`violations=9`）、`logs/clitest_2.txt`（`IndexError: list index out of range`）。`selftest`/`fingerprint` 在 helper 改名前后数值一致（`cases=66`、`df647b45…`），证明只动命令面 | `python scripts/conformance.py clitest` |
| 文档面自证（第十一轮） | `doc_surface.py selftest` 现测 `PASS cases=18 violations=0`（8 条红判定各自命中 + 5 条绿用例不串判 + 4 张命令面表非空 + `ARG_HINTS` 选项覆盖）；`doc_surface.py check <仓库根>` 现测 `PASS cases=22 violations=0 files=55`（`cases` = 文档里被引用的命令条数，`files` = 被扫描文档数）。**首版 `check` 报出的 3 条全部为真**：`--help` 未实现（→ 补实现）、`manifest`/`fingerprint`/`supply_chain sast` 无可复制调用（→ `docs/05`/`docs/06` 补命令块）。本工具自身也在被核对名单里（假模式 `doc_surface.py auditdocs` 会被判红，不接受自己例外） | `python scripts/doc_surface.py selftest`；`python scripts/doc_surface.py check ..`（留痕 `logs/doc_surface_r11.txt`、`logs/doc_surface_r11_selftest.txt`） |
| 文档面红证明（第十一轮，管线级） | 临时新建 `docs/zz-redproof.md` 写四条假命令 → `DOC-SURFACE FAIL cases=25 violations=4`，四个来源各命中一次（`conformance.py frobnicate`、`ci.sh deploy`、`doc_surface.py auditdocs` 三条模式违规 + `supply_chain.py all --strict` 一条选项违规）→ `STATIC_EXIT(red)=1`；删除文件复跑 → `PASS cases=22 files=55`、`STATIC_EXIT(green)=0`、现测 `INJECTION_FILE_ABSENT=True`。补上 `clitest` 到不了的层：`clitest` 只自证单个工具，文档↔命令面只能在管线层判 | `bash scripts/ci.sh static`（留痕 `logs/doc_surface_redproof.txt`） |
| 红-绿注入 | 8/8 变红且还原后两个文件均 `restored=True`。**契约面（跑 selftest）**：RED-A 加死码 FAIL(violations=4)、RED-B 删活码 FAIL(violations=4)、RED-C 取消截断 FAIL(violations=2, known_limitations=0)、RED-D 放宽深度——**注入前 PASS（该漏洞直接催生决策 4）→ 加基线后 FAIL(violations=1)**。**工具面（重生成语料后跑 verify）**：RED-E 让 `REJECTED` 丢错误码 FAIL(violations=53)、RED-F 让负样本共用 `eventId` FAIL(violations=43, duplicates=43)。**命令面（跑 clitest）**：RED-G 从 `USAGE_MODES` 删一个已实现模式 FAIL(violations=3, modes=6/7)、RED-H 把 `manifest` 的 `return 0` 改 `return 1` FAIL(violations=3, modes=7/7) | `python scripts/conformance_redproof.py`（留痕 `logs/conformance_red_inject.txt`，运行日志 `logs/redproof_r10.txt`；工具入仓但不入 `ci.sh`，因其会临时改写源文件） |
| 回归面 | 既有 10 个服务套件计数与第七轮**逐位相同**（274+69+32+106+71+40+179+25+37+25=858），证明本轮只动了清单表达位置与死码，未动任何判定行为 | `bash scripts/ci.sh unit` |

**过程事实（保留以防误读）**：RED-C 的第一版实现是"未捕获异常 → exit=1、stdout 无结论行"。
崩溃不是判定——与第七轮 `sdl_r7_b.txt`（工具 `ValueError` 崩溃被误当成契约结论）同一类错误。
已改为捕获 `ContractError` 后输出明确 staleness 失败行，表中数字为修正后复跑。

## 未覆盖 / 后续

- `check` 的判定路径现已被 `verify` 逐条自证（现测 `cases=56 violations=0 accepted=1 duplicates=1 rejected=53`），
  但语料仍是 **HSF 侧生成**的示例：没有真实伙伴用它跑过自己的发送器，端到端有效性尚未被任何外部方验证
  （`docs/28` G-18，依赖 pilot 窗口）。
- REST（rs/uplink）与 MQTT topic 面仍无同类一致性检查（G-17 原样）；本工具只覆盖 `partner_event` 事件面。
- 本工具的 `samples` 与 `verify` 在第十三轮前存在两条假绿通道：`samples` 无条件 return 0（不存在变红路径），`verify` 缺 `expected.json` 时现场重造语料再自验。两条已闭合（前者回读磁盘、后者直接判 FAIL），但**残面上界**仍在：门禁只判「全空」，「扫到 1 条本该 40 条」需运行时 OpenAPI/supergraph 对账 → `docs/28` **G-19**（需平台 owner 联调窗口）。
- 基线工件落在 `services/common/hsf_common/contracts/`（纳入版本控制），而 `selftest` 证据 JSON 落在被
  `.gitignore` 排除的 `logs/`；原始产物持久化仍是平台 owner 决策（R-34/R-35 同一缺口）。
- `clitest`（第十轮）只自证 `conformance.py` **自己**的命令面：模式清单、退出码、结论行前缀；第十二轮补文档面与 CLI 调用写法，**第十三轮**再补三类同族断言——非法位置参数必须 exit=2（不得静默忽略）、`samples` 必须回读磁盘核对份数、语料目录不得落在被审计仓库内（`_corpus_target()`），`clitest` 现测 `cases=26`；判定与证据见 **ADR-HSF-040**。网关 CLI、
  REST 与 MQTT 侧"文档承诺 vs 实际行为"仍无同类断言（`docs/28` G-17 原样），本 ADR 不声称覆盖了它们。
- `doc_surface`（第十一轮）解的是**文档 ↔ 命令面**，不是**文档 ↔ 真实行为**：它核对模式名与长选项是否存在于
  工具命令面，不执行任何命令，因此"选项存在但语义与文档描述不符""文档描述的行为与实际输出不符"仍判不出来。
- `doc_surface` 的两个清单：被检**工具**名单原是白名单（第十一轮只登记 `conformance` / `conformance_redproof` /
  `supply_chain` / `sdl_contract_check` 四个 Python 工具加 `ci.sh`，新增工具须显式登记否则门禁静默不覆盖它）——
  **第十二轮已闭合**：`TOOL_RE` 改为 `scripts/*.py` 自动发现，新工具落进目录即被核对，同时删掉三个一次性
  reader 改为统一读法（`USAGE_MODES` 优先、退到 argparse `choices`），`selftest` 相应新增"落进即核对"用例并
  由 `cases=18` 增至 `cases=22`（`check` 由 `cases=22` 增至 `cases=24`，见 ADR-HSF-039 与 `docs/25` §17.15.3）。
  **仍是白名单的部分**：引用点只扫 `README.md`、`docs/*.md`、`docs/adr/*.md`、`scripts/ci.sh`、
  `hsf-ias/ci/pipeline.yaml`（现测 55 个文件），`services/**` 代码注释与 `k8s/`、部署脚本里的命令抄件不在范围；
  被自动发现的只有 `*.py`，`deploy.sh`/`build.sh` 等 shell 脚本的位置参数常与主机名/路径混写，误报率高于收益，
  仍按 ADR-039"未覆盖"留档。
- REST 面的文档↔代码对账**不在本 ADR 范围内**（第十一轮曾把它记在 G-17 待办），第十二轮由
  **ADR-HSF-039** 单独承载；本 ADR 的 self-proving 范式（工具自证 + 台账被审 + 不接受自己例外）为其沿用。
- 未部署、未联调、**未提交**；`hsf/cmd` 仍关闭、`ACTUATION_ACCEPTED=False`、`WEATHER_MODE=off` 均未变。
