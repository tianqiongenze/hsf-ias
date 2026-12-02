# ADR-HSF-045：最大门禁面必须自证（`static_gate.py` 规则夹具覆盖 + 空扫描面显式判红）

| 字段 | 值 |
|---|---|
| 状态 | Proposed（待平台 owner 批准，与 ADR-HSF-030~044 同批） |
| 日期 | 2026-12-02 |
| 决策轮次 | 第十八轮 |
| 关联 | `docs/25` §17.21、`docs/28` AB-33 / G-21、`docs/27` CTR-16、ADR-HSF-040（空面必红/参数纪律）、ADR-HSF-044（shell 入口纪律）、`hsf-ias/scripts/static_gate.py`、`hsf-ias/scripts/ci.sh` |

## 背景

`static_gate.py` 是 `ci.sh static` 的第一把门禁，也是规则最多的一把：14 个检查函数加每文件规则，
源码里 `findings.append(("名字", …))` 一共 22 个规则名（tidb-read / 保留字裸用 / CHAR(12) / PartyRef /
JSONResponse\*generate_latest / CDN引用 / ioredis / federation Schema / iot缺timescale DSN /
sim规则引擎残留 / 新服务缺探针limits / gw缺RATE_MODE\|RATE_SVC / gw缺查询护栏 / E2E<25 /
三期新服务 / rs纯CPU / uplink transport / 角色解析单一来源 / 分页钳制单一来源 / 三期tag不一致 /
读文件失败 / 扫描面为空）。`docs/07` V2-13 从二期起就把"`static_gate.py` 全绿"写成验收口径。

但它**没有 selftest**。也就是说，`SUMMARY violations=0 files=232` 这句绿灯，历史上只被证明过
"这一次没响"，从未被证明过"规则还会响"。第十三轮的取证（ADR-HSF-040 表 1）只回答了一个更弱的问题：
`--root` 传错时会红——而那次变红的 20 条违规来自 federation/iot 等**其它**规则，属巧合命中，
不是本门禁自己声明的判定。同类缺口本轮之前只在别的门禁上补过（第七轮 SDL、第十二轮 REST、
第十三轮空面、第十四轮 MQTT、第十七轮 shell），最大的这一把反而一直靠人眼。

本轮另两处实证：
1. 把参数上界守卫改成"照常打印但退出码 0"之前，先试的是"守卫改永假"——结果 `selftest` 沿
   `main → selftest → main` 无界递归（每层重扫真实仓库），反证驱动跑 5 分钟不收敛被人工终止。
   上界守卫不只是"拒参数"，它同时是自证流程的递归边界。
2. `selftest` 里对 `main(["check","DUMMY"])` 的实跑断言最初直接取返回值，而 argparse 的"参数不对"
   是 `raise SystemExit(2)` 不是 `return 2`：整个 `selftest` 因此中途蒸发，进程以 2 退出且
   **一行输出都没有**——看起来像"参数被正确拒了"，实际是自证链条断了。假绿的反面（假红）同样是假证据。
3. 自证夹具与另一把门禁相撞：为了让 ioredis 规则可红，`FIX` 里必须放着被禁字面量，于是本轮第一次
   跑全量 CI 就在 supply 段变红（`hsf-ias/logs/ci_r18_pre_final.txt`：
   `[sast] status=FAIL violations=3(blocking=1)` → `❌ SUPPLY-CHAIN BLOCKED: sast`）。
   这说明"门禁的源码"从来不是扫描面之外的东西——第十七轮及以前 `✅ SUPPLY-CHAIN OK` 一直成立，
   只是因为没人在检测器里放过被检样本。

## 决策

1. **规则名从本文件源码自述**。`advertised_rules()` 用 AST 读 `findings.append(("名字", …))` 的第一个
   字符串字面量，得到 22 条规则名。不在别处维护第二份规则清单——能被漏登记的核对迟早会漏
   （口径同 ADR-HSF-038 决策 2、第十二轮 `doc_surface.py` 的 `scripts/*.py` 自动发现）。
2. **损坏夹具必须把每一条规则名至少打红一次**。`selftest` 在临时目录里造一套刻意损坏的仓库
   （单一来源的正主写成合规，才有对象可比），跑与 `check` **完全同一条** `run(root)` 路径，
   然后断言 `advertised_rules() - fired == ∅`。新增规则却没配红证明夹具 → `selftest` 当场红。
   `check_file` 只对被 `iter_files` 交出来的文件生效，所以"读文件失败"这条用目录冒充 `.py`
   直接调用它来证明。
3. **空扫描面显式判红**。新增规则名"扫描面为空"：`files=0` 即违规，不再依赖其它规则巧合命中。
   这是第十三轮「扫不到东西不得报绿」口径第一次落到 `static_gate.py` 自己头上。
4. **命令面自述 + 参数界结构化**。补 `USAGE_MODES=("check","selftest")`、`ARG_HINTS`、`USAGE`，
   并新增 `ARG_SPEC = {mode: (min, max)}`；`advertised_positional()` 把 `[--root 仓库根]` 这类
   以 `--` 开头的**旗标**与位置参数分开计数（ADR-HSF-042 的方括号启发式会把 `--root 值` 误计为
   位置参数），`selftest` 断言 `ARG_SPEC[mode].max == advertised_positional(mode)` 且 `min <= max`。
   `check` 的旗标面交给 argparse（未知旗标、缺值、多余位置参数本来就各判 `exit=2`），
   不再另造一个小解析器；`selftest` 无旗标面，故由 `arity_error` 直接守上界。
5. **`argparse` 的退出码必须过收口**。新增 `call_rc()` 捕获 `SystemExit`，`selftest` 的参数纪律
   五例（`selftest` 多带参数 / `check` 带位置参数 / 未广告模式 / `--root` 缺值 / 未知旗标）
   全部经它取码，否则报告行根本不会产出。
