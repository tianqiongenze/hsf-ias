# ADR-HSF-040：门禁的扫描面与参数也是契约——扫不到东西不得报绿，被忽略的参数必须报错

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 第十三轮登记，待平台 owner 认可；未部署，未做真实客户端回归） |
| 日期 | 2026-11-30 |
| 关联 | `docs/28` 本轮新登记 **G-19**（门禁自证面残余）、**AB-27**（错根/空面假绿滥用场景）、G-17（仍未闭合的两半）；`docs/25` §17.16；`docs/06` §12.3 步骤 4；ADR-HSF-037（SDL 面）、ADR-HSF-038（self-proving gate 范式、"不接受自己例外"）、ADR-HSF-039（REST 面，本件把同一纪律推回给它自己）、ADR-HSF-029（伞形边界不因本件扩张） |

## 背景

第十二轮收尾时我复跑表格审计，命令是 `python hsf-ias/logs/table_audit.py docs`，但工作目录已经变成
`hsf-ias`——于是它扫了个不存在的目录，输出 **`TOTAL_BAD 0  files_checked=0` 且 exit=0**。
"0 个坏表格"听起来是好消息，实际是"一个表格都没看"。我在 `docs/25` §17.15.3 里刚刚写下
"改写后复跑 `TOTAL_BAD 0`"，而这句话的证据在这一刻是空的。

顺着这条线索，第十三轮把 CI 里全部八条门禁命令**逐条指向一个空仓库根**复跑
（现场 `hsf-ias/logs/gate_blind_matrix.txt`），结果分三类：

| 门禁 | 指向空仓库根时的行为 | 判定 |
|---|---|---|
| `static_gate.py --root` | `SUMMARY violations=20 files=0` → exit=1 | 本来就红，无需改 |
| `doc_surface.py check` | `DOC-SURFACE FAIL cases=0 violations=24` → exit=1 | 本来就红 |
| `rest_contract_check.py check` | 修前 `OK routes=0 doc_hits=0 files=0 violations=0` → **exit=0** | 假绿，本件闭合 |
| `sdl_contract_check.py <路径>` | 修前把参数当作 `sys.path` 条目**静默忽略**，照常打印 `OK subgraphs=4` → exit=0 | 假绿，本件闭合 |
| `conformance.py samples <空目录>` | 修前**无条件 `return 0`**——它无法变红 | 假绿，本件闭合 |
| `conformance.py verify <空目录>` | 修前发现缺 `expected.json` 就**现场重造语料**，再拿自己刚写的预期验自己 → `verify=PASS cases=56` | 自证闭环，本件闭合 |
| `conformance.py fingerprint <目录>` | 该模式根本没有目录参数，多余参数被忽略 → exit=0 | 假绿，本件闭合 |

最硬的一条证据是**本件自己撞出来的**：给 `conformance.py` 加"多余参数应当报错"的 clitest 断言时，
我用 `samples a b` 这种仓库相对路径去探边界，旧实现老老实实把 `a` 当成目标目录，
往被审计的工作树里写了 **56 个 JSON**，`static_gate` 的 `files` 当场从 226 涨到 282（现场
`hsf-ias/logs/ci_r13_b.txt` 与 `ci_r13_c.txt` 对照）。也就是说：**门禁把取证文件写进了自己扫描的面**，
取证动作改变了被取证对象——指标漂移只是看得见的部分，看不见的是它能在仓库里造出 56 个
看起来像交付物的文件。这批残骸已核对内容（`a/events/*.json` + `a/expected.json`，未被任何文档或代码引用）后删除。

## 决策

1. **空面即红，写进 `check` 层而不是只写进 `selftest` 层**：`rest_contract_check.py` 新增
   `E_REST_BLIND_ROUTES`（整棵服务树读到 0 条路由）与 `E_REST_BLIND_DOCS`（扫了文档却一条端点写法都没匹配到）。
   第十二轮已有"真实仓库读取面非空"的 selftest 断言，但它读的是脚本自己的位置，
   CI 传错根目录时 selftest 照样绿——**断言必须落在被传参的那次执行上**才拦得住错根。
2. **`sdl_contract_check.py` 明确自己不接受仓库根参数**：任何位置参数（除 `--quiet`）→ 打印用法并 exit=2；
   比较面 `fields=0` → exit=1。它此前把 `argv[1]` 当作 `sys.path` 条目塞进去，等于"你传哪个仓库我都审计我自己"，
   而输出里没有任何一行说明审计对象不是你说的那个。
3. **`samples` 从"打印"变成"核对"**：生成之后回读磁盘，`files` 与 `on_disk` 必须相等且集合相同，
   缺文件报 `MISSING`、多出文件报 `ORPHAN`，任一不符 exit=1。修前该模式**不存在变红的路径**——
   一个不可能红的命令不配当门禁，它只是日志。
