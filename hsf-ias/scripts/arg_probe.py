#!/usr/bin/env python3
r"""参数纪律探针：每个已发布门禁模式在「多带一个无意义参数」时是否真的变红（只跑离线模式）。

第十五轮的取证结果（`hsf-ias/logs/arg_matrix_r15.txt`，`silent_ignore=3`）：
`doc_surface.py` / `mqtt_topic_check.py` / `rest_contract_check.py` 的 `selftest DUMMY_VALUE` 全部 exit=0，
而同批的 `conformance.py` / `supply_chain.py` 是 exit=2。被静默忽略的参数等于「CI 里怎么写都绿」——
复制粘贴串行、把 `check` 的仓库根留给 `selftest`，都不会让流水线变红。第十五轮修完三处后，
这个结论只剩人眼核对过一次的取证脚本作支撑（`hsf-ias/logs/arg_probe.py`，gitignored）。

本轮把它升格为门禁并接进 `ci.sh static`，理由与第十三轮「没跑过的命令不是门禁」、ADR-HSF-040
「发布面即命令面」一致：**能抓到真缺陷的核对必须是每轮自动跑的**。它同时补上 ADR-HSF-042 的
`G-21` 半边——Python 侧 `USAGE_MODES`/argparse 两类声明全部纳入回归；shell 侧（`ci.sh`/`deploy.sh`/
`build.sh` 的位置参数）仍不在本探针射程内，保持开放。

规则：
- 只读、只跑无需外部输入的模式（`SAFE` 集合：`selftest` / `clitest` / `fingerprint` / `surface`），
  绝不触碰 `check <仓库根>` 或 `samples <目录>`——那些会写文件，且它们的参数形状是真实输入。
- 某模式裸跑 exit=0 且多带垃圾参数仍 exit=0 → `E_ARG_SILENT_IGNORE`，`check` 以 exit=1 结束。
- 探针**不扫自身**（`SELF_NAMES`），且带一道硬守卫：本轮第一次把它接进 CI 时，`check` 里跑的
  `arg_probe.py selftest` 又调了一次 `check`，指数级派生子进程（`tasklist` 一度 1900+ 个 python.exe，
  靠按命令行匹配分代 `taskkill /F /T` 才清干净）。子进程环境带 `HSF_ARG_PROBE_DEPTH`，探针见到 >=1
  直接 exit=3 拒绝再开一代——自指的核对必须由 in-process 断言完成，不能由 subprocess 完成。
- `E_ARG_BLIND_SCRIPTS`：`scripts/` 下一把 `.py` 都没读到（根目录传错）。
- `E_ARG_BLIND_MODES`：读到了脚本却一个可核对模式都没解析出来（声明方式整体改了）。

模式名从工具**自己的声明**里读（`USAGE_MODES = (...)` 或 argparse `choices=[...]`），不维护第二份清单——
与 ADR-HSF-038 决策 2「单一来源」、第十二轮 `doc_surface.py` 自动发现 `scripts/*.py` 同一口径。

用法: arg_probe.py [check [仓库根]] | [selftest] | [--help]
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BOXES = []


def release():
    while BOXES:
        shutil.rmtree(BOXES.pop(), ignore_errors=True)


USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [仓库根]", "selftest": ""}
# 第十九轮（G-21 第二批，ADR-HSF-046）：参数界从方括号文案迁到结构化 ARG_SPEC，两处互相对账。
ARG_SPEC = {"check": (0, 1), "selftest": (0, 0)}
USAGE = "用法: arg_probe.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
NOISE = "ARG_PROBE_NOISE"
DEPTH_ENV = "HSF_ARG_PROBE_DEPTH"
SELF_NAMES = {Path(__file__).name}
SAFE = ("selftest", "clitest", "fingerprint", "surface")
TUPLE_RE = re.compile(r"^USAGE_MODES\s*=\s*\(([^)]*)\)", re.M)
CHOICES_RE = re.compile(r"choices\s*=\s*[\[\(]([^\])]*)[\]\)]")
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(hint: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--root …]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(hint) if not inner.startswith("--"))


def depth(env=None) -> int:
    """第几代探针子进程（0 = 人直接调）。>=1 即「探针在扫探针」，必须拒绝而不是再开一代。"""
    try:
        return int((os.environ if env is None else env).get(DEPTH_ENV) or 0)
    except ValueError:
        return 99


def arity_error(mode: str, extra: int) -> bool:
    """广告的调用形状就是参数契约（ADR-HSF-042/046）：上界读 `ARG_SPEC` 的 max，
    `advertised_positional()` 从文案推导的个数由 selftest 断言与 max 相等——结构与文案互相对账。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