6. **接进 `ci.sh static`，`selftest` 先于 `check`**，与第十轮起所有门禁同一形状；
   `arg_probe.py` 只扫 `SAFE` 模式，`static_gate.py selftest` 落地后即纳入其射程（`cases` 由 10 增至 11）。
7. **自证产物与 SAST 相撞时，改台账不改规则**。本轮第一次跑全量 CI 即
   `❌ SUPPLY-CHAIN BLOCKED: sast`：`static_gate.py` 为了证明 ioredis 规则可红，`FIX` 夹具里必须放着
   被禁字面量，而 `supply_chain.py` 的 SAST 扫整个 `scripts/`。处置是三条，方向一律是"让静音更难"：
   （a）新增精确到"某文件某一类字面量"的 `TRIAGE` 台账（逐条出现在证据里，不做整文件静音）；
   （b）`contains` 从单字符串扩成**一组标识符且全部命中**（`_needles()` + `all(...)`），
   台账因此不必抄写被禁字面量——第一版抄了，`supply_chain.py` 当场多出一条新命中；
   （c）新增 `_stale_triage()`：**一轮都不命中任何发现的台账条目按阻塞处理**，
   台账写错 `contains` 或命中早已消失都不再是"免费的静音"。

## 后果

- 正面：`SUMMARY violations=0 files=232` 现在有一条与之配对的证据——同一轮里 22 条规则名
  有 21 条被夹具打红（第 22 条"扫描面为空"由空面夹具命中）。规则被改哑（例如把 CDN 判定改成
  永假）不再可能悄悄过 CI；反证见 `hsf-ias/logs/vac18/`。
- 正面：`--root` 传错的红灯从此可归因（"扫描面为空"），不再与真实违规混在一起。
- 正面：分诊台账从此**必须承重**。一条不命中任何发现的条目会让 `sast` 直接 FAIL，
  `decoy_off` 变异还顺带显出旧形状的样子——证据行写着 `blocking=1` 而结论是 `status=WARN`、exit=0。
- 成本：`ci.sh static` 多一次全仓扫描（`selftest` 内含一次 `run(真实仓库)` 用于"扫描面非空"断言），
  实测整段 `static` 仍在 1 分钟内。
- 风险：规则名以**字面量**为契约。若将来把 `findings.append` 改成带变量名的包装，
  `advertised_rules()` 会读到 0 条并立刻报"规则名自述失效"——是显式红，不是静音。

## 明确未做（不在本 ADR 范围内）

- `sdl_contract_check.py` 仍无 `selftest`（四条比较口径从未机器自证）→ 登记为 **G-21** 剩余，下一轮。
- `ARG_SPEC` 的**下界**（`min>0`，即"必须给参数"的模式）尚未在任何工具上生效：本仓所有工具的
  仓库根/目录参数都可省（有默认值）。真正需要下界的是 `conformance.py samples <目录>`/`verify <目录>`
  一类，待逐工具核实现状后再补，不在本轮塞进无人走的代码。
- 其余已配 `arity_error` 的门禁（`doc_surface`/`table_audit`/`arg_probe`/`ci_env`/
  `rest_contract_check`/`mqtt_topic_check`/`shell_surface`）仍用方括号启发式，未迁到 `ARG_SPEC`。
- 真机/真集群调用矩阵仍属 **G-20**，需要 broker 维护窗口与凭证。

## 验证

| 判定 | 命令 | 现测 |
|---|---|---|
| 规则名自述 | `python hsf-ias/scripts/static_gate.py selftest` | `STATIC-GATE-SELFTEST PASS cases=14 rules=22 fired=21 violations=0`（`hsf-ias/logs/sg_selftest_r18b.txt`；`logs/sg_selftest_r18a.txt` 是用例扩到 14 条之前的同型绿 `cases=12 rules=22 fired=21`） |
| 真实仓库仍绿 | `python hsf-ias/scripts/static_gate.py check` | `SUMMARY violations=0 files=232` → `✅ STATIC-GATE OK` |
| 历史调用形状不破 | `static_gate.py`（裸）、`--root .`、`check --root .` | 三者均 `exit=0` |
| 参数纪律五例 | 上表 `selftest` 内断言 + 直跑 `check DUMMY` / `selftest DUMMY` / `frobnicate` / `--force` / `check --root` | 五例全部 `exit=2` |
| 承重墙反证 | `python hsf-ias/logs/vac_r18.py` | `VAC_R18 PASS cases=15 violations=0 STRAY=0`，7 处变异各把**对应夹具用例**判红（原件 `hsf-ias/logs/vac18/`） |
| 台账承重反证 | `python hsf-ias/logs/vac_r18_stale.py` | `VAC_R18_STALE PASS cases=4 violations=0`、`STRAY=0`：`stale_needle`/`decoy` 让 `sast` exit=1，`and_any` 让 `selftest` exit=1，`decoy_off`（同一诱饵 + 摘掉 `or stale`）回到 exit=0——证明红确实由该分支产生 |
| SAST 现状 | `python hsf-ias/scripts/supply_chain.py sast` | `[sast] status=WARN violations=3(blocking=0)`，三条逐条可见并标 `triaged:false-positive`×2 / `triaged:accepted-risk`×1（`hsf-ias/logs/sast_r18.txt`）；修复前同一棵树是 `status=FAIL violations=3(blocking=1)`（`logs/ci_r18_pre_final.txt`） |
| 全量门禁 | `bash hsf-ias/scripts/ci.sh all`（不带 `PYTHON=`） | `exit=0`，`hsf-ias/logs/ci_r18_final_all.txt` |
