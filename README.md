# gh-platform README

> 设施农业园区管控平台（共享 HSF 底座）——立项 `hsf/docs/29`（Active）、总体设计 `hsf/docs/30`、
> P1 实施包 `hsf/docs/31`。本仓库为**平台独立实现**；与 HSF 仅经版本化契约对接（三条通道）。

## 快速开始（开发机）

```bash
# 1) 凭据（fail-closed，不入库）
bash scripts/gen-secrets.sh          # 生成 k8s/gen/gh-secrets.env；export 或 --env-file 注入

# 2) 本地服务（无 K8s 时 docker-compose）
docker compose -f k8s/compose.yaml up -d gh-tidb gh-timescale gh-redis gh-mqtt

# 3) CI 五段（每轮必跑；空面必红断言在位）
bash scripts/ci.sh all
```

## 文档

| 号 | 内容 |
|---|---|
| 30 | 总体设计与 P1 详细设计（复制自 hsf/docs/30，剥离 HSF 实现细节） |
| 31 | 接口契约（SDL 冻结，"本文 SDL 即线上契约"） |
| 32 | 数据架构与缓存 |
| 33 | 实施与验收计划（P1 周计划 + DoD） |

## 服务与端口

| 服务 | 端口 | 职责 |
|---|---|---|
| gh-gw | 31090 | Apollo Gateway（组合/验签/深度护栏/限流） |
| gh-iam | 31091 | 五级棚体组织/账号/RBAC/审计/SSO exchange |
| gh-green | 31092 | 棚体/设备/感知/告警/工单 |
| gh-video | 31093 | 视频/三维（P3） |
| gh-report | 31094 | 经营统计（P2 后半） |
| gh-mqtt | 31883 | broker（前缀 gh/#，按设备 ACL） |

## 纪律（详见 CONVENTIONS.md）

- 鉴权口径机器对账（endpoint_auth_check）；`gh_common/scope.py` 单一来源；越权=空集+审计 DENIED。
- 五段 CI 全绿才可提交；空面必红；参数纪律；SKIP≠PASS；SAST 扫描面自证。
- 凭据 env 注入 fail-closed；口令不走 argv；代码零可用凭据字面量。
