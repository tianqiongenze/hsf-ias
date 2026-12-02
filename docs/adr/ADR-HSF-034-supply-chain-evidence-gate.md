# ADR-HSF-034：供应链出证门禁与分诊台账（self-proving gate）

| 项 | 内容 |
|---|---|
| 编号 | ADR-HSF-034 |
| 状态 | Proposed（本地工具链已实现并有证据；转 Accepted 需平台 owner 认领发布机与签名密钥） |
| 决策日 | 2026-11-30 |
| 关联 | `docs/06` §12.3 步骤 5/6 与"当前工具链差距"；`CONVENTIONS.md` §2.18/§2.20；`docs/27` §1/§6/§7；ADR-HSF-015/023/033 |

## 背景

`docs/06` §12.3 记录了两个未关闭差距：① 未发现 CI workflow/runner 配置；② 未建立镜像 SBOM/签名与
SAST/SCA 自动门禁，因此 WP-1/WP-7 的"发布证明"无法关闭。项目位于内网离线集群环境，
**不能假定存在外部托管 CI、漏洞库或签名服务**。在这种前提下最危险的不是"缺工具"，
而是"扫描器坏了却报 0 违规"被当成通过（DV-IAS 期间已吃过静默失效的亏）。

## 决策

1. **新增 `scripts/supply_chain.py`**，仅用标准库实现五个出证模式：
   `sbom`（CycloneDX 1.5 + 全量源码 sha256 摘要）、`sast`（凭据/禁用依赖/CDN/`hsf/cmd` 下行/绝对路径 +
   AST 级 `eval/exec/pickle.loads/yaml.unsafe_load/marshal.load` 与 `shell=True`）、`sca`（pin 完整性 +
   manifest 漂移 + 可选 `pip-audit`）、`image`（trivy/grype）、`sign`（cosign/gpg）。
2. **诚实状态集**：`PASS / WARN / SKIP / FAIL`。工具缺失或动作属发布窗口时输出 **SKIP 而非 PASS**，
   并把原因写入 JSON 证据（`logs/supply-chain/<UTC>-<mode>.json`）。`STRICT=1` 时 SKIP 升级为阻塞，
   用于发布窗口（实测 `exit=1`，阻塞项 `sca,image,sign`）。
3. **自检优先**（self-proving）：`selftest` 模式从 `scripts/supply_chain_fixtures.json` 读取
   20 条夹具（5 条行级规则 + 4 条 AST 规则，含"env 变量名不算凭据"的假阳性守卫），
   逐条断言规则**应当**命中/不命中，并断言下行白名单与分诊台账形状合法；合计 `cases=24`。
   自检未 PASS 即视为门禁本身失效。
4. **人工分诊台账代替静默豁免**：`TRIAGE` 中每条必须写明 `decision/reason/ownerReview`。
   未分诊的 high 一律 FAIL；`accepted-risk` 且 `ownerReview=true` 的项让整体停在 **WARN**（不是 PASS），
   并派生新门禁项 **R-33**。当前两条：`ORG_TREE_KEY`（假阳性，Redis 缓存键）与
   `DEFAULT_PASSWORD="hsf@2026"`（docs/04 §9.1 演示种子口令，接受风险但放行前必须轮换）。
5. **接线 CI**：`scripts/ci.sh` 新增 `supply` 模式并纳入 `all`（顺序 static → unit → supply）；
   同时提供 provider-neutral 的 `ci/pipeline.yaml`（stage/command/artifact/gate 四要素 +
   releaseProfile + `notCoveredByThisPipeline`），**runner/provider 由 owner 指派**，不绑定任何托管平台。
6. **规则定义文件的最小豁免**：`static_gate.py` 新增 `DETECTOR_SOURCES`，仅对"引用型"规则
   （CDN、ioredis）豁免规则表自身，其余检查照常；出证目录 `logs/` 从扫描面剔除。
   文件数由 238 回到 208，`violations=0`。