def modes_of(src: str) -> list:
    out = []
    m = TUPLE_RE.search(src)
    if m:
        out += [x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip()]
    for c in CHOICES_RE.finditer(src):
        out += [x.strip().strip("'\"") for x in c.group(1).split(",") if x.strip()]
    return [x for x in out if x]


def probe(script: Path, mode: str) -> tuple:
    kid = dict(os.environ)
    kid[DEPTH_ENV] = str(depth(kid) + 1)
    plain = subprocess.run([sys.executable, str(script), mode], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", env=kid)
    extra = subprocess.run([sys.executable, str(script), mode, NOISE], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=kid)
    return plain.returncode, extra.returncode


def check(root: Path) -> tuple:
    scripts = sorted((root / "hsf-ias" / "scripts").glob("*.py"))
    bad = []
    rows = []
    for s in scripts:
        if s.name in SELF_NAMES:
            continue  # 自指即递归（本轮真实发生过）：本探针的参数纪律由 selftest 直接调 main() 断言
        for mode in [m for m in modes_of(s.read_text(encoding="utf-8", errors="replace")) if m in SAFE]:
            rc0, rc1 = probe(s, mode)
            silent = (rc0 == 0 and rc1 == 0)
            rows.append((s.name, mode, rc0, rc1, silent))
            if silent:
                bad.append("E_ARG_SILENT_IGNORE %s %s 裸跑 exit=0，多带 `%s` 仍 exit=0 —— 参数写错不会让 CI 变红"
                           % (s.name, mode, NOISE))
    if not scripts:
        bad.append("E_ARG_BLIND_SCRIPTS %s 下没读到任何 .py 门禁（根目录传错？）——扫不到工具的门禁不得报绿"
                   % (root / "hsf-ias" / "scripts"))
    elif not rows:
        bad.append("E_ARG_BLIND_MODES 读到 %d 个脚本却一个可核对模式都没解析出来（声明方式整体改了？）"
                   % len(scripts))
    stats = {"scripts": len(scripts), "cases": len(rows),
             "silent": sum(1 for r in rows if r[4])}
    return bad, stats


def sandbox(scripts) -> Path:
    root = Path(tempfile.mkdtemp())
    BOXES.append(root)
    d = root / "hsf-ias" / "scripts"
    d.mkdir(parents=True)
    for name, body in scripts.items():
        (d / name).write_text(body, encoding="utf-8")
    return root


STUB_STRICT = ("import sys\nUSAGE_MODES = (\"selftest\",)\n"
               "print('STUB PASS cases=1 violations=0')\n"
               "sys.exit(2 if len(sys.argv) > 2 else 0)\n")
STUB_LOOSE = ("import sys\nUSAGE_MODES = (\"selftest\",)\n"
              "print('STUB PASS cases=1 violations=0')\nsys.exit(0)\n")
STUB_ARGPARSE = ("import argparse, sys\np = argparse.ArgumentParser()\n"
                 "p.add_argument('mode', choices=['selftest'])\na = p.parse_args()\n"
                 "print('STUB PASS cases=1 violations=0')\nsys.exit(2 if len(sys.argv) > 2 else 0)\n")
STUB_NOMODES = "print('nothing advertised')\n"


def selftest() -> tuple:
    bad = []
    n = 0

    def run(label, want, scripts):
        nonlocal n
        n += 1
        found, _ = check(sandbox(scripts))
        if want and not any(want in b for b in found):
            bad.append("selftest %s：期望 %s，实得 %s" % (label, want, found or ["<无违规>"]))
        if not want and found:
            bad.append("selftest %s：期望无违规，实得 %s" % (label, found))

    run("基线：守卫在位的工具 → 绿", "", {"strict.py": STUB_STRICT})
    run("静默忽略垃圾参数 → 必红", "E_ARG_SILENT_IGNORE", {"loose.py": STUB_LOOSE})
    run("argparse 声明也纳入射程（且守卫在位）→ 绿", "", {"ap.py": STUB_ARGPARSE})
    run("scripts 目录为空 → 必红（哑探针不得报绿）", "E_ARG_BLIND_SCRIPTS", {})
    run("有脚本但没声明模式 → 必红（读面失效不是全对）", "E_ARG_BLIND_MODES", {"blank.py": STUB_NOMODES})
    run("混合仓库：一处静默即整体变红", "E_ARG_SILENT_IGNORE",
        {"strict.py": STUB_STRICT, "loose.py": STUB_LOOSE})

    n += 1
    real = Path(__file__).resolve().parents[2]
    _, st = check(real)
    if not st["scripts"] or not st["cases"]:
        bad.append("selftest：真实仓库 scripts 面或模式面为空 → 扫描面失效")
    n += 1
    if set(ARG_HINTS) != set(USAGE_MODES) or set(ARG_SPEC) != set(USAGE_MODES):
        bad.append("selftest：ARG_HINTS/ARG_SPEC 与 USAGE_MODES 不同源")
    n += 1
    for mode in USAGE_MODES:
        lo, hi = ARG_SPEC[mode]
        if hi != advertised_positional(ARG_HINTS.get(mode, "")) or lo > hi:
            bad.append("selftest 参数纪律：ARG_SPEC 与用法文案不同源：%s 广告位置参数 %d 个、界=%s"
                       % (mode, advertised_positional(ARG_HINTS.get(mode, "")), ARG_SPEC[mode]))
    if not (arity_error("selftest", 1) and not arity_error("selftest", 0)
            and not arity_error("check", 1) and arity_error("check", 2)):
        bad.append("selftest 参数纪律：arity 界与 `ARG_SPEC` 不同源")
    run("探针不扫自身：同名脚本即便静默忽略也不计入（仍有 strict.py 撑住扫描面）→ 绿", "",
        {"arg_probe.py": STUB_LOOSE, "strict.py": STUB_STRICT})
    n += 1
    kid = dict(os.environ)
    kid[DEPTH_ENV] = "1"
    buf2 = io.StringIO()
    saved = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update(kid)
        with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(buf2):
            rc_reentry = main([sys.argv[0], "selftest"])
    finally:
        os.environ.clear()
        os.environ.update(saved)
    if rc_reentry != 3:
        bad.append("selftest 再入守卫：探针派生的子进程实跑 exit=%s，应为 3（拒绝再开一代）" % rc_reentry)
    n += 1
    if not all(m in SAFE for m in ("selftest", "clitest", "fingerprint")):
        bad.append("selftest：SAFE 集合被改写，探针可能开始触碰真实输入")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc_extra = main([sys.argv[0], "selftest", NOISE])
        rc_bogus = main([sys.argv[0], "frobnicate-mode"])
    n += 1
    if rc_extra != 2:
        bad.append("selftest 参数纪律：`selftest %s` 实跑 exit=%s，应为 2" % (NOISE, rc_extra))
    n += 1
    if rc_bogus != 2:
        bad.append("selftest 参数纪律：未广告模式实跑 exit=%s，应为 2" % rc_bogus)
    release()
    return bad, n, st["scripts"], st["cases"]


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv
    mode = argv[1] if len(argv) > 1 else "check"
    if mode in ("-h", "--help"):
        print(USAGE)
        return 0
    if depth() >= 1:
        print("ARG-DISCIPLINE REFUSED %s 由探针自身派生（%s=%s）——拒绝再开一代子进程"
              % (mode, DEPTH_ENV, depth()), file=sys.stderr)
        return 3
    if mode in ARG_HINTS and arity_error(mode, len(argv) - 2):
        print(USAGE + "  ← `%s` 的参数个数与广告不符（被忽略的参数就是假绿通道）" % mode, file=sys.stderr)
        return 2
    if mode == "selftest":
        bad, cases, scripts, probes = selftest()
        print("ARG-DISCIPLINE %s cases=%d scripts=%d probes=%d violations=%d"
              % ("FAIL" if bad else "PASS", cases, scripts, probes, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    if mode == "check":
        root = Path(argv[2]) if len(argv) > 2 else Path(__file__).resolve().parents[2]
        bad, st = check(root)
        print("ARG-DISCIPLINE %s scripts=%d cases=%d silent_ignore=%d violations=%d"
              % ("FAIL" if bad else "OK", st["scripts"], st["cases"], st["silent"], len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
