# ADR-HSF-046：参数界全量结构化 + 最后一把无自证门禁（`sdl_contract_check.py`）补齐

| 字段 | 值 |
|---|---|
| 状态 | Proposed（待平台 owner 批准，与 ADR-HSF-030~045 同批） |
| 日期 | 2026-12-02 |
| 决策轮次 | 第十九轮 |
| 关联 | `docs/25` §17.22、`docs/28` G-21 / AB-34、`docs/27` CTR-13、ADR-HSF-042（参数纪律）、ADR-HSF-045（门禁自证，`static_gate.py` 先例）、`hsf-ias/scripts/{doc_surface,table_audit,arg_probe,ci_env,rest_contract_check,mqtt_topic_check,shell_surface,conformance,sdl_contract_check}.py`、`hsf-ias/scripts/ci.sh` |

## 背景

第十八轮（ADR-HSF-045）把最大的门禁 `static_gate.py` 补上了「规则名自述 + 损坏夹具 + `ARG_SPEC`」，
但 ADR-045「明确未做」列出了两个尾巴，本轮把它们全部收掉：

1. **其余七把门禁的参数界仍从 `ARG_HINTS` 方括号文案推导**（`doc_surface` / `table_audit` /
   `arg_probe` / `ci_env` / `rest_contract_check` / `mqtt_topic_check` / `shell_surface`）。
   方括号启发式有两个已知缺陷（ADR-045 §决策 4）：表达不了「必须给几个」（下界），
   且把 `--root 值` 这类旗标-取值对误计为位置参数。文案改一个字就同时改了退出码契约——
   契约本体住在一段给人看的提示串里。
2. **`sdl_contract_check.py` 至今没有 `selftest`，也没有模式面声明**：第七轮落地的四条比较口径
   （根字段双向穷尽 / 实体节选视图 / enum-input 穷尽 / 默认值不参与而可空性参与）从未被机器自证，
   `docs/27` §6 的错根矩阵里它只有「传仓库根 → usage 红」与 `fields=0 → FAIL` 两道面守卫；
   `G-21` 原文记为「`scripts/sdl_contract_check.py --quiet` 是它唯一的旗标（没有模式面声明，
   也没有 `selftest`）」。

## 决策

1. **`ARG_SPEC = {mode: (min, max)}` 全量铺开**。上述七把门禁 + `conformance.py` 全部补上结构化
   参数界；`arity_error()` 改读 `ARG_SPEC` 的 max，`advertised_positional()` 从文案推导
   **可选**位置参数数（`--` 开头的旗标与 `<形状>` 必给参数不计），`selftest`/`clitest` 断言
   `max − min == 文案可选数`——结构与文案互相对账，单改任何一侧即红。
2. **下界首次启用**。`conformance.py` 的 `check` 广告形状是 `<文件或目录>...`，缺路径本来就在
   `main()` 里 `exit=2`；本轮把「至少 1 个」写成显式契约 `ARG_SPEC["check"] = (1, 1)`，
   `clitest` 新增对账断言（下界被改掉即红）。上界按「min + 文案广告的可选位置参数数」写：
   `check` 文案里两个方括号都是 `--` 旗标，故 `(1, 1)`；`...` 的可重复面是运行时行为而非
   文案承诺，不进 `ARG_SPEC`。`min=0, max=1` 的各工具保持原行为（仓库根可省）。
3. **`doc_surface.py` 升级为 ARG_SPEC 对账器**（与文档抄件门禁同批改造，否则它自己先红）：
   各工具面读取器（`_generic_surface` / `conformance_surface` / `supply_chain_surface`）一并读出
   `ARG_SPEC`；`scan()` 新增 `E_ARG_SPEC_MISMATCH` 判定——声明了 `ARG_SPEC` 的工具，键集合必须等于
   `USAGE_MODES`、`max−min` 必须等于其文案广告的可选位置参数数、`min` 不得大于 `max`。
   错一处即 `check` 整体 `exit=1`。`selftest` 同步扩到 28 例（含全仓对账零漂移断言与
   漂移样本必红夹具）。
4. **`sdl_contract_check.py` 补齐命令面与自证**：
   - 命令面：`USAGE_MODES=("check","selftest")` + `ARG_HINTS={"check":" [--quiet]"}` + `ARG_SPEC`
     全零界（`--quiet` 是旗标不是位置参数）；`main()` 改收 `argv`，历史调用形状
     `sdl_contract_check.py --quiet`（无模式前缀）保持 `exit=0`，`check DUMMY` / `frobnicate` /
     `selftest X` / 未知旗标一律 `exit=2`。
   - `selftest`（15 例）：把模块级 `DOCS` 指向临时合成文档、`code_block` 换成读合成子图 SDL 的
     替身，跑与 `check` **同一组** `parse_types/parse_decls/compare`（「selftest 绿的是另一个
     门禁」不可能发生，ADR-045 同口径），逐条证明：基线零漂移、根字段「文档有代码无」与
     「代码有文档无」双向命中、可空性漂移命中、实体声明字段类型漂移命中、实体节选不误报、
     enum/input 的未声明成员与漂移成员各自命中、缺围栏即 `doc_blocks()` 守卫红、
     `ARG_SPEC` 三处同源断言、`main()` 实跑参数纪律两例。
