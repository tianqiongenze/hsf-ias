#!/bin/bash
# HSF 部署（滚动更新；顺序对齐 CONVENTIONS §3 playbook 第 5/6 步）
# 前置：TiDB 三库双账号已初始化（04 号 §3.0）、镜像已 build+push、smoke-import 全绿
# 前置：infra/hsf-redis 3 pod Running 后需手动初始化集群（见 k8s/10-redis.yaml 头注释）
# 二期（docs/07 §7 冻结顺序）：25-timescale/30-mqtt 先于 20-services（iot 依赖两 StatefulSet 就绪）；
#   全部清单幂等可重复执行；镜像 tag 只改 manifest（T-3：禁止 kubectl set image 后再 apply 旧清单）
set -e
if [ "$#" -gt 0 ]; then
  echo "deploy: 不接受命令行参数——本脚本会真的 kubectl apply + 滚动更新，没有 --dry-run 这种模式。" >&2
  echo "deploy: 只想看清单是否被 apiserver 接受，请自己跑：kubectl -n hsf-prod apply --dry-run=client -f k8s/00-base.yaml" >&2
  exit 2
fi
cd "$(dirname "$0")/.."
kubectl apply -f k8s/00-base.yaml
kubectl apply -f k8s/10-redis.yaml
kubectl apply -f k8s/25-timescale.yaml
kubectl apply -f k8s/30-mqtt.yaml
# sim changed Deployment → StatefulSet for multi-replica clock leases. Remove the old
# controller before applying the new one; otherwise both selectors can serve traffic.
if kubectl -n hsf-prod get deployment sim-svc >/dev/null 2>&1; then
  kubectl -n hsf-prod scale deployment/sim-svc --replicas=0
  kubectl -n hsf-prod rollout status deployment/sim-svc --timeout=240s
  kubectl -n hsf-prod delete deployment sim-svc --wait=true
fi
kubectl apply -f k8s/20-services.yaml
kubectl apply -f k8s/45-pdb.yaml        # R-21：PDB（2 副本服务 minAvailable=1；dev 派生须先降 minAvailable）
if [ -f k8s/50-backup.yaml ]; then kubectl apply -f k8s/50-backup.yaml; fi   # R-22：备份 CronJob（依赖 25-timescale 就绪）
if [ -f k8s/60-monitors.yaml ]; then kubectl apply -f k8s/60-monitors.yaml; fi
for d in gw iam-svc land-svc project-svc facility-svc web ratelimit-svc iot-svc rs-svc uplink-svc; do
  kubectl -n hsf-prod rollout status deploy/$d --timeout=240s
done
kubectl -n hsf-prod rollout status statefulset/sim-svc --timeout=240s
echo "✅ 全部部署完成（三期 Y-1 验收：{__typename} 200 → 登录 → 影像登记→NDVI→长势查询→非农化预警 / 上报任务→回执闭环 / 设备注册→凭证下发 / 二期四链路回归：MQTT→时序、灌溉决策、通知、限流 429）"
