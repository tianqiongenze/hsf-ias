# ADR-HSF-042：参数个数也是契约——门禁的调用形状必须由广告同源推导，多余参数即 exit=2

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 第十五轮登记，待平台 owner 认可；未部署，未改动任何运行时代码/阈值/授权面） |
| 日期 | 2026-11-30 |
| 关联 | `docs/28` 新增 **AB-29**、新增 **G-21**（并闭合 G-19 的「参数纪律各门禁不同源」残面一角）；`docs/25` §17.18；`docs/06` §12.2 门禁清单；ADR-HSF-040（空面必红与错根矩阵，本 ADR 是同一条纪律的第二半）、ADR-HSF-038 决策 10（`clitest`：没被执行过的命令不算门禁）、ADR-HSF-041（本轮同批上线的 MQTT 主题面门禁） |

## 背景

第十四轮把 MQTT 主题面写成退出码之后，第十五轮先做的不是加规则，而是**回头审上一轮加的东西**：
`docs/28` AB-27（ADR-HSF-040）声称"非法参数即 exit=2"已经被各门禁同源实现。取证脚本
`hsf-ias/logs/arg_probe.py`（结果 `hsf-ias/logs/arg_matrix_r15.txt`）把 `scripts/*.py` 每个已发布模式
用「模式名 + 一个无意义参数」实跑一遍，与裸跑对比退出码：

```
  conformance.py             fingerprint  plain_exit=0 extra_exit=2  ok
  conformance.py             selftest     plain_exit=0 extra_exit=2  ok
  conformance.py             clitest      plain_exit=0 extra_exit=2  ok
  doc_surface.py             selftest     plain_exit=0 extra_exit=0  SILENT-IGNORE
  mqtt_topic_check.py        selftest     plain_exit=0 extra_exit=0  SILENT-IGNORE
  rest_contract_check.py     selftest     plain_exit=0 extra_exit=0  SILENT-IGNORE
  supply_chain.py            selftest     plain_exit=0 extra_exit=2  ok
ARG-DISCIPLINE cases=7 silent_ignore=3
```

后果不是"报错不好看"，而是绿灯的含义被削弱：CI 里把 `selftest` 与 `check <仓库根>` 的两行复制粘贴串行、
或给无参模式多带一个路径，工具照跑照绿，于是"这条门禁跑过"不再等于"这条门禁按广告的调用形状跑过"。
这与第十三轮的「扫不到东西不得报绿」是同一类缺陷——**静默忽略**，只是这一次被忽略的是参数而不是文件。

`mqtt_topic_check.py` 当时已有 `if len(argv) > 3: return 2`，但只挂在 `check` 分支上，`selftest` 分支
漏了；同类"上界写了两处、只生效一处"的形态正是 ADR-HSF-040 要防的。

## 决策

1. **广告的调用形状即参数契约**：三个工具（`mqtt_topic_check.py`、`rest_contract_check.py`、
   `doc_surface.py`）各新增 `arity_error(mode, extra)`，上界**从既有 `ARG_HINTS` 的方括号个数推导**
   （`" [仓库根]"` → 1，`""` → 0），不新增一份平行规格。理由：`ARG_HINTS` 已经是 AB-25（文档抄件必须
   等于工具命令面）的对账来源，再写一张表就是两个真值。
2. **守卫放在 `main()` 的模式分派之前**，命中即打 `USAGE` 到 stderr 并 `return 2`。放在分派之前才能覆盖
   全部已广告模式；`-h`/`--help` 与未广告模式走各自既有分支（未广告模式仍 `exit=2`）。
3. **删除 `mqtt_topic_check.py` 里 `check` 分支的局部 `len(argv) > 3` 判重**，避免同一上界两处不同源。
4. **断言必须是实跑**：三个工具的 `selftest` 各新增 3 例——(a) `arity_error()` 的界与 `ARG_HINTS`
   方括号数同源；(b) `main([prog, "selftest", "DUMMY_VALUE"])` 实跑 `exit=2`；(c) 未广告模式实跑 `exit=2`。
   依 ADR-HSF-038 决策 10，只测纯函数不算门禁（纯函数对、忘接分派是最常见的回归形态）。
5. **本 ADR 不放宽任何面**：不新增白名单、不改 `DOC_GLOBS`/服务清单、不改 k6 阈值、不动 broker ACL 与
   `ACTUATION_ACCEPTED=False`。改动面仅三个离线工具 + 文档回写。

## 验证

| 断言 | 命令 | 现测 |
|---|---|---|
| 修前真值（缺陷存在） | `python hsf-ias/logs/arg_probe.py` | `cases=7 silent_ignore=3`（`hsf-ias/logs/arg_matrix_r15.txt`） |
| 修后全 ok | `python hsf-ias/logs/arg_probe.py` | `cases=7 silent_ignore=0`（`hsf-ias/logs/arg_matrix_r15_after.txt`） |
| 断言非空转 | 把 `main()` 守卫改成 `if False:` 后跑 selftest | 三个工具全部 `exit=1`（`hsf-ias/logs/vac/*.out`） |
| 各门禁 selftest | `mqtt_topic_check.py selftest` / `rest_contract_check.py selftest` / `doc_surface.py selftest` | `PASS cases=32` / `PASS cases=18` / `PASS cases=24` |
| 门禁链未退化 | `bash scripts/ci.sh all` | exit=0，见 `docs/25` §17.18 与 `hsf-ias/logs/ci_r15_all.txt` |

## 未覆盖（诚实边界）

- **文案与规格仍同源在文本上**：上界从 `ARG_HINTS` 的方括号个数推导，改提示文案即改契约——把它换成结构化
  `ARG_SPEC = {mode: (min, max)}` 并由 `doc_surface.py` 核对两者同源，登记为 **G-21** 而非本轮完成。
- **shell 侧未纳入同一口径**：`ci.sh` 之外的 `deploy.sh`/`build.sh` 的多余参数只做了 `bash -n` 语法检查，
  真跑需要流水线环境（与 G-17 的 supergraph 半边同批外部输入）。
- `check <仓库根>` 传一个"存在但内容为空"的目录，仍只由「空面必红」间接兜住，本轮没有加"仓库根必须含
  `hsf-ias/scripts/`"这类形状断言。
- 其余工具的模式集合仍非同一口径：`static_gate.py` 已在第十八轮迁到 `USAGE_MODES` 并首次使用结构化  `ARG_SPEC`（见 ADR-HSF-045），`sdl_contract_check.py` 只手工读 `--quiet`、没有模式面声明，  `supply_chain.py` 走 argparse `choices`；除 `static_gate.py` 外的界仍由方括号文案推导——G-21。
