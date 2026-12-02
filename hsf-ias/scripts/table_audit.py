#!/usr/bin/env python3
r"""文档表格结构审计：同一张表里每行的单元格数必须一致（纯离线只读，不改文件）。

第十五轮把它写成一次性取证脚本（`hsf-ias/logs/table_audit.py`），当场抓到 3 处真实破坏：
`docs/27` 的 CTR-12/CTR-13 只有 3 格（该表 15 格）、`docs/28` 的 G-20/G-21 只有 3 格（该表 4 格）。
这两张表是给「契约面/证据缺口」编号用的——少一格意味着引用列（用例名、证据文件、阻塞条件）整列缺失，
读者看到的是编号已登记，实际什么都没承诺。既然它能抓到真东西，就不该是一次性脚本：本轮起它进 `scripts/`
并被 `ci.sh static` 每轮跑（ADR-HSF-040「发布面即命令面」）。

规则：
- 以连续的非空 `| … |` 行为一张表；行内 `\|` 不算分隔符。
- 表内单元格数取多数为基准，少数派行报 `E_TABLE_CELLS`（多数派即该表的事实列数）。
- `E_TABLE_BLIND_DOCS`：一篇 `.md` 都没读到（根目录传错）——扫不到文件的 0 违规不是通过。
- `E_TABLE_BLIND_ROWS`：读到了文件却一张表都没识别出来（格式整体变了，正则失效不等于全对）。

用法: table_audit.py [check [仓库根]] | [selftest] | [--help]
"""
from __future__ import annotations

import contextlib
import io
import re
import shutil
import sys
import tempfile
from pathlib import Path

BOXES = []


def release():
    while BOXES:
        shutil.rmtree(BOXES.pop(), ignore_errors=True)


USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [仓库根]", "selftest": ""}
# 第十九轮（G-21 第二批，ADR-HSF-046）：参数界从 ARG_HINTS 方括号文案迁到结构化
# `ARG_SPEC = {mode: (min, max)}`。方括号个数仍参与对账（selftest 断言 max == 广告的位置参数数），
# 但它不再是契约本体——把提示文案改一个字不再顺便改掉退出码契约，两处必须同批改才会绿。
ARG_SPEC = {"check": (0, 1), "selftest": (0, 0)}
USAGE = "用法: table_audit.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
DOC_GLOBS = ("docs/*.md", "docs/adr/*.md")
_SEP = re.compile(r"(?<!\\)\|")
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--root …]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))