4. **`verify` 不再自造语料**：缺 `expected.json` 直接 FAIL，并指路"先显式跑 `samples`"。
   重造再自验是一条闭环：它只能证明工具没崩，证明不了契约没漂。CI 里 `samples` 本来就排在 `verify` 前面
   （`ci.sh` 第 67/68 行），去掉隐式生成不改变正常路径，只堵掉错根路径。
5. **参数纪律统一**：`manifest`/`selftest`/`clitest` 不接受位置参数，`fingerprint` 只接受 `--update`，
   `samples`/`verify` 最多一个目录参数，多余一律 exit=2。**能被忽略的参数比没有参数更危险**，
   因为它让调用方以为自己在控制审计范围。
6. **证据只能落在证据目录里**：新增 `_corpus_target()`——目标目录若解析进仓库工作树且不在
   `logs/conformance/` 之下，直接 exit=2。理由见"背景"末段：门禁写进自己扫描面的文件，
   会让"覆盖面"这个指标随取证行为变化，从而失去可比性。
7. **把这些行为钉成永久断言**：`conformance.py clitest` 从 19 例增至 **26 例**，其中 5 例是本轮红→绿产物
   （语料缺失必红、孤儿文件必红、仓库内目录必红 ×2、多余参数必红）。红证明顺序为先加断言跑出
   `clitest=FAIL cases=24 violations=5`，再实现到 `PASS cases=26`。
8. **`rest_contract_check.py` 的 selftest 从 13 例增至 15 例**（两条空面断言），表格审计脚本空面 exit=1。
   门禁的门禁不另开工具——与本件要拦的那类问题一样，多开一个"检查检查器"的脚本只是把信任往后推一层。
9. **同一条纪律也管我手写的取证脚本**：`table_audit.py` 的文档清单原是 7 个写死的文件名 + `if exists` 过滤，`docs/26` 改名后静默出扫面却照常打印 `TOTAL_BAD 0 files_checked=42` 并 exit=0（`docs/*.md` 实有 18 篇，白名单只覆盖到 6 篇）。本轮把它改为**整目录 glob**（`docs/*.md` + `docs/adr/*.md`，扫面 42→54）并拒绝多余位置参数（exit=2）。扩面当场命中 2 处此前从未被扫到的真实表格断裂（未转义的字面 `|`），按「改文档不放宽规则」修掉。它仍是 `logs/` 下的手工取证脚本，**没有**提为 `ci.sh` 的一段——见「未覆盖」。

## 被否决的替代方案

| 方案 | 否决理由 |
|---|---|
| A. 只在 selftest 里断言"真实仓库非空"（第十二轮现状） | 拦不住 CI 传错根：selftest 读自己的位置，check 读参数，两者可以指向不同世界 |
| B. 空面时打印 WARN 但保持 exit=0 | 退出码不改，假绿照旧进入 `ci.sh` 的 `✅`；本轮的教训恰恰是"没人复核日志" |
| C. `verify` 保留自动生成但在输出里注明"语料已重建" | 自造证据的循环不因为说明而变有效；它验证的是自己刚刚写下的预期 |
| D. 允许相对路径，只要求目录存在 | 目录存在与否不改变"它会往工作树里写 56 个文件"这件事 |
| E. 把 `logs/` 计入静态扫描面，让污染可见 | `iter_files()` 第 104 行已排除 `logs`，且排除是对的：把运行期证据算进评审面会让 `files` 随每次取证跳动 |
| F. 为"参数被忽略"再写一个通用 wrapper | 参数校验属于每个命令自己的契约；包一层等于承认命令可以撒谎 |

## 后果

- 正向：`ci.sh` 的 `✅` 第一次有了"扫描面非空"的含义。错根、目录搬家、文档改格式、语料被删这四类
  运维事故从"静默通过"变成"退出码非 0"。
- 正向：`samples`/`verify` 的打印数字与磁盘一致，伙伴拿到 `samples=PASS files=55 on_disk=55` 时，
  这个数字是实测而不是常量。
- 代价：CI 更挑剔。任何新增模式若忘记给参数校验，会在 clitest 里以"参数被忽略"的形式暴露——这是刻意的。
- 代价：本件让第十二轮的 `cases=13` / `cases=19` 全部变成历史数字。文档里凡标注轮次的引用保持原样
  （那是那一轮的现测），只把"当前态"表述改到 15 / 26。
- 风险：`E_REST_BLIND_*` 只在"全空"时触发；读到 1 条路由、扫到 1 个文档但覆盖面残缺（例如新增服务目录名不对）
  仍然不会被发现。真正的全覆盖要靠 `docs/28` G-17 剩下的两半与运行时 OpenAPI 对账。

## 验证（第十三轮真实输出，均为工作区执行，未部署）

