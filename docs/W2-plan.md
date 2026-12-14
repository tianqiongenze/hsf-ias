# gh-platform P1 第二周实施计划（W2-1~W2-6；依据 docs/33 选型裁定）

> 状态：Active（随 docs/29/33 批准）｜ 本文是 docs/31 §2 的续篇——P1 第二周工单已从"计划"升格为
> "本仓库待执行任务清单"，每项带判据。W2-3（EMQX）为可选触发项。

## W2-1 gh-gw 网关服务（依赖：W1-5 骨架）

- `services/gateway/gateway.js`：Apollo Gateway 同版（@apollo/composition），组合 iam+green
  两子图起步（video/report 后续加入）；
- JWT 验签中间件（HS256 冻结 / RS256 开关，同 gh_common.web.JWT_ALG）；
- 深度护栏（QUERY_DEPTH_MAX/QUERY_FIELD_COUNT_MAX/QUERY_TOO_DEEP，形态照 HSF gw）；
- 限流（RATE_MODE svc/local 回退）；
- 判据：supergraph_check 四子图组合 PASS（iam/green 起步）；深度护栏单测 ≥3 例；网关启动
  → 两个子图 introspection 正常。

## W2-2 SDL 全量冻结

- `docs/31-接口契约.md` 成文（docs/05 形态：围栏 SDL + 卷首"本文 SDL 即线上契约"）；
- `scripts/sdl_contract_check.py`：文档围栏 vs 各子图 schema.as_str() 逐字段比对（根字段双向
  穷尽/enum-input 穷尽/实体节选），形态照 HSF ADR-037；
- 判据：contract 段全绿；drift=0；新增枚举须同轮文档声明。

## W2-3 EMQX 引入（可选触发项——设备 >5000 或规则联动需求出现时执行）

- `k8s/` 增加 EMQX 开源版 manifest（替换 Mosquitto）；
- 规则引擎 SQL：`gh/telemetry/#` → gh_timescale 桥（数据集成 sink）；
- Mosquitto 保留为单园区 PoC 缺省（passwd/ACL 流程不变）；
- 判据：EMQX 集群单节点起 + 规则桥实测入 gh_reading + ACL 等价迁移。

## W2-4 gh-report 骨架

- `services/report/app/`：产量/能耗/设备三面板数据面 + 连续聚合消费 SQL；
- 判据：三面板 API 单测绿 + 消费 SQL 有单测（终结"聚合视图零消费"）。

## W2-5 E2E 骨架

- `test/e2e_gh.py`：≥10 条用例（登录→棚体→设备→遥测→告警→工单→SSO），Playwright 形态照
  HSF e2e_browser；
- 判据：E2E 绿（mock 设备）。

## W2-6 部署域 apply

- k8s/base.yaml 实际 apply 到园区侧单机 K3s（或 compose up）；
- 判据：readyz 全绿 + 设备连通。

## P1 退出判据复核（不变）

真实设备 ≥3 台端到端 + 契约双向对账 0 违规 + SSO 贯通 + 矩阵 ≥200 例 + endpoint_auth_check
全绿 + W2-1~W2-6 全绿 → P1 exit。
