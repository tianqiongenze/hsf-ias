# ADR-HSF-033：依赖锁定单一来源（修订 ADR-HSF-015 的落地口径）

| 项 | 内容 |
|---|---|
| 编号 | ADR-HSF-033 |
| 状态 | Proposed（待平台 owner 复核后转 Accepted） |
| 决策日 | 2026-11-30 |
| 关联 | `CONVENTIONS.md` §2.1；ADR-HSF-015；`docs/06` §12.3；`docs/27` §3 CTR-04 |

## 背景

`services/land/requirements.txt` 与 `services/project/requirements.txt` 曾把根 `requirements-base.txt`
的 11 项依赖**重抄一遍且不带版本**（各 8 项裸名）。本地新建供应链门禁脚本 `scripts/supply_chain.py` 首次
生成 SBOM 时即报 `unpinned=16`。风险不是当下装不到包（基础镜像 `szxc/base:1.2` 已内置），而是：
任何人按服务目录 `pip install -r` 时会解析出与 base 锁定**不同的版本**，形成"两份真相"。
这正是 ADR-HSF-015 立约要防的事故形态（strawberry/graphql-core 版本漂移曾导致联邦组合失败）。

## 决策

1. **根 `requirements-base.txt` 是依赖版本的唯一事实源**；服务级 `requirements.txt` 只允许两种内容：
   `-r ../../requirements-base.txt`（继承）或**该服务独有的增量锁定项**（如 `paho-mqtt==2.1.0`）。
2. `land`/`project` 两个文件已改为仅 `-r ../../requirements-base.txt`。
3. **裸名依赖视为门禁失败**：`supply_chain.py sbom|sca` 报 `unpinned>0` → **SBOM 与 SCA 均 FAIL**
   （2026-11-30 代码审查修正：原口径 SBOM 只记 WARN，会让裸名依赖合入后仍 exit=0，与本决策"即门禁失败"矛盾）。
4. Dockerfile 维持不执行 `pip install`（依赖由基础镜像提供），因此本决策不改变镜像内容，只约束本地开发环境复现性。

## 理由

- 单一来源消除"base 与 service 版本不一致"这一类不可复现故障；
- `-r` 继承是 pip 原生机制，无新增工具与认知负担；
- 门禁可自动判定（`unpinned` 计数），无需人工审清单。

## 备选与不选理由

- **每服务写全量精确版本**：与 base 重复，任何升级需改 10 处，漂移概率更高 → 不选。
- **引入 uv/poetry 统一 lock**：集群为内网离线环境，新增工具链需先解决 wheel 供给（R-34），
  当前收益不足以引入运维依赖 → 暂缓，作为演进触发器登记。

## 影响与限制

- 仅影响本地/CI 依赖解析；线上镜像与 DDL/SDL/端口/Secret 无变化。
- `pip install -r services/<svc>/requirements.txt` 必须在仓库内执行（相对路径 `-r` 才有效）。
- 镜像重建后仍须跑 `scripts/smoke-import.sh` 全 IMPORT-OK 才可部署（口径不变）。

## 演进触发器

- 出现"服务需要与 base 不同版本"的真实诉求 → 必须先立 ADR 说明隔离方案（独立 venv/独立基础镜像），
  不得直接裸名放宽。
- 内网 wheel 镜像可用（R-34 关闭）→ 评估 `pip-compile`/`uv lock` 生成整体 lockfile 并纳入 SBOM。

## 验证方式

- `python scripts/supply_chain.py sbom` → `unpinned=0`、`status=PASS`（2026-11-30 实测：
  components=24，sources=125）。
- `python scripts/supply_chain.py sca` → `unpinned=0`、`manifestDrift=[]`；advisories 因 `pip-audit`
  缺失记 **SKIP**（不得记为通过）。