7. **同日晚间代码审查补强（针对"豁免与自检本身会静默失效"）**：
   - **删除 `ALLOWED_SECRET_FILES` 整文件豁免**：实测 `gen-secrets.sh`、`test_jwt_r31.py`、
     `test_crypto_r06.py` 本就不产生命中，豁免是纯风险面——一旦保留，同文件后续混入的真凭据会被静默放过。
   - **分诊必须精确到字面量**：`_triage_entry()` 要求 `contains` 非空且命中行文本，不接受文件级/规则级
     通配；新增的台账形状自检（`rule/path/contains/reason/decision/ownerReview` 齐全、判定合法）
     在首轮即抓出两处真实缺陷：`ownerReview: False` 被真值判断误判为字段缺失、夹具文件的 `_note`
     元数据被当成规则分组。
   - **自检覆盖度强制**：`selftest` 按 `GREP_RULES` 逐项要求夹具，某规则 0 夹具即 FAIL
     （原实现只遍历固定元组，规则加了却没夹具会静默通过）；夹具分组名未注册同样 FAIL。
   - **发布档位收紧**：`STRICT=1` 除 SKIP 外，还把含 `ownerReviewRequired` 的 WARN 升级为阻塞
     （R-33 未签字不得进发布窗口），实测 `exit=1 ❌ BLOCKED: sast(STRICT-OWNER-REVIEW),sca,image,sign`。
   - **与 ADR-HSF-033 对齐**：`sbom` 的 `unpinned>0` 由 WARN 升级为 **FAIL**（裸名依赖必须阻塞）。

## 理由

- 无外部依赖即可产出可复核证据，符合内网现实；
- SKIP/WARN 显式化 + 自检夹具，直接针对"0 违规 ≠ 安全"这类静默失效；
- 分诊台账把豁免从"改代码消音"变成"有理由、有 owner、有后续门禁项"的治理动作。

## 备选与不选理由

- **直接引入 Semgrep/TruffleHog/GitHub Advanced Security**：需外网与托管账号，且规则更新依赖外部源，
  离线环境不可用 → 不选（工具到位后可作为补充，见演进触发器）。
- **把 SBOM 交给 syft**：`syft` 未安装；本决策采用"requirements 锁定项 + 源码摘要"的 stdlib 补集，
  syft 可用时用于交叉核对而非唯一来源。
- **零容忍（任何命中即 FAIL）**：会把演示种子口令与假阳性一起阻塞，导致团队倾向删除规则或加静音豁免，
  净安全性更差 → 改为"未分诊 high 阻塞 + 已分诊停在 WARN 并派生 R-33"。

## 影响与限制

- 新增本地文件：`scripts/supply_chain.py`、`scripts/supply_chain_fixtures.json`、`ci/pipeline.yaml`；
  `scripts/ci.sh` 增加 stage。无运行时/接口/DDL/Secret 变更，无集群副作用（脚本只读仓库、只写 `logs/`）。
- **证据留存口径**：`hsf-ias/logs/` 已加入 `.gitignore`（时间戳产物、可重跑再生，避免把一次性快照
  当作长期真相）。放行时由发布 owner 把当次 JSON 附到发布记录；仓库内只保留可核对的汇总数字
  （`docs/27` §1、`docs/25` §17.2）。
- 本门禁**不宣称替代专业 SAST**：规则集是 grep/AST 级最小可用集，覆盖度以 `selftest` 夹具为准。
- 镜像层 SBOM 与签名仍属缺口（R-34）：本地无镜像、无密钥，禁止伪签名。

## 演进触发器

- 发布机具备 trivy/grype/cosign → `STRICT=1` 纳入放行流水线；image/sign 由 SKIP 变真实结果才可发布。
- 内网 pip 镜像/漏洞库可用 → `pip-audit` 出 advisories，`sca` 才有 PASS 语义。
- 出现第二条需要分诊的真实风险 → 台账需增加复核人与到期时间字段（届时再议是否需要独立审批记录）。

## 验证方式

```
python scripts/supply_chain.py selftest      # status=PASS cases=24 violations=0
bash scripts/ci.sh supply                    # sbom PASS / sast WARN(2 triaged) / sca|image|sign SKIP → exit=0
STRICT=1 python scripts/supply_chain.py all  # exit=1 ❌ BLOCKED: sast(STRICT-OWNER-REVIEW),sca,image,sign
bash scripts/ci.sh all                       # exit=0（static violations=0 files=208；345 tests passed 0 skipped）
```