def arity_error(mode: str, extra: int) -> bool:
    """广告的调用形状就是参数契约（ADR-HSF-042/046）：上界读 `ARG_SPEC` 的 max，
    `advertised_positional()` 从文案推导的个数由 selftest 断言与 max 相等——结构与文案互相对账。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


def cells(line: str) -> int:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return len(_SEP.split(body))


def is_row(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and (s.endswith("|") or s.endswith("\\|"))


def doc_files(root: Path) -> list:
    out = []
    for pat in DOC_GLOBS:
        out.extend(sorted(root.glob(pat)))
    return out


def audit_file(path: Path) -> list:
    bad = []
    rows = []
    for idx, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if is_row(raw):
            rows.append((idx, cells(raw)))
            continue
        bad.extend(lint(path, rows))
        rows = []
    bad.extend(lint(path, rows))
    return bad


def lint(path: Path, rows: list) -> list:
    if len({n for _, n in rows}) <= 1:
        return []
    counts = {}
    for ln, n in rows:
        counts.setdefault(n, []).append(ln)
    majority = max(counts, key=lambda k: (len(counts[k]), k))
    out = []
    for n, lns in counts.items():
        if n != majority:
            out.append("E_TABLE_CELLS %s lines=%s cells=%d expected=%d（表内列数必须一致，少一格即整列承诺缺失）"
                       % (path.name, lns[:6], n, majority))
    return out


def check(root: Path) -> tuple:
    files = doc_files(root)
    bad = []
    tables = 0
    for f in files:
        bad.extend(audit_file(f))
        prev = False
        for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
            now = is_row(raw)
            tables += 1 if (now and not prev) else 0
            prev = now
    if not files:
        bad.append("E_TABLE_BLIND_DOCS %s 下一篇 markdown 都没读到（根目录传错？）——扫不到文件的 0 违规不是通过"
                   % root)
    elif not tables:
        bad.append("E_TABLE_BLIND_ROWS 扫了 %d 篇文档却一张表格都没识别出来（文档整体改格式？正则失效？）"
                   % len(files))
    return bad, {"files": len(files), "tables": tables, "violations": len(bad)}


def sandbox(tables) -> Path:
    root = Path(tempfile.mkdtemp())
    BOXES.append(root)
    (root / "docs" / "adr").mkdir(parents=True)
    for name, body in tables.items():
        target = root / "docs" / name if "/" not in name else root / "docs" / name
        target.write_text(body, encoding="utf-8")
    return root


def selftest() -> tuple:
    bad = []
    n = 0

    def run(label, want, tables):
        nonlocal n
        n += 1
        found, _ = check(sandbox(tables))
        if want and not any(want in b for b in found):
            bad.append("selftest %s：期望 %s，实得 %s" % (label, want, found or ["<无违规>"]))
        if not want and found:
            bad.append("selftest %s：期望无违规，实得 %s" % (label, found))

    run("基线：表内列数一致 → 绿", "",
        {"a.md": "| G | 内容 | 用例 | 证据 |\n|---|---|---|---|\n| G-01 | x | y | z |\n\n正文\n"})
    run("转义竖线不算分隔符 → 绿", "",
        {"a.md": "| N | 内容 |\n|---|---|\n| 1 | 管道 \\| 符号 |\n"})
    run("少一格的登记行 → 必红", "E_TABLE_CELLS",
        {"a.md": "| G | 内容 | 用例 | 证据 |\n|---|---|---|---|\n| G-01 | x | y | z |\n| G-02 | 只有两格 |\n"})
    run("引用列整列缺失（3 格 vs 4 格）→ 必红", "E_TABLE_CELLS",
        {"adr/b.md": "| ADR | 主题 | 状态 | 决策 |\n|---|---|---|---|\n| 041 | t | Proposed | d |\n| 043 | t2 | Proposed |\n"})
    run("两列少数派也不放过 → 必红", "E_TABLE_CELLS",
        {"a.md": "| 项 | 命令 | 期望 |\n|---|---|---|\n| x | y | z |\n| w | v | u | t |\n"})
    run("根目录里没有文档 → 必红（哑审计不得报绿）", "E_TABLE_BLIND_DOCS", {})
    run("有文档但没有表格 → 必红（读面失效不是全对）", "E_TABLE_BLIND_ROWS",
        {"a.md": "# 只有散文\n\n没有任何竖线。\n"})

    n += 1
    real = Path(__file__).resolve().parents[2]
    _, st = check(real)
    if not st["files"] or not st["tables"]:
        bad.append("selftest：真实仓库文档/表格面为空 → 扫描面失效")
    n += 1
    if set(ARG_HINTS) != set(USAGE_MODES) or set(ARG_SPEC) != set(USAGE_MODES):
        bad.append("selftest：ARG_HINTS/ARG_SPEC 与 USAGE_MODES 不同源")
    n += 1
    for mode in USAGE_MODES:
        lo, hi = ARG_SPEC[mode]
        if hi != advertised_positional(mode) or lo > hi:
            bad.append("selftest 参数纪律：ARG_SPEC 与用法文案不同源：%s 广告位置参数 %d 个、界=%s"
                       % (mode, advertised_positional(mode), ARG_SPEC[mode]))
    if not (arity_error("selftest", 1) and not arity_error("selftest", 0)
            and not arity_error("check", 1) and arity_error("check", 2)):
        bad.append("selftest 参数纪律：arity 界与 `ARG_SPEC` 不同源")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc_extra = main([sys.argv[0], "selftest", "DUMMY_VALUE"])
        rc_bogus = main([sys.argv[0], "frobnicate-mode"])
    n += 1
    if rc_extra != 2:
        bad.append("selftest 参数纪律：`selftest DUMMY_VALUE` 实跑 exit=%s，应为 2（被忽略的参数即假绿通道）" % rc_extra)
    n += 1
    if rc_bogus != 2:
        bad.append("selftest 参数纪律：未广告模式实跑 exit=%s，应为 2" % rc_bogus)
    release()
    return bad, n, st["files"]


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv
    mode = argv[1] if len(argv) > 1 else "check"
    if mode in ("-h", "--help"):
        print(USAGE)
        return 0
    if mode in ARG_HINTS and arity_error(mode, len(argv) - 2):
        print(USAGE + "  ← `%s` 的参数个数与广告不符（被忽略的参数就是假绿通道）" % mode, file=sys.stderr)
        return 2
    if mode == "selftest":
        bad, cases, files = selftest()
        print("TABLE-AUDIT %s cases=%d files=%d violations=%d"
              % ("FAIL" if bad else "PASS", cases, files, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    if mode == "check":
        root = Path(argv[2]) if len(argv) > 2 else Path(__file__).resolve().parents[2]
        bad, st = check(root)
        print("TABLE-AUDIT %s files=%d tables=%d violations=%d"
              % ("FAIL" if bad else "OK", st["files"], st["tables"], len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
