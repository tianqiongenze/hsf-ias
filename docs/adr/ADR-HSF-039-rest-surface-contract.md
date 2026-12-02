# ADR-HSF-039：REST 发布面与文档口径双向门禁——"文档写过的端点"必须存在，存在的端点必须被写过

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 登记，待平台 owner / 集成 owner 认可；未部署，未做真实客户端回归） |
| 日期 | 2026-11-30 |
| 关联 | `docs/28` **G-17**（第七轮登记的覆盖面缺口，本件闭合其 REST 半边）、**AB-26**（本轮新增滥用场景）、**R-37**（本轮新登记的待裁定端点阶段矛盾）；`docs/05` §7.1（冻结端点表）、卷首 A-05-2/A-05-3；`docs/06` §12.3 步骤 4/5；`docs/25` §17.15（第十二轮）；`docs/27` CTR-10、RFCI-11、§6 第七件；ADR-HSF-037（GraphQL 侧同族门禁）、ADR-HSF-038（self-proving gate 范式与"不接受自己例外"）、ADR-HSF-029（受控增量边界）；**ADR-HSF-040**（第十三轮把判定由六条补成八条：新增两条空扫描面判定，并把「参数不得被静默忽略」钉进同一条 `check`） |

## 背景

第七轮的 `sdl_contract_check.py` 只覆盖 GraphQL 类型形状，当时就在 `docs/28` **G-17** 写下界限：
"不含网关 supergraph 组合、已发布客户端回归与 `rs`/`uplink` 的 REST/MQTT 面"。也就是说，
HSF 对外其实有**两套**契约面，第七轮只钉住了一套。REST 侧此前的状态是：

- 6 个服务用 FastAPI 装饰器注册了 **33 条路由**（`iot`/`rs`/`sim`/`uplink`/`ratelimit` + `common` 的
  `healthz|readyz|metrics`），文档散在 `docs/03`、`docs/05` §7.1、`docs/07`、`docs/08`、`docs/21`、`docs/23`
  与 `hsf-ias/services/*/README.md` 里，**没有任何机器核对**。
- 端点的"交付阶段"靠人记：`POST /sim/alerts/{id}/transition` 在 `docs/03` 写"冻结为二期 P2"、
  在 `docs/05` §7.1 端点 6 写"二期实现"、在 `docs/07` 写"二期**不实现**（iot 无该端点，避免双入口）"。
  三处口径互相矛盾，而代码里**从未注册过这条路由**——接入方按 `docs/05` 的表开发会直接 404。
- 反向也有洞：`sim` 为"任务文本对齐"加了兼容别名 `GET /alerts`、`GET /alerts/statistics`、
  `GET /sensor/latest`，其中 `GET /alerts/statistics` 在 `docs/**` 里一次都没出现过。

这三件事的共同点是：**"文档写了"与"代码发布了"是两套独立演进的清单，没人对账**。

## 决策

1. **新增 `hsf-ias/scripts/rest_contract_check.py`（纯离线只读，不 import 服务、不发请求、不写仓库内文件）**，
   把 REST 面纳入与 GraphQL 面同一条纪律：文档 ↔ 发布面必须双向对账。命令面为
   `check [仓库根] | selftest | --help`，用法串由 `USAGE_MODES` 现拼（与 `conformance.py`、`doc_surface.py` 同源口径）。
2. **路由一律从源码 AST 实读**：`@app.<method>("/path")` / `@router.<method>(...)` 装饰器的第一个字符串常量。
   不 import 服务模块——真实 `main.py` 会连 DB、读环境变量、要求 JWT 密钥，把门禁变成"只有在有环境时才跑得起来"
   就等于没有门禁（`docs/06` §12.3 步骤 4 的离线可复现要求）。代价是读不到运行时动态注册的路由，登记在"未覆盖"。
3. **路径按 FastAPI 语义逐段通配匹配**，不是字符串相等：`{xxx}` 段匹配任意字面量段。因此文档写
   `/tasks/{batch}/payload`、`/tasks/{batch_code}/payload` 或 `docs/08` 里的真实样例
   `/tasks/P3-ACC-20261114-V1/payload` 都命中同一条路由；参数名不参与比较（否则文档改个占位符名就报红，
   门禁会因为噪声被人关掉）。
4. **六种判定**（第十三轮由 ADR-HSF-040 补两条，现为**八种**）：`E_REST_DOC_ONLY`（文档写了、代码没有、台账也没登记）、`E_REST_METHOD_MISMATCH`
   （路径存在但方法不同——文档教人用错动词，405 由客户端承担）、`E_REST_CODE_ONLY`（注册了路由、全部文档
   没写过——上线了没人知道的接口）、`E_REST_LEDGER_STALE`（台账称未发布但路由已存在）、`E_REST_LEDGER_REF`
   （台账缺 `reason` 或 `ref` 在文档里查不到）、`E_REST_LEDGER_UNMENTIONED`（台账条目在文档里没有对应写法，死条目）、`E_REST_BLIND_ROUTES`（AST 在 `services/**` 下一条路由都没读到）、`E_REST_BLIND_DOCS`（扫了 N 份文档却一个端点写法都没匹配到）——后两条是对**门禁自己**的判定，放在 `check()` 层而非只放 selftest：selftest 读脚本自身位置而 CI 传仓库根，只在 selftest 断言等于没断言。
