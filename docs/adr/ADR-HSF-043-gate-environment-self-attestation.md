# ADR-HSF-043：门禁的环境前提必须自证——解释器与锁定依赖逐条核版，否则绿灯只等于「PATH 先撞到了谁」

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 第十六轮登记，待平台/runner owner 认可；未部署，未接 CI runner） |
| 日期 | 2026-11-30 |
| 关联 | `docs/28` 新增 **AB-30**、**AB-31**，新增 **G-22**；`docs/25` §17.19（另见 §16、§17.2 两次同型前史）；`docs/27` §6 第十一件与 CTR-14；`docs/06` §12.2/§12.3；`requirements-base.txt`（卷首「锁定依赖」声明）、`CONVENTIONS` §2.1；ADR-HSF-026（runner/provider 未指派，R-35）、ADR-HSF-034（供应链出证与 SKIP≠通过）、ADR-HSF-038 决策 2（单一来源）、ADR-HSF-040（空面必红、发布面即命令面）、ADR-HSF-042（被忽略的参数即假绿通道） |

## 背景

`bash scripts/ci.sh all` 的结论，此前取决于 PATH 上先撞到哪个 python。这不是假设，是**同型事故的第三次**：

1. `docs/25` §16 记录：「`ci.sh all` 在 common 收集阶段因缺 PyJWT 停止」，据此把全量 CI 判为未通过；
2. `docs/25` §17.2 把它**作废**：「PyJWT 2.10.1 在 `.venv-hsf` 中，失败源于误用系统解释器」——即当时的
   结论差异纯粹由解释器造成，与代码无关；
3. 第十六轮复跑（`hsf-ias/logs/ci_r16_all.txt`）同一形状再现：不带 `PYTHON=` 时落到
   `C:\Python314\python.exe`，land 服务在 pytest collection 阶段抛
   `MissingArgumentsAnnotationsError: Missing annotation for argument "info" in field "land_parcels"`，
   `1 error during collection`、exit=2；同一棵树带 venv 解释器（`hsf-ias/logs/ci_r16_final.txt`）**exit=0**、
   10 服务 858 passed。

关键是第 3 次比第 1 次更阴：那台机器**一个包都不缺**。`import fastapi / strawberry / jwt / yaml` 全部成功，
偏离的只是版本——系统解释器上是 `strawberry-graphql 0.327.7 / pydantic 2.13.4 / pytest 9.0.3 /
redis 7.4.0 / cryptography 49.0.0`，而 `requirements-base.txt` 锁的是
`strawberry-graphql==0.254.1 / pydantic==2.10.6 / pytest==8.* / redis==5.2.* / cryptography==44.*`。
所以「依赖能不能 import」这种体检抓不到它（第十六轮现测：系统解释器 16 条 `E_ENV_PIN_MISMATCH`，
其中 0 条 `E_ENV_MISSING`）。抓不到就意味着：一个「本地缺包」的红灯会被当成代码缺陷去查，而一个
「装了别的版本」的绿灯会被当成按锁跑过的证据——两头都是假信号，且都出现在放行门禁链上
（`docs/06` §12.3 的 DoD 明确把「CI/SBOM 全绿」当放行前置）。

`ci.sh` 里那一行 `PYTHON_BIN="${PYTHON:-python}"` 把整棵树的解释器选择交给了环境，而仓库同时声称
「依赖是锁定的」——**声称锁定却不核对，等于没锁**。这与本项目近几轮的立场同源：ADR-HSF-040
（扫不到东西的门禁不得报绿）、ADR-HSF-042（被静默忽略的参数就是假绿通道）。本轮把口径再推一格：
**门禁的前提（解释器、依赖版本）本身也要被门禁核对**。

顺带一条同轮教训，记在这里因为它改变了工具形状：把第十五轮的取证脚本 `arg_probe.py` 升格为门禁并接进
`ci.sh` 后，`check` 会去跑每个工具的 `selftest`，其中包含 `arg_probe.py selftest`，而它自己又会调
`check`——自指递归，指数级派生子进程，`tasklist` 一度出现 1939 个 `python.exe`（决策 6 的守卫即由此而来）。

## 决策

1. **新增离线门禁 `hsf-ias/scripts/ci_env.py`**：只读、不安装、不联网、不写仓库内文件。它核对三件事——
   当前解释器是谁（`sys.executable` + 版本）、被锁定的依赖在该解释器里是什么版本、调用方是否显式选择了
   解释器。判定：`E_ENV_NO_LOCK`（锁面为空）、`E_ENV_SPEC_UNSUPPORTED`（锁行不是 `包==版本` 形态）、
   `E_ENV_MISSING`（未安装）、`E_ENV_PIN_MISMATCH`（版本落在锁外）、`E_ENV_BLIND_VERSIONS`
   （枚举不到任何已安装分发包）、`E_ENV_SHADOWED`（未显式选择却存在项目 venv，即结论由 PATH 决定）。
   全部 blocking，`check` 有违规即 exit=1。
