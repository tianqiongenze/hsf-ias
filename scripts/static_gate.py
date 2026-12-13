# -*- coding: utf-8 -*-
"""gh-platform 静态门禁（形态对齐 HSF static_gate，ADR-045 口径：规则必须配红证明）。

P1 规则面（每条都有 selftest 红证明）：
  1. 角色解析单一来源   —— gh_common/scope.py 必存在且含 ROLE_PRIORITY/resolve_role/widest_of；
                           services/*/app 下 `def scope_where|_role_of` 或优先级表字面量即红（AB-35/ADR-035 形态）
  2. 告警谓词单一来源   —— gh_common/alert_scope.py 同上（AB-35 平台侧预防）
  3. 分页钳制单一来源   —— gh_common/paging.py 必存在；路由构造 OFFSET 而未 import clamp_page 即红
  4. 凭据字面量         —— secret 形状（赋值形 + 行内键名形，AB-40 扩面口径）；env 透传/空占位符豁免
  5. ioredis/CDN        —— 禁用依赖与 CDN 引用
  6. 探针三件套         —— 服务 main 必含 /healthz+/readyz+/metrics
  7. 缺省 DSN           —— services/**/db|tsdb 连接串禁止内置缺省（AB-42 口径）
  8. 扫描面为空         —— files=0 必红
  9. 写入口台账         —— AST 实扫写语句文件集合与 WRITE_ENTRY_FILES 双向对账（AB-38 口径）
"""
from __future__ import annotations

import argparse
import ast
import io
import re
import sys
import tempfile
import contextlib
from pathlib import Path

SELF = Path(__file__).resolve()
ROOT = SELF.parents[1]

USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [仓库根]", "selftest": ""}
ARG_SPEC = {"check": (0, 1), "selftest": (0, 0)}
USAGE = "用法: static_gate.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)

SKIP_DIRS = {".git", "__pycache__", ".venv", ".pytest_cache", "node_modules", "logs",
             "tmp", "dist", "build", "gen", "fixtures"}  # fixtures=selftest 夹具，不进生产扫描面
CODE_EXT = {".py", ".js", ".ts", ".sh", ".yaml", ".yml", ".sql", ".html", ".css"}

SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥明文入库"),
    (re.compile(r"(?i)\b(AKIA[0-9A-Z]{16})\b"), "云访问密钥"),
    (re.compile(r"(?i)\b[A-Z0-9_]*(PASSWORD|PASS|SECRET|TOKEN|KEY)[A-Z0-9_]*\b\s*[=:]\s*['\"]"
                r"(?-i:(?!([A-Z0-9_]{12,})['\"]))[^'\"\s\$]{6,}['\"]"), "疑似硬编码凭据"),
    (re.compile(r"(?i)^\s*[A-Z0-9_]*PASSWORD[A-Z0-9_]*\s*[=:]\s*['\"][^'\"\s]{6,}['\"]"),
     "疑似硬编码口令"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{20,}"), "疑似 Bearer 令牌"),
]
FORBIDDEN_DEPS = [("ioredis", "CONVENTIONS §4 红线：全仓禁用 ioredis")]
CDN_HOSTS = ("unpkg.com", "cdn.jsdelivr.net", "cdnjs.cloudflare.com", "ajax.googleapis.com",
             "fonts.googleapis.com", "fonts.gstatic.com", "bootcdn.net")

# gh_common 单一来源锚（规则 1/2/3 的正主文件必须包含的内容）
SCOPE_NEEDLES = ("ROLE_PRIORITY", "def resolve_role", "def widest_of")
ALERT_SCOPE_NEEDLES = ("def scope_where", "def party_of", "def villages_for")
DUP_DEF_RE = re.compile(
    r"^\s*def (?:scope_where|party_of|villages_for|_villages_for|_role_of)\b"
    r"|^\s*(ROLE|GH_ROLE)_PRIORITY\s*=", re.M)
OFFSET_NO_CLAMP_RE = re.compile(r"OFFSET\s+%s")
WRITE_SQL_RE = re.compile(
    r"\b(INSERT\s+(?:IGNORE\s+)?INTO|REPLACE\s+INTO|UPDATE\s+[\w.]+\s+SET|DELETE\s+FROM"
    r"|TRUNCATE(?:\s+TABLE)?|ALTER\s+TABLE|DROP\s+(?:TABLE|INDEX|DATABASE)|CREATE\s+TABLE"
    r"|LOAD\s+DATA)\b", re.IGNORECASE)
WRITE_ENTRY_FILES = frozenset({
    "services/green/app/repo.py", "services/iam/app/repo.py"})

BAN_DEP_FIXTURE = "const R = requ" + "ire(" + chr(39) + "ior" + "edis" + chr(39) + ");" + chr(10)
# ↑ 运行时拼装被禁依赖字面量：本文件若直接写会被自己抓红（ADR-045 同款教训）

RULE_NAMES = ("角色解析单一来源", "告警谓词单一来源", "分页钳制单一来源", "凭据字面量",
              "禁用依赖", "CDN 引用", "探针三件套", "缺省DSN", "扫描面为空",
              "SQL写入口未登记", "写入口台账失效")