| 项 | 命令 | 现测 |
|---|---|---|
| 修前红（REST） | 先加两条空面断言，后加实现 | `REST-CONTRACT FAIL cases=15 violations=2`（现场 `hsf-ias/logs/rest_blind_red.txt`） |
| 修后绿 + 错根红 | `rest_contract_check.py selftest` / `check <空目录>` | `PASS cases=15` 与 `FAIL routes=0 ... violations=2` exit=1，两条分别是 `E_REST_BLIND_ROUTES`/`E_REST_BLIND_DOCS`（现场 `hsf-ias/logs/rest_blind_green.txt`） |
| SDL 参数与空面 | `sdl_contract_check.py <路径>` / `--quiet` | 前者 `SDL-CONTRACT USAGE ... exit=2`，后者仍 `exit=0`（现场 `hsf-ias/logs/sdl_blind_red.txt`） |
| verify 不自造语料 | `conformance.py verify <全新空目录>` | `CONFORMANCE verify=FAIL dir=... 缺 expected.json` exit=1（现场 `hsf-ias/logs/ci_r13_b.txt`） |
| clitest 红→绿 | `conformance.py clitest` 两轮 | `FAIL cases=24 violations=5` → `PASS cases=26 violations=0 modes=7/7`（现场 `hsf-ias/logs/conformance_clitest_red13.txt`、`logs/ci_r13_c.txt`） |
| 扫描面污染回归 | 删除误写的 56 个文件并加目录边界后复跑 | `static_gate` 的 `files` 由 282 回到 **226**，工作树内无 `a/`、无 `leak-probe/`（现场 `hsf-ias/logs/ci_r13_b.txt` vs `ci_r13_c.txt`） |
| 表格审计空面与白名单残面 | `table_audit.py <空目录>` / `docs` / `docs <多余参数>` | 前者 `TOTAL_BAD ? files_checked=0 ... 不得当成全绿` exit=1；后者白名单版曾 `files_checked=42` 却漏扫改名后的 `docs/26`（`if exists` 静默跳过），改整目录 glob 后现测 `TOTAL_BAD 0 files_checked=54`；扩面首跑报出 2 处真实 BAD（`docs/04` line 73、`docs/07` line 458，均为未转义字面 `\|`——本行自己也一度犯同一处错，被加宽后的审计面当场抓到），转义后归零；多余位置参数 `exit=2`（现场 `hsf-ias/logs/table_audit_argred.txt`）；不带目录参数时（cwd 在 `hsf-ias`）`TOTAL_BAD ? files_checked=0` exit=1（现场 `logs/table_audit_default.txt`）（现场 `hsf-ias/logs/static_blind.txt`、`table_audit_r12d.txt`） |
| 全量门禁 | `bash scripts/ci.sh all` | exit=0；`SUMMARY violations=0 files=226`、`REST-CONTRACT PASS cases=15`、`CONFORMANCE clitest=PASS cases=26`、`samples=PASS ... files=55 on_disk=55`、`verify=PASS cases=56`、`selftest=PASS cases=66`、858 passed / 0 skipped、基线指纹仍 `df647b45944e845a…`（现场 `hsf-ias/logs/ci_r13_f.txt`，回写完成后复跑；`ci_r13_c.txt`/`ci_r13_d.txt` 是同轮回写前的两次跑） |

## 未覆盖

- **只判"空面"，不判"残面"**：读到 1 条 / 漏读 30 条不会触发 BLIND；服务目录改名、新增服务未进
  `DOC_GLOBS`、`rglob` 因权限跳过子树，都仍是静默漏检面（G-19）。
- **`samples` 的 `accepted/duplicates/rejected` 仍来自契约常量**，本轮只把"文件是否真的落地"变成实测；
  逐文件重算判定构成需要把 `check` 的计数接进 `samples`，登记为 G-19 的一条。
- **`supply_chain.py` 未纳入本轮空面矩阵**：它没有 `check` 模式，`selftest`/`all` 读的是仓库固定路径，
  "错根"这一类对它不适用，但"清单为空仍算绿"的可能没有排除。
- MQTT 主题面与网关 supergraph 组合仍是 **G-17** 未闭合的两半；伙伴真实样本仍需 pilot（**G-18**）。
- `table_audit.py` 住在被 `.gitignore` 排除的 `hsf-ias/logs/`：本轮扩了它的面、修了它自己的白名单残面，但它**不在 `ci.sh` 里**，因此「谁核对表格」这件事仍靠人复跑。提为门禁需按本件同一纪律补齐（selftest、空面判定、`clitest` 式命令面自证、文档抄件），登记为第十四轮候选。
- 本件不新增任何运行时能力：`hsf/cmd` 仍关闭、`ACTUATION_ACCEPTED=False`、`WEATHER_MODE=off` 未变，
  伞形边界（ADR-HSF-029）不因本件扩张；未部署、未联调、**未提交**。