2. **锁文件是核对的唯一来源，规则不写第二份**：依赖行实读 `hsf-ias/requirements-base.txt` 与
   `hsf-ias/services/*/requirements.txt`，并**就地展开 `-r` 包含**——4 个服务的 requirements 只有一行
   `-r ../../requirements-base.txt`，不展开就把它们的依赖面读成 0 条（第十六轮夹具锁住该行为）。
   包名按 PEP 503 规范化比较（`PyJWT`/`pyjwt` 同一个包）。
3. **版本比较不实现 PEP 440**：`==X` 取字面相等，`==X.*` 取 `X.` 前缀相等，其余写法一律
   `E_ENV_SPEC_UNSUPPORTED` 变红。理由与 `supply_chain.py` 把未锁版本判 FAIL 同源——**宁可让改锁的人
   回来教工具，也不让工具去猜区间**。该语义有夹具断言锁住（`2.13.4` 不得被读成满足 `2.10.*`，
   `2.10` 与 `2.10.6` 都算命中 `2.10.*`）。
4. **`ci.sh` 显式选择解释器并声明选择理由**：优先级 `PYTHON` → `VIRTUAL_ENV` → 项目 venv
   （`.venv-hsf`/`.venv`，`Scripts/` 与 `bin/` 两种布局）→ `python`，并把 `CI_ENV_SOURCE` 导出为
   `PYTHON-env`/`project-venv`/`path-default`。`ci_env.py` 据此区分「调用方选的」与「PATH 撞到的」：
   只有后者且存在项目 venv 时才判 `E_ENV_SHADOWED`。**结果是文档里那条裸命令
   `bash scripts/ci.sh all` 现在在任何装有 `.venv-hsf` 的机器上都可复现**，不再需要先手动导出 `PYTHON=`
   （此前这一点只写在 `docs/25` §17.2 的行内注释里，等于没写）。
5. **环境核对先于一切测试**：`run_env` 在 `all` 与每个单段（`static`/`unit`/`contract`/`partner`/`supply`）
   之前跑，先 `selftest` 再 `check`。顺序即语义——依赖不符时不再产生半程红/半程绿的混合证据，
   而是先给出可执行的处置行（按锁文件重建隔离环境），并明确「不要放宽锁、不要跳过本门禁」。
6. **升格两个取证脚本为门禁，并禁止自指递归**：`hsf-ias/logs/table_audit.py` →
   `hsf-ias/scripts/table_audit.py`（第十五轮它抓到 `docs/27` CTR-12/13 少 12 格、`docs/28` G-20/21 少
   1 列，是真实缺陷而非风格问题）；`hsf-ias/logs/arg_probe.py` → `hsf-ias/scripts/arg_probe.py`。
   两者按 ADR-HSF-042 同形补齐 `USAGE_MODES`/`ARG_HINTS`/`arity_error` + 守卫前置于分派 + 空面必红 +
   in-process 实跑 `main()` 断言。`arg_probe.py` 另加两道守卫：**不扫自身**（`SELF_NAMES`）；子进程环境带
   `HSF_ARG_PROBE_DEPTH`，见到 `>=1` 直接 exit=3 拒绝再开一代。自指的核对只能由 in-process 断言完成——
   `selftest` 里用改写 `os.environ` 后调 `main()` 来锁住这条（夹具断言 exit=3）。
7. **升格即要求文档同步**：`doc_surface.py` 自动发现 `scripts/*.py`，新工具落进 `scripts/` 就要求每个已广告
   模式在文档或 CI 里有可抄调用式（ADR-HSF-040 决策 3）。本轮据此在 `docs/06` §12.3 与 `README.md` 写出
   `ci_env.py check` / `table_audit.py check` / `arg_probe.py check` 三行调用式，并把 `ci.sh` 的
   「Runner precondition」注释从「请先装依赖」改成「解释器由本脚本选定并按锁核对」。
8. **不放宽任何既有面**：本轮不动 k6 阈值、不动 MQTT ACL、不把 `hsf/cmd` 转开放、不改契约常量
   （`conformance.py fingerprint` 仍为 `df647b45…`）、不新增对外端点或主题
   （REST `doc_hits`/`routes`、MQTT `namespaces`/`topics` 结构未变）。新增的只有工具与文档。

## 验证