5. **例外只走台账 `hsf-ias/contracts/rest_doc_only.json`，且台账本身被门禁审**：每条必须写 `reason`，
   `ref` 必须能在被扫描的文档里找到（防止有人用一个不存在的编号"造"一条豁免），且条目一旦长出路由或文档不再提及
   就报红。这与第十一轮"能判别人却豁免自己的规则等于留了个不受规则的例外"同一立场——**豁免不是不可用的出口，
   而是需要证据的登记**。
6. **文档扫描面包含服务级 README**（`hsf-ias/services/*/README.md`）。首轮命中 `GET /alerts/statistics`
   时，它其实写在 `services/sim/README.md:63`——真正缺的是扫描面而不是规则。处置是**扩大文档集**而不是放宽判定，
   与第九/十/十一轮"漏一面等于没有那面"的教训一致。
7. **接入 `ci.sh contract` 段并写进 `ci/pipeline.yaml` 的 `contract` gate**：先 `selftest`（13 例）再 `check`，
   任一红则该段 exit≠0。默认 `all` 组合随之覆盖。
8. **同轮闭合第十一轮自己记下的限制**：`doc_surface.py` 的被核对工具名单原为手工白名单，改为
   **`scripts/*.py` 自动发现**（`py_tools()` → `TOOL_RE` 与 `surfaces()` 都由它生成），新工具落进 `scripts/`
   当天就要求文档给出可复制调用。命令面来源仍按工具各自的约定读取：`USAGE_MODES` 常量优先，退到 argparse
   `choices`，选项读源码字符串字面量。`scripts/*.sh`（除 `ci.sh`）仍在名单外，理由与缺口见"未覆盖"。
9. **`POST /sim/alerts/{id}/transition` 的三处阶段矛盾不由本件裁定**：台账登记为 `deferred` 并把矛盾原文写进
   `reason`，同时新开 `docs/28` **R-37** 请产品/集成 owner 裁定（实现、废止还是继续冻结）。门禁只回答
   "它现在存不存在"，不替产品回答"它将来要不要存在"。

## 被否决的替代方案

| 方案 | 否决理由 |
|---|---|
| A. 运行时拉取各服务的 OpenAPI JSON 对账 | 最准，但要求服务能起、有 DB 与密钥——门禁退化为"有环境时才存在"。留作 G-17 剩余的联调窗口项 |
| B. 只核对文档 → 代码方向 | 漏掉"已注册但没写过文档"的接口，正是 `GET /alerts/statistics` 这一类；单向门禁会给人"契约已对齐"的错觉 |
| C. 把台账做成自由文本"已知差异"清单 | 无结构则无法核对 `ref` 是否真的存在，豁免会在半年内变成垃圾场 |
| D. 字符串相等比较路径 | 文档里的真实样例 URL（含具体批次号）与占位符写法会全量报红，噪声会让人直接忽略门禁退出码 |
| E. 为 `sim` 兼容别名再写一份"别名不算契约"的例外名单 | 别名是**已发布**的 HTTP 面，就该被文档覆盖；`services/sim/README.md` 已写过，扩扫描面即可，不需要例外 |
| F. 顺手把 `docs/05`/`docs/07` 的矛盾改成一致 | 那是产品交付范围决策，不是文档格式问题；agent 侧只能登记 R-37 提请裁定（既有纪律：缺证据就保留 FAIL 并上报） |

## 后果

- 正向：接入方按文档调用 REST 端点时，"这条端点存不存在""动词对不对"第一次有了机器答案；HSF 侧新增路由若不同步
  文档会立刻报红，文档漂移不再靠评审肉眼。
- 正向：台账成为**唯一的延迟端点登记处**，`docs/05` §7.1 那句"接口冻结于本期契约"第一次有可核对的落点。
- 代价：`doc_surface.py` 改为自动发现后，任何新工具进 `scripts/` 都必须同时补文档命令，否则 `static` 段红
  （第十二轮首次命中就是 `rest_contract_check.py` 自己的两条 `E_MODE_UNDOCUMENTED`）。这是刻意的摩擦。
- 现测副产品：本 ADR 初稿把注入夹具的两条假端点按"`METHOD` `路径`"原样写进验证表，门禁随即报
  `E_REST_DOC_ONLY` + `E_REST_METHOD_MISMATCH`——它不区分"这是在描述夹具"与"这是在承诺接口"。
  文中改成不带相邻方法词的描述式写法后复绿。**门禁对写它的人一视同仁**，与第十一轮"不接受自己例外"同理。