def iter_files(root: Path):
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in root.walk():
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = dirpath / name
            if path.suffix in CODE_EXT:
                yield path.relative_to(root).as_posix(), path


def secrets_hit(line: str) -> str | None:
    for pat, why in SECRET_PATTERNS:
        if pat.search(line):
            return why
    return None


def sql_write_files(root: Path) -> set:
    found = set()
    for rel, path in iter_files(root):
        if not rel.startswith("services/") or path.suffix != ".py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if any(isinstance(c, ast.Constant) and isinstance(c.value, str)
                   and WRITE_SQL_RE.search(c.value) for c in ast.walk(node)
                   if isinstance(node, (ast.Assign, ast.AnnAssign, ast.FunctionDef))):
                found.add(rel)
                break
    return found


def check_service_mains(root: Path, findings: list):
    probe_needles = ("/healthz", "/readyz", "/metrics")
    for rel, path in iter_files(root):
        if re.fullmatch(r"services/[a-z]+/app/main\.py", rel):
            text = path.read_text(encoding="utf-8", errors="replace")
            # 探针可由 gh_common.web.create_app 工厂间接提供——main.py import 了它即视为合规；
            # 否则主文件必须直接声明三条路由。
            if "create_app" in text:
                continue
            for needle in probe_needles:
                if needle not in text:
                    findings.append(("探针三件套", rel, "缺 %s（CONVENTIONS §6）" % needle))


def check_default_dsn(root: Path, findings: list):
    pat = re.compile(r" os\.environ\.get\(\s*[\"'](\w*DSN\w*)[\"']\s*,\s*[\"'][^\"']+[\"']\s*\)")
    for rel, path in iter_files(root):
        if path.suffix != ".py" or "test" in rel:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            m = pat.search(line)
            if m:
                findings.append(("缺省DSN", "%s:%d" % (rel, lineno),
                                 "env %s 带代码缺省连接串（AB-42：fail-closed，禁止内置回退）" % m.group(1)))


def check_scope_single_source(root: Path, findings: list):
    base = root / "services" / "common" / "gh_common" / "scope.py"
    if not base.is_file():
        findings.append(("角色解析单一来源", "services/common/gh_common/scope.py:0",
                         "scope.py 缺失（单一来源被删）"))
    else:
        text = base.read_text(encoding="utf-8", errors="ignore")
        for needle in SCOPE_NEEDLES:
            if needle not in text:
                findings.append(("角色解析单一来源", str(base), "缺 %s" % needle))
    abase = root / "services" / "common" / "gh_common" / "alert_scope.py"
    if not abase.is_file():
        findings.append(("告警谓词单一来源", "services/common/gh_common/alert_scope.py:0",
                         "alert_scope.py 缺失"))
    else:
        text = abase.read_text(encoding="utf-8", errors="ignore")
        for needle in ALERT_SCOPE_NEEDLES:
            if needle not in text:
                findings.append(("告警谓词单一来源", str(abase), "缺 %s" % needle))
    for rel, path in iter_files(root):
        if path.suffix != ".py" or rel.startswith("services/common/"):
            continue
        m = DUP_DEF_RE.search(path.read_text(encoding="utf-8", errors="replace"))
        if m:
            findings.append(("角色解析单一来源", rel,
                             "子图自定义角色谓词/优先级表，应转发 gh_common（%s）" % m.group(0).strip()))


def check_paging_single_source(root: Path, findings: list):
    base = root / "services" / "common" / "gh_common" / "paging.py"
    if not base.is_file():
        findings.append(("分页钳制单一来源", "services/common/gh_common/paging.py:0",
                         "paging.py 缺失"))
        return
    for rel, path in iter_files(root):
        if path.suffix != ".py" or "test" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if OFFSET_NO_CLAMP_RE.search(text) and "clamp_page" not in text:
            findings.append(("分页钳制单一来源", rel,
                             "构造 OFFSET 分页但未 import gh_common.paging.clamp_page"))


def check_write_entries(root: Path, findings: list):
    if not (root / "services").is_dir():
        return
    actual = sql_write_files(root)
    for rel in sorted(actual - WRITE_ENTRY_FILES):
        findings.append(("SQL写入口未登记", rel, "写语句不在 WRITE_ENTRY_FILES 台账"))
    for rel in sorted(WRITE_ENTRY_FILES - actual):
        findings.append(("写入口台账失效", rel, "台账条目已不含写语句，须同步"))


def run(root: Path):
    findings = []
    n_files = 0
    for rel, path in iter_files(root):
        n_files += 1
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            findings.append(("读文件失败", rel, str(e)))
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            why = secrets_hit(line)
            if why:
                findings.append(("凭据字面量", "%s:%d" % (rel, lineno), why))
            for dep, why2 in FORBIDDEN_DEPS:
                if re.search(rf"(?:require|import)\s*\(?\s*[\"']{dep}", line) or f'"{dep}":' in line:
                    findings.append(("禁用依赖", "%s:%d" % (rel, lineno), why2))
            if path.suffix in {".html", ".js", ".css"}:
                for host in CDN_HOSTS:
                    if host in line:
                        findings.append(("CDN 引用", "%s:%d" % (rel, lineno), host))
    check_scope_single_source(root, findings)
    check_paging_single_source(root, findings)
    check_service_mains(root, findings)
    check_default_dsn(root, findings)
    check_write_entries(root, findings)
    if n_files == 0:
        findings.append(("扫描面为空", "0", "扫不到任何文件——扫不到东西时的 violations=0 不是通过"))
    return findings, n_files


