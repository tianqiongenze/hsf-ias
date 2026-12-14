#!/usr/bin/env bash
# Provider-neutral HSF CI gate.
# Runner precondition: Node.js and Bash. The Python environment is NOT taken on trust —
# `run_env` below resolves the interpreter and `scripts/ci_env.py check` compares it, version by
# version, against the committed locks (requirements-base.txt + services/*/requirements.txt)
# before a single test runs. A runner that installs dependencies elsewhere still passes as long as
# the resolved interpreter satisfies the lock.
# This script performs no deployment, live-cluster calls, external API calls, or data writes.
set -euo pipefail

# Refuse to run while a sandbox probe (scripts/shell_surface.py) is walking this entry point: a gate
# scheduler must not launch a gate run just to prove it rejects an unknown flag.
if [ "${HSF_PROBE:-0}" = "1" ]; then
  printf 'ci.sh: HSF_PROBE=1 —— 正在被 shell_surface 探测，不在沙箱里跑门禁\n' >&2
  exit 3
fi

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
NODE_BIN="${NODE:-node}"
MODE="${1:-all}"
# Entry discipline (ADR-HSF-044, round 17): a mode argument is the whole interface. A second
# positional used to be absorbed in silence — `ci.sh static --only land` ran the full static gate and
# still reported the segment's verdict. Refuse it instead of ignoring it.
if [ "$#" -gt 1 ]; then
  printf 'Usage: %s [all|static|unit|contract|partner|supply] —— 只接受一个段名，多给的参数一律拒绝而不是忽略\n' "$0" >&2
  exit 2
fi

# Round 16 (docs/25 §17.19, ADR-HSF-043): `PYTHON_BIN="${PYTHON:-python}"` left the gate's verdict
# up to PATH. The same shape broke the suite three times (docs/25 §16 PyJWT, §17.2 invalidating it,
# and this round's land-service strawberry failure at hsf-ias/logs/ci_r16_all.txt). Resolution order
# is explicit and self-declared through CI_ENV_SOURCE so ci_env.py can tell "chosen by caller" from
# "whichever python PATH happened to have".
PYTHON_BIN=""
CI_ENV_SOURCE=""
choose_python() {
  local c cands=()
  if [[ -n "${PYTHON:-}" ]]; then
    PYTHON_BIN="$PYTHON"; CI_ENV_SOURCE="PYTHON-env"; return
  fi
  if [[ -n "${VIRTUAL_ENV:-}" ]]; then
    cands+=("$VIRTUAL_ENV/Scripts/python.exe" "$VIRTUAL_ENV/bin/python")
  fi
  cands+=("$ROOT/../.venv-hsf/Scripts/python.exe" "$ROOT/../.venv-hsf/bin/python")
  cands+=("$ROOT/.venv-hsf/Scripts/python.exe" "$ROOT/.venv-hsf/bin/python")
  for c in "${cands[@]}"; do
    if [[ -x "$c" ]]; then PYTHON_BIN="$c"; CI_ENV_SOURCE="project-venv"; return; fi
  done
  PYTHON_BIN="python"; CI_ENV_SOURCE="path-default"
}
choose_python
export CI_ENV_SOURCE

run_env() {
  printf '\n== env ==\n'
  "$PYTHON_BIN" "$ROOT/scripts/ci_env.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/ci_env.py" check "$ROOT/.."
}

run_static() {
  # Round 18 (ADR-HSF-045): the largest rule set in the pipeline now proves its own rules can fire.
  # Before this round `SUMMARY violations=0` only ever meant "nothing rang this time"; the 22 rule
  # names are read from static_gate.py's own findings.append() literals, and a deliberately damaged
  # fixture repository must make every one of them ring. A rule added without a red-proof fixture
  # turns the selftest red on the spot.
  "$PYTHON_BIN" "$ROOT/scripts/static_gate.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/static_gate.py" check
  # Round 11: docs are a published command surface. Every `scripts/<tool>.py <mode>` and
  # `bash scripts/ci.sh <seg>` written in docs/README must exist, and every published mode must have
  # at least one copy-pasteable invocation. Surfaces are read from the tools, never duplicated here.
  "$PYTHON_BIN" "$ROOT/scripts/doc_surface.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/doc_surface.py" check "$ROOT/.."
  # Round 16: the two round-15 forensic tools become standing gates. Table structure had already
  # caught real damage (docs/27 CTR-12/13 and docs/28 G-20/21 shipped with a whole column missing),
  # and argument discipline had already caught a false-green channel in three tools — both were
  # only proven once, by hand, in a gitignored logs/ scratch file.
  "$PYTHON_BIN" "$ROOT/scripts/table_audit.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/table_audit.py" check "$ROOT/.."
  "$PYTHON_BIN" "$ROOT/scripts/arg_probe.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/arg_probe.py" check "$ROOT/.."
  # Round 17 (ADR-HSF-044): arg discipline on the Python side had no counterpart for the shell entry
  # points, where the stakes are inverted — `deploy.sh --dry-run` used to mean "really deploy".
  # Sandbox probe: side-effect tools are stubbed, so green means "did not take one step forward".
  "$PYTHON_BIN" "$ROOT/scripts/shell_surface.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/shell_surface.py" check "$ROOT/.."
  bash -n "$ROOT/scripts/deploy.sh"
  bash -n "$ROOT/scripts/build.sh"
  "$NODE_BIN" --check "$ROOT/gw/gateway.js"
  "$NODE_BIN" --input-type=module --check < "$ROOT/perf/stress.js"
}

