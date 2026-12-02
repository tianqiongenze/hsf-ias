# ADR-HSF-032：sim 多副本扩展与吞吐测量正确性

| 项 | 内容 |
|---|---|
| 编号 | ADR-HSF-032 |
| 状态 | 已采纳（方向由 2026-11-29 用户要求；工作区实现未部署，验收 blocked） |
| 决策日 | 2026-11-29 |
| 关联 | ADR-HSF-028、docs/07 §2.5/§6.3、docs/25 §12~§15、hsf-ias/k8s/20-services.yaml、perf/stress.js |

## 背景

此前 iot-write 实测吞吐未达 ≥5,000 rows/s；部署面出现 2 sim pods 的工作区变化，但异步 Job 状态在进程内、时间戳单调计数器也仅在进程内。若多个 pod 复用相同 MQTT client IDs，会相互踢下线；若压力脚本经负载均衡查询 Job，可能落到非所有者 pod；若 teardown 在后台任务/DB drain 前计数，会低估或误计吞吐。旧 deploy script 还只等待 `deploy/sim-svc`，不能验证 StatefulSet rollout。

## 决策

1. sim 在可批准的集群配额内采用 StatefulSet 副本扩展（初始目标 2）；对现有 Deployment→StatefulSet 迁移必须由部署 playbook 显式 drain/scale-down/delete 旧 controller 后再 apply StatefulSet，接受维护窗口中的短暂 sim 中断。不得让旧/新 controller 同时以相同 selector 服务生产流量。
2. 新增 TiDB 持久时钟租约行作为跨副本统一时间分配器。async job、同步小批 tick 和 heartbeat 共享 lease，按毫秒非重叠槽位生成记录时间。TiDB `DATETIME` 读值按容器本地时区解释，写入 DB 时存 naive local value，事件输出保持有时区的 ISO8601。租约获取失败时 async job 失败、sync tick 返回服务不可用、heartbeat 跳过发布；多副本模式不得静默退回进程内 MONO。
3. MQTT client ID 必须在 pod 之间及每个 publisher pool 内唯一（包含 StatefulSet ordinal），避免 Broker 把其它 replica 的连接踢下线。
4. async Job 状态仍是 pod-local；`jobId` 必须包含 owner ordinal，压力验证通过只选中该 pod 的服务查询进度。若不能追到 owner/状态则测试失败，不能把 202 接受量视为完成量。
5. `iot-write` 吞吐报告必须等所有接受的 job 到 DONE/FAILED 并完成 iot/TimescaleDB drain；验收口径为 TimescaleDB 实际行增量/墙钟时长，需同时核对 sim publish、broker drop、iot received/written/onconflict/dropped/buffer 与 DB 行数，不以 k6 nominal `steps×48` 代替。
6. 两副本和改造代码必须先在工作区通过单测/static gate，再构建不可变新镜像、维护窗口部署、25/25 E2E 与故障/租约失败测试后才允许负载测试；≥5,000/s 使用获批的隔离/独占容量窗口，不允许继续挤占共享 quota 触发其它服务 HPA。

## 影响

- 部署清单新增 per-pod ClusterIP services 供测试 harness 查询 Job owner；这不是向公共客户端公开新的授权面。
- `sim_clock_state` 为新增业务表，需验证 least-privilege DB grants、备份/恢复、锁等待/故障告警和 schema migration；实测压测前须确认租约落库/monotonicity。
- job state remains volatile across pod restart：该设计仅适用于批量模拟负载/acceptance，不适用于需要持久任务 API 的用户业务。若异步 tick 成为生产用户功能，必须另做持久 Job 表/outbox 与重新投递语义 ADR。
- StatefulSet 转换有短暂停机风险；额外副本/CPU 限额须从现行 ResourceQuota 评估与审批获得。

## 验收与现状

本地工作区：sim 定向测试 39 passed/1 deselected（被排除用例仅因当前 Python 环境缺 PyJWT）、static gate 0 violations、Python/k6/bash 语法和 K8s client dry-run 通过。**当前代码尚未构建/部署；集群运行 3.0.11 两副本；没有新版 ≥5,000/s 性能证据**。部署后验收：

- 两 pod MQTT client IDs 不重复且连接数稳定；
- 并发取 lease 不重叠、时钟回拨/DB timeout/pool exhaustion 全 fail-closed；
- sync tick、heartbeat 与 async job 同一租约序列无 onconflict；
- StatefulSet rollout/回滚、Owner ordinal status、任务完成/DB drain/三方对账闭合；
- 获批专用窗口：真实 DB 行增量≥5,000/s、onconflict≈0、broker/iot drops=0、E2E 25/25、browse/report 与 R-23 单独验收通过。

## 回退

通过 manifest 回退到单副本、禁用 async (`SIM_ASYNC=off`) 的兼容形态；保留 `sim_clock_state` 表但停止写入，未经确认不 DROP 数据。所有镜像/manifest 变更走标准 rollback/ADR 流程。