- 风险：AST 读装饰器会漏掉运行时动态注册（`add_api_route`）与网关聚合出的路径；台账条目可能长期"合法但过期"，
  靠 `E_REST_LEDGER_STALE`/`UNMENTIONED` 两条兜住一半，另一半是"该端点最终是否实现"仍属人工决策（R-37）。

## 验证（第十二轮真实输出，均为工作区执行，未部署）

| 项 | 命令 | 现测 |
|---|---|---|
| 判定面自证 | `python scripts/rest_contract_check.py selftest` | 第十二轮 `REST-CONTRACT PASS cases=13 violations=0`（5 条绿 + 7 条红 + 1 条真实仓库读取面非空）；**第十三轮补记**：新增两条空面用例后现测 `cases=15 violations=0`（红证明 `logs/rest_blind_red.txt`） |
| 全量核对 | `python scripts/rest_contract_check.py check <仓库根>` | 文档回写完成后现测 `REST-CONTRACT OK routes=33 doc_hits=128 doc_pairs=30 ledger=1 files=59 violations=0`（**第十三轮补记**：`files=60`、`cases=15`，且两条 BLIND 判定使这条 `check` 同时证明扫描面非空）（`hsf-ias/logs/ci_r12b_all.txt`；回写前 `doc_hits=107 ... files=58`，现场 `hsf-ias/logs/rest_check_r12.txt`）。`doc_pairs` 不变而 `doc_hits` 增长＝新增的都是既有端点的额外引用，没有长出新契约；`files` +1 是本 ADR 进入扫描面 |
| 首轮漂移 | 同上，台账为空时 | `REST-CONTRACT FAIL ... violations=6`：5 条 `E_REST_DOC_ONLY`（同一冻结端点被 5 处文档写过）+ 1 条 `E_REST_CODE_ONLY`（`GET /alerts/statistics`）——现场 `hsf-ias/logs/rest_check_first.txt` |
| 管线级红证明 | 注入 `docs/zz-rest-redproof.md`（一条不存在的路径配 `GET`、一条真实路径配 `DELETE`）→ 改台账 `ref` 为不存在的编号 → 复原 | `violations=2` → `violations=3`（新增 `E_REST_LEDGER_REF`）→ 删除注入后 `violations=0`；台账 sha256 前后 `ef5ec780ce6cdf02` 一致，`INJECTION_ABSENT=True`（现场 `hsf-ias/logs/rest_redproof_r12.txt`） |
| 命令面门禁同步收紧 | `python scripts/doc_surface.py selftest` / `check <仓库根>` | `DOC-SURFACE PASS cases=22 violations=0`、`cases=24 violations=0 files=56`（自动发现后新增 4 例，含"新工具落进 scripts/ 即被核对"的红证明；第十一轮为 `cases=18`/`cases=22 files=55`，文件数 +1 是本 ADR；**第十三轮** `check files=57`，多出的 1 个文件是 ADR-HSF-040） |
| 全量门禁 | `bash scripts/ci.sh all` | exit=0；`SUMMARY violations=0 files=226`、`REST-CONTRACT PASS cases=13` + `REST-CONTRACT OK violations=0`（第十三轮同段复跑现测 `cases=15`、`files=60`、`files=226` 不变，见 `logs/ci_r13_d.txt`）、SDL 契约与伙伴 conformance 数字未变（基线指纹仍 `df647b45944e845a…`）（现场 `hsf-ias/logs/ci_r12_all.txt` 回写前、`logs/ci_r12b_all.txt` 回写后，两段除文档面/REST 面引用计数外逐行一致） |

## 未覆盖

- **只判存在性与动词，不判语义**：请求参数、响应形状、鉴权要求、错误码是否如文档所述，本件一概不管
  （GraphQL 侧的形状由 ADR-HSF-037 管，REST 侧形状仍无人管）。
- **不覆盖运行时动态注册的路由**、不覆盖网关聚合后可见的路径前缀、不覆盖 FastAPI `response_model`；
  `add_api_route` 一类写法当前没有命中，但门禁看不见它。
- **MQTT 主题面**（`hsf/cmd`、遥测上行主题）与 **网关 supergraph 组合**仍是 G-17 的另外两半，未由本件闭合。
- **台账不能替产品决定交付阶段**：`POST /sim/alerts/{id}/transition` 的矛盾只被登记（R-37），未被关闭。
- **`scripts/*.sh` 不在 `doc_surface.py` 自动发现范围内**（除 `ci.sh`）：shell 脚本位置参数与主机名/路径混写，
  误报率高于收益。
- 未部署、未联调、**未提交**；`hsf/cmd` 仍关闭、`ACTUATION_ACCEPTED=False`、`WEATHER_MODE=off` 均未变，
  伞形边界（ADR-HSF-029）不因本件扩张。