| 项 | 命令 | 期望 | 现场 |
|---|---|---|---|
| 红灯原件（修复前） | `bash hsf-ias/scripts/ci.sh all`（无 `PYTHON=`） | exit≠0，collection 报错 | `hsf-ias/logs/ci_r16_all.txt`（`1 error during collection`、`strawberry ... MissingArgumentsAnnotationsError`） |
| 绿灯原件（同树换解释器） | `PYTHON=<hsf/.venv-hsf>/...python.exe bash hsf-ias/scripts/ci.sh all` | exit=0 | `hsf-ias/logs/ci_r16_final.txt`（`violations=0 files=228`、858 passed） |
| 逐条核版抓得到 | `python hsf-ias/scripts/ci_env.py check .`（系统解释器） | exit=1 且全为 PIN_MISMATCH/SHADOWED、**0 条 MISSING** | `hsf-ias/logs/cienv_r16_red.txt` |
| 按锁核对通过 | `../.venv-hsf/... python hsf-ias/scripts/ci_env.py check .` | `CI-ENV OK lock_files=5 specs=60 unique=16 violations=0` | `hsf-ias/logs/cienv_r16_green.txt` |
| 门禁自证 | `python hsf-ias/scripts/ci_env.py selftest` | `CI-ENV PASS cases=19 violations=0` | `hsf-ias/logs/cienv_r16_selftest.txt` |
| 表结构与参数纪律 | `python hsf-ias/scripts/table_audit.py check .` / `arg_probe.py check .` | `TABLE-AUDIT OK files=57 tables=338 violations=0`、`ARG-DISCIPLINE OK scripts=11 cases=9 silent_ignore=0 violations=0` | `hsf-ias/logs/ci_r16_final_all.txt`（回写后复跑；首轮真红见 `docs/25` §17.19.4：本轮自己的 docs/28 回写被它拦下） |
| 裸命令现在可复现（修复后） | `bash hsf-ias/scripts/ci.sh all`（无 `PYTHON=`） | exit=0 且 `== env ==` 段只出现一次并声明 `chosen_by=project-venv`、`files=231`、858 passed | `hsf-ias/logs/ci_r16_final_all.txt` 与首次转绿的 `hsf-ias/logs/ci_r16_bare3.txt`（修复前的裸命令原件 `hsf-ias/logs/ci_r16_bare.txt` 为 exit=1） |
| 反证：把守卫改永假 | `python hsf-ias/logs/vac_r16.py all`（单锚点替换，命中数≠1 即拒绝构造） | 三份副本的 selftest 各自变红 | `hsf-ias/logs/vac2/ci_env_vac.out`（exit=1 `violations=5`）、`hsf-ias/logs/vac2/table_audit_vac.out`（exit=1 `violations=4`）、`hsf-ias/logs/vac2/arg_probe_vac.out`（红为 `RecursionError`，只证明守卫承重）与 `hsf-ias/logs/vac2/arg_probe_selfskip_vac.out`（断言级：`violations=2`）；第十五轮末次 `sed` 造出的 TypeError 原件保留在 `hsf-ias/logs/vac/ci_env_vac.out` 作对照 |

## 未覆盖

- **锁文件本身是否可复现，不在本门禁射程内**：`ci_env.py` 核对「解释器 vs 锁」，不核对「锁 vs 制品」。
  `requirements-base.txt` 没有哈希/无依赖解析快照（SBOM 侧 `supply_chain.py sbom` 已列 unpinned 判定，
  镜像侧 scan/sign 仍缺内网工具与发布窗口，R-34）。
- **runner 侧仍是外部输入**：本仓库没有 provider-neutral 之外的 CI wiring，runner/provider 未指派（R-35）。
  「谁在什么机器上跑 `ci.sh`」由平台 owner 决定，G-22 记此限。
- **shell 侧参数纪律仍未纳入**：`arg_probe.py` 只跑 Python 工具的无外部输入模式；
  `ci.sh`/`deploy.sh`/`build.sh` 的位置参数（例如 `ci.sh all typo` 现在仍走 usage 分支但 `deploy.sh` 段未必）
  仍是 **G-21** 的开放半边。
- **版本比较语义是前缀/字面，不是 PEP 440**：将来若锁文件引入 `!=`、区间或环境标记，本门禁会先变红
  （`E_ENV_SPEC_UNSUPPORTED`）而不是猜——需要一次显式的规则扩展。
- **Python 版本本身未核对**：本轮只核依赖。venv 是 3.13.12、系统解释器是 3.14.7，land 服务的报错
  表面看是 strawberry 行为差异，无法排除还与 3.14 的 `functools`/annotations 变化有关；仓库里没有
  `python_requires`/`.python-version` 声明，故本轮不凭猜测加判定（G-22 记此限）。
- **本轮未提交、未部署、未联真机**：全部改动留在工作树；`hsf/cmd` 下行 ACL 恒关（ADR-HSF-030 仍 Proposed），
  气象增量为 `WEATHER_MODE=off`，k6 阈值与压测窗口未触碰。