def check(root: Path) -> int:
    findings, n_files = run(root)
    for rule, loc, detail in findings:
        print("VIOLATION | %-16s | %s | %s" % (rule, loc, detail))
    print("SUMMARY violations=%d files=%d root=%s" % (len(findings), n_files, root))
    if findings:
        print("❌ STATIC-GATE FAIL")
        return 1
    print("✅ STATIC-GATE OK")
    return 0


# ── selftest：损坏夹具让每条规则至少红一次（ADR-045 口径）─────────────────────────
FIX = {
    "services/common/gh_common/scope.py": (
        "ROLE_PRIORITY = (\"park_admin\", \"zone_lead\")\n"
        "def resolve_role(claims):\n    return claims.get(\"role\")\n"
        "def widest_of(roles, table):\n    return \"\"\n"),
    "services/common/gh_common/alert_scope.py": (
        "def scope_where(role, uid):\n    return \"\", []\n"
        "def party_of(uid):\n    return {}\n"
        "def villages_for(role, uid, code):\n    return []\n"),
    "services/common/gh_common/paging.py": (
        "def clamp_page(page, size):\n    return max(1, page), min(max(size, 1), 100)\n"),
    "services/iam/app/main.py": (
        "from fastapi import FastAPI\napp = FastAPI()\n\n"
        "@app.get(\"/x\")\ndef x():\n    return 1\n"),
    "services/green/app/main.py": (
        "import os\nDSN = os.environ.get(\"GH_TIMESCALE_DSN\", \"postgresql://u:p@localhost/db\")\n"
        "SECRET = \"abcdef123456\"\n"),
    "services/green/app/repo.py": (
        "SQL = \"INSERT INTO gh_biz.t(a) VALUES (%s)\"\n"
        "import redis\nr = redis.Redis()\n"),  # 台账内合法写入口
    "services/green/app/direct.py": (
        "# 未登记的 SQL 写入口（AST 只认 .py；ioredis 禁用依赖由 fixtures/bad_require.js 触发）\n"
        "SQL2 = \"UPDATE gh_biz.u SET a=1\"\n"
        "SQL3 = \"DELETE FROM gh_biz.v\"\n"),
    "web/bad.html": "<script src=\"https://unpkg.com/vue@3\"></script>\n",
    "web/bad_require.js": BAN_DEP_FIXTURE,  # 运行时拼装（本文件不写被禁字面量）；放 web/ 因 fixtures 已被 SKIP
}


def selftest() -> int:
    bad, cases = [], 0
    want = set(RULE_NAMES)
    fired = set()
    with tempfile.TemporaryDirectory(prefix="gh-staticbox-") as td:
        box = Path(td)
        for rel, body in FIX.items():
            f = box / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body, encoding="utf-8")
        findings, n_files = run(box)
        fired |= {r for r, _l, _s in findings}
        cases += 1
        if n_files < len(FIX):
            bad.append("夹具扫描面失效：写入 %d 个文件只读到 %d 个" % (len(FIX), n_files))
        # 空面必红
        with tempfile.TemporaryDirectory(prefix="gh-empty-") as td2:
            f2, n2 = run(Path(td2))
            fired |= {r for r, _l, _s in f2}
            if not any(r == "扫描面为空" for r, _l, _s in f2):
                bad.append("空扫描面未判红")
        cases += 1
    cases += 1
    missing = sorted(want - fired)
    if missing:
        bad.append("规则无红证明夹具：%s" % missing)
    for line in bad:
        print("  " + line)
    print("GH-STATIC-GATE-SELFTEST %s cases=%d rules=%d fired=%d violations=%d"
          % ("FAIL" if bad else "PASS", cases, len(want), len(fired & want), len(bad)))
    return 1 if bad else 0


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    head = argv[1] if len(argv) > 1 else "check"
    if head in ("-h", "--help"):
        print(USAGE)
        return 0
    if head not in USAGE_MODES:
        print(USAGE + "  ← 未广告的模式名：%s" % head, file=sys.stderr)
        return 2
    if head == "selftest":
        if len(argv) > 2:
            print(USAGE + "  ← selftest 不接受位置参数", file=sys.stderr)
            return 2
        return selftest()
    rest = argv[2:]
    lo, hi = ARG_SPEC["check"]
    if len(rest) < lo or len(rest) > hi:
        print(USAGE + "  ← check 位置参数个数越界", file=sys.stderr)
        return 2
    return check(Path(rest[0]) if rest else ROOT)


if __name__ == "__main__":
    sys.exit(main())
