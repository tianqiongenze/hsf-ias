#!/usr/bin/env bash
# gh-platform CI gate（五段骨架；形态对齐 HSF scripts/ci.sh，ADR-043/044 口径继承）
set -euo pipefail

if [ "${HSF_PROBE:-0}" = "1" ]; then
  printf 'ci.sh: HSF_PROBE=1 —— 正在被 shell_surface 探测，不在沙箱里跑门禁\n' >&2
  exit 3
fi

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-all}"
if [ "$#" -gt 1 ]; then
  printf 'Usage: %s [all|static|unit|contract|partner|supply] —— 只接受一个段名，多给的参数一律拒绝而不是忽略\n' "$0" >&2
  exit 2
fi

# 解释器选择（ADR-043 形态）：PYTHON env → VIRTUAL_ENV → 仓库 venv → PATH
PYTHON_BIN=""
if [[ -n "${PYTHON:-}" ]]; then PYTHON_BIN="$PYTHON"
elif [[ -x "$ROOT/.venv/Scripts/python.exe" ]]; then PYTHON_BIN="$ROOT/.venv/Scripts/python.exe"
elif [[ -x "$ROOT/.venv/bin/python" ]]; then PYTHON_BIN="$ROOT/.venv/bin/python"
else PYTHON_BIN="python"; fi

run_static() {
  printf '\n== static ==\n'
  "$PYTHON_BIN" "$ROOT/scripts/static_gate.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/static_gate.py" check "$ROOT"
  "$PYTHON_BIN" "$ROOT/scripts/endpoint_auth_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/endpoint_auth_check.py" check "$ROOT"
}

run_unit() {
  printf '\n== unit ==\n'
  local service
  for service in common iam green gateway; do
    local service_root="$ROOT/services/$service"
    if [[ -d "$service_root/tests" ]]; then
      printf '\n== pytest: %s ==\n' "$service"
      PYTHONPATH="$service_root:$ROOT/services/common${PYTHONPATH:+:$PYTHONPATH}" \
        "$PYTHON_BIN" -m pytest "$service_root/tests" -q
    fi
  done
}

run_contract() {
  printf '\n== contract ==\n'
  "$PYTHON_BIN" "$ROOT/scripts/sdl_contract_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/sdl_contract_check.py" check "$ROOT" --quiet
  "$PYTHON_BIN" "$ROOT/scripts/supergraph_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/supergraph_check.py" check
}

run_partner() {
  printf '\n== partner ==\n'
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" verify "$ROOT/logs/partner/corpus"
}

run_supply() {
  printf '\n== supply ==\n'
  "$PYTHON_BIN" "$ROOT/scripts/supply_chain.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/supply_chain.py" all
}

case "$MODE" in
  all) run_static; run_unit; run_contract; run_partner; run_supply ;;
  static) run_static ;;
  unit) run_unit ;;
  contract) run_contract ;;
  partner) run_partner ;;
  supply) run_supply ;;
  *) printf 'Usage: %s [all|static|unit|contract|partner|supply]\n' "$0" >&2; exit 2 ;;
esac
