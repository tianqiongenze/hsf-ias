# ADR-HSF-044：shell 入口的未广告参数必须 fail-closed（第十七轮）

- 状态：**Proposed**（2026-12-02 第十七轮在工作区落地，待批）
- 日期：2026-12-02
- 决策者：平台/后端（提出），运维/部署 owner（**待认可**——本 ADR 改变的是部署期脚本的调用形状）
- 关联：`docs/25` §17.20、`docs/28` AB-32 / G-21、`docs/27` CTR-15 / §6 第十二件、
  ADR-HSF-040（发布面即命令面）、ADR-HSF-042（调用形状即契约）、ADR-HSF-043（门禁环境必须自证）、ADR-HSF-029（伞形边界）

## 背景

第十五轮把“多带一个参数即红”做成 Python 侧同源规则（ADR-HSF-042），第十六轮把它接进 `ci.sh static`
并把纪律推到门禁环境（ADR-HSF-043），同时在 `docs/25` §17.19.5 留下一句“剩余半边”：shell 侧只做了 `bash -n`。

本轮去补那半边时实读 `hsf-ias/scripts/*.sh`：**八个脚本里除 `dep-device.sh` 外没有一个读 `$1`/`$#`**。
其中六个直接触达副作用工具（`deploy.sh` 15 处 `kubectl`、`build.sh` 11 处 `docker build/push`、
`gen-secrets.sh` 24 处 `openssl` 与真值文件写入、`init-ts.sh` 17 处 `kubectl exec`/DDL、
`smoke-import.sh` `docker run`、`seed_sim.sh` 6 处 `curl` 含写时序）。后果不是“文档没写清”而是：

- `bash scripts/deploy.sh --dry-run` ＝ 真的 apply 全量清单、删旧 Deployment、滚动更新；
- `bash scripts/gen-secrets.sh --rotate` ＝ 真的往 `k8s/gen/hsf-secrets.env` 写新口令（而轮换需要按
  `CONVENTIONS.md` §2.18 的顺序配套组件改密 + 全量服务滚动）；
- `bash scripts/seed_sim.sh --dry-run` ＝ 真的向 `/sim/tick` 写 5 步 × 48 台读数；
- `bash hsf-ias/scripts/ci.sh static --only land` ＝ 跑完整 static 段并报告该段结论。

Python 侧那套纪律在这里整体失效，因为 shell 侧没有“模式”可核对——只有“根本没看参数”。

## 决策

1. **未广告参数一律 `exit 2`**，且发生在触达任何副作用工具**之前**：六个破坏性脚本 + `dep-device.sh`（补上界）
   + `ci.sh`（补 `$#>1`）。用法文案写清“本脚本没有 `--dry-run`”，不去假装支持一个未实现的旗标。
2. **入口纪律进门禁**：新增离线只读工具 `hsf-ias/scripts/shell_surface.py`，七条判定
   （`E_SH_UNGUARDED_SIDE_EFFECT` / `E_SH_SILENT_IGNORE` / `E_SH_SHORT_ARG_ACCEPTED` /
   `E_SH_PROBE_TIMEOUT` / `E_SH_BLIND_SCRIPTS` / `E_SH_BLIND_TOOLS` / `E_SH_NO_SHELL`）+ 一个只计数不判红的
   观察值 `same_shape`；接进 `ci.sh static` 每轮跑。
3. **探测必须在沙箱里，且必须自证跑得动**：脚本复制进 `mkdtemp`，16 个副作用工具由 PATH 前置替身接管并以 44 退出；
   `resolve_bash()` 先跑通 `printf ok` 才算找到壳，一个都不通则判 `E_SH_NO_SHELL`。
   “绿”的含义因此是**在假工具面前也没往前走一步**，而不是“脚本跑通了”。
4. **门禁不得自指代跑**：`ci.sh` 见到 `HSF_PROBE=1` 直接 `exit 3`（第十六轮 `arg_probe` 自指递归导致
   1939 个 python 进程，同类教训）。
5. **每条判红分支都要被反证**：`hsf-ias/logs/vac_r17.py` 单锚点永假变异，断言的是“对应夹具那条用例翻红”，
   不是“脚本整体变红”。

## 后果

**正面**：打错一个旗标不再等于变更已发出；破坏性入口的调用形状第一次有机器看守；同一顺带覆盖了 `ci.sh`
的多余参数；本轮无运行时行为变更（契约指纹不变、端点/主题/表结构未动）。

**代价 / 风险**：
- 替身面只覆盖清单里的 16 个工具，脚本若经其它路径触达外部状态仍看不见（真机调用矩阵属 G-20 / 运维窗口）；
- 沙箱探测每个脚本最多 3 次子进程调用，`ci.sh static` 增加约 2–3 秒；
- `same_shape` 不判红，靠人工看数字趋势；
- 习惯“给 `deploy.sh` 传旗标”的人会突然拿到 `exit 2`——这是刻意的（宁可拒绝也不静默变更），
  但需要运维 owner 认可“不支持 dry-run”这一口径，或另建真正的预览通道（如直接
  `kubectl -n hsf-prod apply --dry-run=client -f k8s/00-base.yaml`）。

**明确未做**（不在本 ADR 范围内）：`ARG_HINTS` 结构化为 `ARG_SPEC = {mode: (min,max)}`、
`sdl_contract_check.py`/`static_gate.py` 从 argparse `choices` 迁到 `USAGE_MODES`（G-21 剩余）；
镜像/真集群侧的 `--dry-run=server` 预览；`seed_sim.sh` 内置的演示口令默认值（R-33，待产品裁定）。

## 验证

| 项 | 证据 |
|---|---|
| 红基线（守卫前） | `hsf-ias/logs/shell_check_r17_red.txt`：`SHELL-SURFACE FAIL scripts=8 tool_refs=10 same_shape=7 violations=7` |
| 绿（守卫后） | `hsf-ias/logs/shell_check_r17_green.txt`：`SHELL-SURFACE OK scripts=8 tool_refs=10 same_shape=2 violations=0` |
| 真树直跑（不经替身） | 6 个脚本 `--dry-run` 全 `exit=2`；`dep-device.sh A B C D` `exit=2`；`ci.sh static extra` `exit=2` |
| 夹具 | `shell_surface.py selftest` → `PASS cases=14 scripts=8 tool_refs=10 violations=0` |
| 反证 | `hsf-ias/logs/vac_r17.py` → `VAC_R17 PASS violations=0`；原件 `logs/vac3/shell_surface_{hits,blind_tools,no_shell,blind_scripts}.out`（各 `violations=1`）与 `logs/vac_r17.out` |
| 无参路径未变 | `bash -n` 8/8；`git diff --numstat` 6 个脚本 `deleted=0`、`dep-device.sh` `1/0`（`deploy.sh` 那 1 行删除属本轮之前未提交的 StatefulSet 改动） |
| 全量门禁 | `bash hsf-ias/scripts/ci.sh all`（不带 `PYTHON=`）→ `exit=0`，`hsf-ias/logs/ci_r17_final_all.txt` |