run_unit() {
  local service
  for service in common iam land project facility sim iot ratelimit rs uplink; do
    local service_root="$ROOT/services/$service"
    if [[ -d "$service_root/tests" ]]; then
      printf '\n== pytest: %s ==\n' "$service"
      PYTHONPATH="$service_root:$ROOT/services/common${PYTHONPATH:+:$PYTHONPATH}" \
        "$PYTHON_BIN" -m pytest "$service_root/tests" -q
    fi
  done
}

run_supply() {
  # Self-proving gate first: proves every rule actually fires, so a "0 findings" run cannot
  # silently mean "the scanner was broken". Evidence JSON lands in logs/supply-chain/.
  "$PYTHON_BIN" "$ROOT/scripts/supply_chain.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/supply_chain.py" all
}

run_contract() {
  # "本文 SDL 即线上契约" (docs/05 卷首冻结声明, A-05-3): the published GraphQL blocks must
  # equal what each subgraph actually prints. Runs offline; only needs pinned strawberry.
  # Round 19 (ADR-HSF-046): the gate now declares its own command surface (USAGE_MODES +
  # ARG_SPEC) and self-proves its four comparison rules against a synthetic doc/subgraph pair,
  # same shape as static_gate's round-18 selftest. `--quiet` stays the documented silent form.
  "$PYTHON_BIN" "$ROOT/scripts/sdl_contract_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/sdl_contract_check.py" check --quiet
  # Round 20 (ADR-HSF-047): the five real subgraph SDLs (printed by the same function that serves
  # `_service { sdl }`) must compose into a supergraph with the gateway's own @apollo/composition —
  # docs/28 G-17 (1) stops being "only provable the moment the gateway boots". Absent node or
  # gw/node_modules is reported as SKIP, never PASS; STRICT=1 turns that SKIP into a block.
  "$PYTHON_BIN" "$ROOT/scripts/supergraph_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/supergraph_check.py" check
  # Round 12: the same rule for the REST surface (docs/28 G-17 的 REST 半边) — every documented
  # METHOD /path must hit a real route, every registered route must be documented, and the
  # deferral ledger cannot hold invented or stale exemptions. Surfaces read from source by AST.
  "$PYTHON_BIN" "$ROOT/scripts/rest_contract_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/rest_contract_check.py" check "$ROOT/.."
  # Round 14: the MQTT topic surface (docs/28 G-17 的第三半边) — three sources of truth are read
  # offline (AST topic constants, the mosquitto ACL block in k8s/30-mqtt.yaml, every `hsf/x/y`
  # string in docs), and a declared-but-closed namespace must never appear as an open ACL row.
  "$PYTHON_BIN" "$ROOT/scripts/mqtt_topic_check.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/mqtt_topic_check.py" check "$ROOT/.."
}

run_partner() {
  # Partner-facing sandbox conformance (docs/00 §9.2 principle 3, ADR-HSF-038): the published
  # thresholds are fingerprinted against the committed baseline, then every published contract
  # error code must have an executable path. `samples`+`verify` then drive the partner command
  # itself (check) over a generated corpus and compare every verdict, so a broken `check` cannot
  # stay green. `clitest` additionally drives every advertised mode through main() and checks the
  # exit code and output shape, so a documented-but-never-runnable command cannot ship (round 10).
  # Offline, no IO outside logs/.
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" fingerprint
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" selftest
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" clitest
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" samples "$ROOT/logs/conformance/samples"
  "$PYTHON_BIN" "$ROOT/scripts/conformance.py" verify "$ROOT/logs/conformance/samples"
}

# Round 16 (ADR-HSF-043): the environment is a gate precondition, not an assumption. `run_env`
# resolves the interpreter, proves it satisfies the committed locks version-by-version, and only
# then is any test allowed to produce a verdict.
run_env
case "$MODE" in
  all)
    run_static
    run_unit
    run_contract
    run_partner
    run_supply
    ;;
  static)
    run_static
    ;;
  unit)
    run_unit
    ;;
  contract)
    run_contract
    ;;
  partner)
    run_partner
    ;;
  supply)
    run_supply
    ;;
  *)
    printf 'Usage: %s [all|static|unit|contract|partner|supply]\n' "$0" >&2
    exit 2
    ;;
esac
