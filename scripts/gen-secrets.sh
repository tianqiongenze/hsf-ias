#!/usr/bin/env bash
# gh-secrets 生成（fail-closed：值仅写 k8s/gen/gh-secrets.env，gitignored——CONVENTIONS §2）
# 口令生成于运行时（openssl rand），无任何 argv 传口令（AB-42 口径）。
set -euo pipefail
if [ "$#" -gt 0 ]; then
  echo "用法: $0（不接受参数——输出固定为 k8s/gen/gh-secrets.env）" >&2
  exit 2
fi
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/k8s/gen/gh-secrets.env"
mkdir -p "$ROOT/k8s/gen"
umask 077
{
  echo "# 由 gen-secrets.sh 于 $(date -u +%Y-%m-%dT%H:%M:%SZ) 生成；gitignored（.gitignore 已含 gen/）"
  echo "GH_JWT_SECRET=$(openssl rand -hex 32)"
  echo "GH_FIELD_KEY=$(openssl rand -hex 32)"
  echo "GH_TIDB_HOST=gh-tidb"
  echo "GH_TIDB_PORT=4000"
  echo "GH_TIDB_USER=gh"
  echo "GH_TIDB_PASS=$(openssl rand -hex 16)"
  echo "GH_REDIS_URL=redis://:$(openssl rand -hex 16)@gh-redis:6379/0"
  echo "GH_TIMESCALE_DSN=postgresql://gh:$(openssl rand -hex 16)@gh-timescale:5432/gh_ts"
} > "$OUT"
echo "✅ 已生成 $OUT（勿提交；.gitignore 已含 gen/）"