5. **接进 `ci.sh contract`，`selftest` 先于 `check`**，与第十轮起所有门禁同一形状；
   `arg_probe.py` 的 `cases` 由 11 增至 12（`sdl_contract_check.py selftest` 进入 `SAFE` 射程）。

## 后果

- 正面：参数契约本体从「给人看的方括号文案」迁到「机器可对账的结构」。文案改一个字而
  结构没跟上，`doc_surface check` 当场 `E_ARG_SPEC_MISMATCH`；结构改了而运行时守卫没跟上，
  各工具自己的 `selftest` 当场翻红。两处再也无法各改各的。
- 正面：`G-21` 的「七把门禁 + sdl 无自证」残面闭合；`docs/28` G-21 的剩余仅剩真机侧调用矩阵
  （G-20 同批外部输入）。
- 正面：SDL 四条比较口径从「写在该文件 docstring 里的承诺」变成「selftest 里逐条承重的判定」；
  与第七轮首跑的 13 处真漂移同一量级的回归从此有自动护栏。
- 成本：`ci.sh contract` 多跑一次 SDL selftest（合成夹具，秒级）；`doc_surface` 的工具面读取多一次
  AST 走查（全仓 `check` 实测仍在数秒内）。
- 风险：`ARG_SPEC` 以 AST 字面量为契约。若把声明改成函数调用或循环构造，`_arg_spec_modes()` 读到
  空表即回退到「不对账」——但该工具的 `selftest` 里「ARG_SPEC 与 USAGE_MODES 同源」断言仍会红，
  不产生静音。

## 明确未做（不在本 ADR 范围内）

- 真机侧参数调用矩阵（G-20）：需 broker/运维窗口，与第十七轮同批外部输入。
- `supply_chain.py` 的 argparse `choices` 未迁 `USAGE_MODES` 惯用法（其 `ARG_SPEC` 经
  `_arg_spec_modes` 可读，`supply_chain.py` 未声明该常量，属可选字段不对账）；
  `ci.sh` 的 shell 参数面由 `shell_surface.py` 守，不在本 ADR 重复。
- `conformance.py samples`/`verify` 的下界未启用（目录参数有默认值 `logs/conformance/samples`，
  裸跑是合法行为；启用 `min=1` 需先裁定「默认语料目录」是否保留）。

## 验证

| 判定 | 命令 | 现测 |
|---|---|---|
| 七把门禁 + conformance 自证 | `python hsf-ias/scripts/<tool>.py selftest` ×8 | `DOC-SURFACE PASS cases=28`、`TABLE-AUDIT PASS cases=12`、`ARG-DISCIPLINE PASS cases=14 probes=12`、`CI-ENV PASS cases=19`、`REST-CONTRACT PASS cases=18`、`MQTT-TOPIC PASS cases=32`、`SHELL-SURFACE PASS cases=14`、`CONFORMANCE selftest=PASS cases=66`（ci.sh all 汇总 `hsf-ias/logs/ci_r19_all.txt`） |
| SDL 自证 | `python hsf-ias/scripts/sdl_contract_check.py selftest` | `SDL-CONTRACT-SELFTEST PASS cases=15 violations=0`（venv 解释器） |
| SDL 真实仓库仍绿 | `sdl_contract_check.py check` / `--quiet` / `check --quiet` | 三者 `exit=0`，`drift=0 / fields=140 / enum_input_members=37` |
| SDL 参数纪律 | `check DUMMY` / `frobnicate` / `selftest X` / `--force` / `selftest --quiet` | 五例全部 `exit=2` |
| ARG_SPEC 对账 | `python hsf-ias/scripts/doc_surface.py check ../..` | `DOC-SURFACE PASS cases=38 violations=0`（E_ARG_SPEC_MISMATCH 零命中） |
| 下界承重反证 | `python hsf-ias/logs/vac_r19.py` | `VAC_R19 PASS cases=8 violations=0`：上界漂移→`E_ARG_SPEC_MISMATCH` exit=1、键集合漂移→exit=1、doc_surface 自身同源断言→exit=1、conformance 下界缺失→clitest exit=1、`check` 缺路径 exit=2 不回退、SDL selftest PASS、历史 `--quiet` exit=0、`check DUMMY` exit=2；`STRAY=0` |
| 全量门禁 | `bash hsf-ias/scripts/ci.sh all`（不带 `PYTHON=`） | `exit=0`（首跑 `hsf-ias/logs/ci_r19_all.txt`；文档回写后终跑 `logs/ci_r19_final_all.txt`：`DOC-SURFACE cases=38 files=63`、`TABLE-AUDIT files=60 tables=346`——ADR-046 本身进入扫描面）：10 服务 **858 passed / 0 skipped**、static 段 5 门禁 selftest+check 全绿（`files=241`）、contract 段 SDL selftest 15 + REST 18 + MQTT 32、partner 段 66/28/55/56、supply 段 WARN 0 阻塞 |
