# -*- coding: utf-8 -*-
"""HSF 供应链与发布证明门禁（provider-neutral，仅标准库）。

关闭 docs/06 §12.3 "当前工具链差距"中可本地执行的部分：SBOM / SAST / SCA / 镜像扫描 /
签名。设计原则（与 CONVENTIONS §2.18、docs/25 §14 一致）：

- 无外部托管假定：syft/trivy/cosign/pip-audit 缺失时输出 **SKIP 而非 PASS**；
  STRICT=1 时 SKIP 视为失败（防止"命中 0 却 err=0"的静默失效）。
- 只读取仓库文件并写 logs/ 证据，不部署、不调用外部 API、不改动集群。
- 规则本身是 grep/AST 级最小可用集，不宣称替代专业 SAST 工具。

用法：python scripts/supply_chain.py [selftest|sbom|sast|sca|image|sign|all]
     STRICT=1 时 SKIP 视为阻塞（用于发布窗口，禁止"未执行=通过"）。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "logs" / "supply-chain"
STRICT = os.environ.get("STRICT", "0") == "1"

CODE_EXT = {".py", ".js", ".ts", ".sh", ".yaml", ".yml", ".sql", ".html", ".css"}
SKIP_DIRS = {".git", "__pycache__", ".venv-hsf", ".pytest_cache", "node_modules", "logs",
             "tmp", "dist", "build", ".workbuddy-ai"}

SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥明文入库"),
    (re.compile(r"(?i)\b(AKIA[0-9A-Z]{16})\b"), "云访问密钥"),
    (re.compile(r"(?i)^\s*([A-Z0-9_]*(PASS|SECRET|TOKEN|KEY)[A-Z0-9_]*)\s*[=:]\s*['\"]"
                r"(?-i:(?!([A-Z0-9_]{12,})['\"]))[^'\"\s]{12,}['\"]"), "疑似硬编码凭据"),
    (re.compile(r"(?i)^\s*[A-Z0-9_]*PASSWORD[A-Z0-9_]*\s*[=:]\s*['\"][^'\"\s]{6,}['\"]"),
     "疑似硬编码口令"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{20,}"), "疑似 Bearer 令牌"),
]
# 无"整文件静音"：夹具类命中仍逐条出现在证据里，只是判定为 false-positive（见 _triage_match）；
# 台账条目若一轮都不命中任何发现，本身按阻塞处理（见 _stale_triage）。
SEVERITY = {"secret": "high", "forbidden-dep": "high", "cdn-dependency": "high",
            "cmd-downlink": "high", "shell-injection": "high", "abs-path": "medium",
            "unsafe-call": "medium"}

# 人工分诊台账：每条必须写明判定与依据；未分诊的 high 一律阻塞。
# 分诊不是"改判合格"——accepted-risk 仍会以 WARN + ownerReview 出现在证据和报告里，
# false-positive 也必须在证据里逐条可见（禁止整文件静音，防止新凭据混入豁免文件）。
TRIAGE = [
    {"rule": "secret", "path": "services/iam/app/repo.py", "contains": "ORG_TREE_KEY",
     "decision": "false-positive",
     "reason": "值为 Redis 缓存键命名空间（04 号 §8.2），非凭据",
     "ownerReview": False},
    {"rule": "secret", "path": "services/iam/app/repo.py", "contains": "DEFAULT_PASSWORD",
     "decision": "accepted-risk",
     "reason": "docs/04 §9.1 冻结的演示种子口令（15 个演示账号），仅用于 hsf-dev 验收；"
               "生产放行前必须由 owner 轮换并改为 env 注入——见 docs/25 R-33",
     "ownerReview": True},
    {"rule": "forbidden-dep", "path": "scripts/static_gate.py",
     "contains": ["REDIS = ", "const r = "],
     "decision": "false-positive",
     "reason": "第十八轮 static_gate.py selftest 的损坏夹具字面量（FIX 的 services/iot/app/main.py 条目）："
               "该门禁必须持有 ioredis 的被检样本才能证明这条规则可红（ADR-HSF-045）；"
               "台账本身不再抄一遍被禁字面量——抄进去就等于在本文件里造出一条新命中",
     "ownerReview": False},
]

FORBIDDEN_DEPS = [("ioredis", "CONVENTIONS-P2 T-3 红线：全仓禁用 ioredis")]
CDN_HOSTS = ("unpkg.com", "cdn.jsdelivr.net", "cdnjs.cloudflare.com", "ajax.googleapis.com",
             "fonts.googleapis.com", "fonts.gstatic.com", "bootcdn.net", "cdn.jsdelivr.net")
UNSAFE_CALLS = {"eval", "exec", "pickle.loads", "yaml.unsafe_load", "marshal.load"}
ABS_PATH_RE = re.compile(r"[\"'](?:[A-Za-z]:[\\\\/]|/(?:data|mnt|home|opt|srv|Users)/)")
CMD_PUBLISH_RE = re.compile(r"(?:publish|PUBLISH)\s*\(\s*[\"'][^\"']*hsf/cmd")

# hsf/cmd 下行只允许出现在"永不发布"的预案/测试/文档中（ADR-HSF-030 §1）
CMD_ALLOWLIST = {"services/iot/app/control.py", "services/iot/tests/test_control.py",
                 "scripts/supply_chain.py"}

# 行级规则清单：selftest 按此逐项要求夹具，新增规则必须同时补夹具否则门禁自检失败
GREP_RULES = ("secret", "forbidden-dep", "cdn-dependency", "cmd-downlink", "abs-path")


def iter_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(ROOT).as_posix()
            if path.suffix in CODE_EXT or name.startswith("requirements"):
                yield rel, path


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _finding(findings: list, rule: str, rel: str, line: int, detail: str) -> None:
    findings.append({"rule": rule, "path": rel, "line": line, "detail": detail})


# ── SBOM ────────────────────────────────────────────────────────────────
def collect_pins() -> list:
    components = []
    for rel, path in iter_files():
        if not Path(rel).name.startswith("requirements"):
            continue
        for lineno, line in enumerate(read_text(path).splitlines(), 1):
            text = line.split("#")[0].strip()
            if "==" not in text:
                if text and not text.startswith("-r"):
                    components.append({"name": text, "version": None, "pinned": False,
                                       "declaredIn": rel, "line": lineno})
                continue
            name, _, version = text.partition("==")
            components.append({"name": name.strip(), "version": version.strip(), "pinned": True,
                               "declaredIn": rel, "line": lineno})
    return components


def sbom() -> dict:
    components = collect_pins()
    sources = []
    for rel, path in iter_files():
        if Path(rel).name.startswith("requirements"):
            continue
        sources.append({"path": rel, "sha256": sha256(path), "bytes": path.stat().st_size})
    unpinned = [c for c in components if not c["pinned"]]
    tool = shutil.which("syft")
    if tool:
        note = "syft 可用：本 SBOM 为 stdlib 补集，可另行交叉核对"
    else:
        note = "syft/cdxgen 不可用：SBOM 由 requirements 锁定项 + 源码摘要构成"
    bom = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
           "metadata": {"component": {"type": "platform", "name": "hsf-ias",
                                      "version": os.environ.get("TAG", "workspace")},
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "tools": [{"vendor": "hsf", "name": "supply_chain.py", "version": "1"}],
                        "note": note},
           "components": [{"type": "library", "bom-ref": f"pkg:pypi/{c['name']}@{c['version']}",
                           "name": c["name"], "version": c["version"] or "unpinned",
                           "purl": f"pkg:pypi/{c['name']}@{c['version']}" if c["pinned"] else None,
                           "declaredIn": c["declaredIn"], "line": c["line"]}
                          for c in components],
           "hsf:sourceDigests": sources, "hsf:unpinnedCount": len(unpinned)}
    return {"status": "PASS" if not unpinned else "FAIL", "bom": bom, "unpinned": unpinned,
            "components": len(components), "sources": len(sources),
            "note": "ADR-HSF-033：裸名依赖属阻塞项，不得以 WARN 形式合入"}


# ── SAST ────────────────────────────────────────────────────────────────
def sast() -> dict:
    findings = []
    lines_cache = {}

    def line_text(rel, lineno):
        if rel not in lines_cache:
            lines_cache[rel] = read_text(ROOT / rel).splitlines()
        rows = lines_cache[rel]
        return rows[lineno - 1] if 0 < lineno <= len(rows) else ""

    for rel, path in iter_files():
        text = read_text(path)
        if not text:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern, why in SECRET_PATTERNS:
                if pattern.search(line):
                    _finding(findings, "secret", rel, lineno, why)
            for dep, why in FORBIDDEN_DEPS:
                if re.search(rf"(?:require|import)\s*\(?\s*[\"']{dep}", line) \
                        or f'"{dep}":' in line:
                    _finding(findings, "forbidden-dep", rel, lineno, why)
            if path.suffix in {".html", ".js", ".css"}:
                for host in CDN_HOSTS:
                    if host in line:
                        _finding(findings, "cdn-dependency", rel, lineno, f"引用 {host}")
            if "hsf/cmd" in line and path.suffix in {".py", ".js", ".sh", ".yaml"} \
                    and CMD_PUBLISH_RE.search(line) and rel not in CMD_ALLOWLIST:
                _finding(findings, "cmd-downlink", rel, lineno,
                         "ADR-HSF-030 §1：禁止代码路径向 hsf/cmd 发布")
            if path.suffix == ".py" and rel.startswith("services/") and ABS_PATH_RE.search(line):
                if "test" not in Path(rel).name:
                    _finding(findings, "abs-path", rel, lineno,
                             "ADR-HSF-031：服务源码不得新增绝对本地路径")
        if path.suffix == ".py":
            findings.extend(_python_ast_findings(rel, text))

    matched = set()
    for f in findings:
        f["severity"] = SEVERITY.get(f["rule"], "medium")
        f["lineText"] = line_text(f["path"], f["line"]).strip()[:160]
        idx, tri = _triage_match(f)
        f["triage"] = tri
        if idx is not None:
            matched.add(idx)
    stale = _stale_triage(matched)
    blocking = [f for f in findings if not f["triage"] and f["severity"] == "high"]
    review = [f for f in findings if f["triage"] and f["triage"].get("ownerReview")]
    status = "FAIL" if (blocking or stale) else ("WARN" if findings else "PASS")
    return {"status": status, "violations": len(findings) + len(stale),
            "blocking": len(blocking) + len(stale), "triaged": len(matched),
            "staleTriage": len(stale), "staleEntries": stale,
            "ownerReviewRequired": len(review), "findings": findings}


def _needles(entry: dict) -> list:
    """`contains` 允许写一个字符串或一组字符串——一组时**全部命中**才算同一条目。

    给"分诊台账自身不得抄写被禁字面量"留出表达空间：夹具行可以用它旁边的两个标识符锁定。
    第十八轮真实踩过一次——为了在 `reason` 里解释为什么豁免，把被禁写法原样抄进注释，
    本文件立刻多出一条 `forbidden-dep` 命中；说明这条规则不是纸面规则。
    """
    raw = entry.get("contains")
    return [raw] if isinstance(raw, str) else list(raw or [])


def _triage_match(finding: dict):
    """返回 (台账下标, 判定) —— 下标用于反查"哪条台账本轮真的被用上"。

    分诊必须精确到"某文件的某一类字面量"——不接受文件级/规则级通配，
    否则同一文件后来混入的真凭据会被旧条目自动静音。
    """
    for idx, entry in enumerate(TRIAGE):
        needles = _needles(entry)
        if entry["rule"] == finding["rule"] and entry["path"] == finding["path"] \
                and needles and all(n in finding["lineText"] for n in needles):
            return idx, {k: v for k, v in entry.items() if k != "contains"}
    return None, None


def _stale_triage(matched: set) -> list:
    """一条从没命中任何发现的台账条目不是"保险"，而是一次没人使用的静音。

    台账写错 `contains`、或对应的命中早已消失却留着条目，效果都是"以后这条规则在该文件失效"——
    与第十三轮"扫不到东西不得报绿"同一条口径，所以失效条目直接判阻塞，逼着每轮核对台账是否承重。
    """
    return [{"rule": e["rule"], "path": e["path"], "contains": e["contains"],
             "detail": "分诊台账未命中本轮任何发现（contains 写错＝静音；命中已消失＝应删条目）"}
            for i, e in enumerate(TRIAGE) if i not in matched]




def _python_ast_findings(rel: str, text: str) -> list:
    findings = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return findings
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else (
                f"{_dotted(func.value)}.{func.attr}" if isinstance(func, ast.Attribute) else "")
            if name in UNSAFE_CALLS:
                findings.append({"rule": "unsafe-call", "path": rel, "line": node.lineno,
                                 "detail": name})
            if name == "subprocess.run" or name.startswith("subprocess."):
                if any(k.arg == "shell" and getattr(k.value, "value", False) is True
                       for k in node.keywords):
                    findings.append({"rule": "shell-injection", "path": rel, "line": node.lineno,
                                     "detail": "subprocess shell=True"})
    return findings


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


# ── SCA ─────────────────────────────────────────────────────────────────
def _tool_audit() -> dict:
    if shutil.which("pip-audit"):
        proc = subprocess.run(["pip-audit", "-r", "requirements-base.txt", "--format", "json"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        return {"tool": "pip-audit", "returncode": proc.returncode,
                "exit": "PASS" if proc.returncode == 0 else "FAIL",
                "stderr": proc.stderr[-800:]}
    return {"tool": None, "exit": "SKIP",
            "reason": "pip-audit 不可用；离线环境不得假定外部漏洞库"}


def sca() -> dict:
    components = collect_pins()
    unpinned = [c for c in components if not c["pinned"]]
    lockfiles = [rel for rel, _ in iter_files()
                 if Path(rel).name in {"package-lock.json", "package.json"}]
    manifest_drift = []
    for rel, path in iter_files():
        if Path(rel).name == "package.json":
            declared = set(json.loads(read_text(path) or "{}").get("dependencies", {}))
            for dep, _why in FORBIDDEN_DEPS:
                if dep in declared:
                    manifest_drift.append({"file": rel, "dependency": dep})
    audit = _tool_audit()
    status = "PASS" if not unpinned and not manifest_drift and audit["exit"] == "PASS" else (
        "SKIP" if audit["exit"] == "SKIP" and not unpinned and not manifest_drift else "FAIL")
    return {"status": status, "unpinned": unpinned, "manifestDrift": manifest_drift,
            "lockfiles": lockfiles, "advisoryScan": audit,
            "note": "pin 完整性 + 禁用依赖交叉核对； advisories 依赖外部工具"}


def image_scan() -> dict:
    for tool in ("trivy", "grype"):
        if shutil.which(tool):
            return {"status": "SKIP", "tool": tool, "exit": "TOOL-AVAILABLE-NOT-EXECUTED",
                    "reason": f"{tool} 已安装但镜像扫描需镜像与 registry，属发布窗口动作，"
                              "本地无镜像可扫时不得记为通过",
                    "next": f"{tool} 10.167.2.175:30500/hsf/<svc>:<tag>（部署 owner 执行）"}
    return {"status": "SKIP", "tool": None, "exit": "TOOL-MISSING",
            "reason": "trivy/grype 未安装；镜像扫描须在构建/发布窗口由平台 owner 执行"}


def sign() -> dict:
    for tool in ("cosign", "gpg"):
        if shutil.which(tool):
            return {"status": "SKIP", "tool": tool, "exit": "TOOL-AVAILABLE-NOT-EXECUTED",
                    "reason": "未生成签名：签名密钥与发布窗口属 owner 决策，"
                              "本地自签无法验证信任链，禁止伪签名",
                    "next": "对不可变镜像 tag 签名并留存 provenance（发布窗口动作）"}
    return {"status": "SKIP", "tool": None, "exit": "TOOL-MISSING",
            "reason": "cosign/gpg 不可用：不生成伪签名；签名与 provenance 属放行前缺口"}


# ── 自检：证明每条规则真的会命中（防"命中 0 却 err=0"的静默失效） ──────────
# 夹具放在 scripts/supply_chain_fixtures.json（.json 不在扫描后缀集内，避免自检夹具
# 被自身扫成违规，也保证"数据"与"规则"分离）。
FIXTURES_PATH = ROOT / "scripts" / "supply_chain_fixtures.json"


def _rule_hit(rule: str, line: str) -> bool:
    if rule == "secret":
        return any(p.search(line) for p, _why in SECRET_PATTERNS)
    if rule == "forbidden-dep":
        return any(re.search(rf"(?:require|import)\s*\(?\s*[\"']{dep}", line) or f'"{dep}":' in line
                   for dep, _w in FORBIDDEN_DEPS)
    if rule == "cdn-dependency":
        return any(host in line for host in CDN_HOSTS)
    if rule == "cmd-downlink":
        return "hsf/cmd" in line and bool(CMD_PUBLISH_RE.search(line))
    if rule == "abs-path":
        return bool(ABS_PATH_RE.search(line))
    raise KeyError(rule)


def selftest() -> dict:
    fixtures = json.loads(read_text(FIXTURES_PATH) or "{}")
    failures, cases = [], 0
    for rule in GREP_RULES:
        if not fixtures.get(rule):
            # 某条规则没有任何夹具 = 该规则实际未被验证过，必须显式失败而非静默跳过
            failures.append({"case": f"fixture-missing:{rule}", "expect": "至少一条命中/未命中夹具"})
            continue
        for case in fixtures[rule]:
            cases += 1
            if _rule_hit(rule, case["line"]) != case["expect"]:
                failures.append({"case": f"{rule}:{case['expect']}", "line": case["line"][:70],
                                 "expect": case["expect"]})
    for rule in sorted(set(fixtures) - set(GREP_RULES) - {"ast"}):
        if rule.startswith("_"):
            continue        # `_note` 等下划线前缀键是夹具元数据，不是规则分组
        failures.append({"case": f"fixture-rule:{rule}",
                         "expect": "夹具分组名必须是已注册规则，否则该组永远不会被执行"})
    for case in fixtures.get("ast", []):
        cases += 1
        hits = [f for f in _python_ast_findings("fixture.py", case["src"])
                if f["rule"] == case["rule"]]
        if len(hits) != case["expect"]:
            failures.append({"case": f"ast:{case['rule']}", "expect": case["expect"],
                             "got": len(hits)})
    cases += 2 + len(TRIAGE)
    if "services/iot/app/control.py" not in CMD_ALLOWLIST:
        failures.append({"case": "cmd-allowlist",
                         "expect": "control.py 在允许清单（预案常量所在文件）"})
    cases += 1
    if len(_stale_triage(set())) != len(TRIAGE):
        failures.append({"case": "stale-triage:all",
                         "expect": f"没有任何命中时须逐条列出 {len(TRIAGE)} 条台账"})
    cases += 1
    if _stale_triage(set(range(len(TRIAGE)))):
        failures.append({"case": "stale-triage:covered", "expect": "全部命中时不得凭空造出失效项"})
    if not any(t["decision"] == "accepted-risk" for t in TRIAGE):
        failures.append({"case": "triage-ledger", "expect": "至少一条 accepted-risk 台账"})
    for entry in TRIAGE:
        missing = [k for k in ("rule", "path", "reason", "decision")
                   if not str(entry.get(k) or "").strip()]
        if not [n for n in _needles(entry) if n.strip()]:
            missing.append("contains")
        if not isinstance(entry.get("ownerReview"), bool):
            missing.append("ownerReview")
        if missing or entry["decision"] not in ("false-positive", "accepted-risk"):
            failures.append({"case": f"triage-entry:{entry.get('path')}",
                             "expect": f"字段完整且判定合法，缺 {missing}"})
    cases += 1
    saved = list(TRIAGE)
    try:
        TRIAGE[:] = [{"rule": "__selftest__", "path": "x.py", "contains": ["ALPHA", "OMEGA"],
                      "decision": "false-positive", "reason": "AND 语义探针"}]
        idx_partial, _ = _triage_match({"rule": "__selftest__", "path": "x.py",
                                        "lineText": "ALPHA only"})
        if idx_partial is not None:
            failures.append({"case": "triage-and-needles",
                             "expect": "只命中部分 needles 不得算分诊（否则静音面被悄悄放大）"})
    finally:
        TRIAGE[:] = saved
    if not fixtures:
        failures.append({"case": "fixtures-present", "expect": str(FIXTURES_PATH)})
    return {"status": "PASS" if not failures else "FAIL", "cases": cases,
            "violations": len(failures), "findings": failures,
            "note": "自检只验证规则命中能力，不代表仓库扫描结果"}


def write_evidence(name: str, payload: dict) -> str:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    target = LOG_DIR / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{name}.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target.relative_to(ROOT.parent).as_posix()


def main() -> int:
    parser = argparse.ArgumentParser(description="HSF supply-chain gate")
    parser.add_argument("mode", nargs="?", default="all",
                        choices=["sbom", "sast", "sca", "image", "sign", "selftest", "all"])
    args = parser.parse_args()
    runners = {"sbom": sbom, "sast": sast, "sca": sca, "image": image_scan, "sign": sign,
               "selftest": selftest}
    modes = list(runners) if args.mode == "all" else [args.mode]
    results, evidence = {}, []
    for mode in modes:
        result = runners[mode]()
        result["mode"] = mode
        evidence.append(write_evidence(mode, result))
        results[mode] = result
        extras = []
        if "violations" in result:
            extras.append(f"violations={result['violations']}(blocking={result.get('blocking')})")
        if "unpinned" in result:
            extras.append(f"unpinned={len(result['unpinned'])}")
        if "advisoryScan" in result:
            extras.append(f"advisories={result['advisoryScan']['exit']}")
        print(f"[{mode}] status={result['status']} " + " ".join(extras)
              + (f" reason={result['reason']}" if result.get("reason") else ""))
        for finding in result.get("findings", [])[:12]:
            if "case" in finding:
                print(f"   ! selftest {finding['case']} expect={finding.get('expect')} "
                      f"got={finding.get('got')}")
                continue
            tri = finding.get("triage")
            tag = f"triaged:{tri['decision']}" if tri else f"severity={finding['severity']}"
            print(f"   ! {finding['rule']} {finding['path']}:{finding['line']} "
                  f"{finding['detail']} [{tag}]")
        for st in result.get("staleEntries", []):
            print(f"   ! stale-triage {st['rule']} {st['path']} {st['detail']}")
    if args.mode == "all":
        print("evidence: " + ", ".join(evidence))
    blocking = []
    for mode, result in results.items():
        status = result["status"]
        if status == "FAIL":
            blocking.append(mode)
        elif status == "WARN":
            print(f"   ~ {mode}: WARN（存在分诊项/待复核项，不计为通过）")
            if STRICT and result.get("ownerReviewRequired"):
                blocking.append(f"{mode}(STRICT-OWNER-REVIEW)")
        if STRICT and status == "SKIP":
            blocking.append(f"{mode}(STRICT-SKIP)")
    if blocking:
        print(f"❌ SUPPLY-CHAIN BLOCKED: {','.join(blocking)}")
        return 1
    print("✅ SUPPLY-CHAIN OK（SKIP/WARN 项已在证据中如实标注，不计为通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
