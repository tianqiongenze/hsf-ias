#!/usr/bin/env python3
r"""shell 入口参数纪律：破坏性脚本必须在**触达副作用工具之前**拒绝它没广告的参数（离线沙箱，不碰真集群）。

G-21 的 shell 半边（第十五轮 ADR-HSF-042 只把纪律推给了 Python 侧；`docs/25` §17.19.5 记为"剩余半边"）。
本轮取证发现的不是"文案不一致"，而是**安全入口**：`hsf-ias/scripts/deploy.sh`、`build.sh`、
`gen-secrets.sh`、`init-ts.sh`、`smoke-import.sh`、`seed_sim.sh` 全部**不读 `$1`/`$#`**——
`bash scripts/deploy.sh --dry-run` 与 `bash scripts/deploy.sh` 是同一件事：真的 `kubectl apply` 全量清单、
真的滚动更新；`gen-secrets.sh --rotate` 同理会真的往真值文件里写新口令。Python 侧那套"多带一个参数即红"
的纪律在这些入口上完全没生效，因为这里没有"模式"可核对，只有"根本没看参数"。

执行方式（关键约束）：脚本一律**复制进临时沙箱**再跑，`cd "$(dirname $0)/.."` 因此落在沙箱里，
真值文件/构建产物不会写进工作树；`kubectl/docker/helm/curl/openssl/psql/...` 由 PATH 前置的替身接管，
替身把调用记到沙箱内的日志并以 44 退出。所以「绿」的含义是：*在假工具面前也没往前走一步*。

规则（每条都有夹具断言，且由反证副本证明非空转）：
- `E_SH_UNGUARDED_SIDE_EFFECT`：带垃圾参数运行时替身**被调用过**——这条不是风格问题，它意味着
  "打错一个旗标 = 变更已经发出"。
- `E_SH_SILENT_IGNORE`：垃圾参数被完全吸收（exit=0，或与不带参数时的退出码＋替身序列逐字相同）。
- `E_SH_SHORT_ARG_ACCEPTED`：脚本自己用了 `${1}` 却没写 `$#` 守卫，少给参数仍继续。
- `E_SH_PROBE_TIMEOUT`：探测超时（假工具下都卡住，等于无人值守时会挂住发布窗口）。
- `E_SH_BLIND_SCRIPTS`：`hsf-ias/scripts/*.sh` 一个都没读到（根目录传错）。
- `E_SH_BLIND_TOOLS`：读到了脚本却没有任何一个引用被替身的工具——替身面为空，安全结论无从证明。
- `E_SH_NO_SHELL`：本机连一个能跑 `printf ok` 的 POSIX 壳都没有（Windows 上裸 `bash` 会解析到 WSL 桥接壳，
  带着 rancher-desktop 的发行版报错 rc=1 退出）。探测跑不起来时**不得**把 0 违规当成通过。

另有一个只做计数不判红的观察值 `same_shape=N`：带垃圾参数与不带参数时退出码＋替身序列逐字相同且非 0。
这类脚本通常只是"在别处失败得早"，本身不算违规；数字涨上去说明"拒收"越来越像是巧合而非守卫，需要人工看。

分工：`ci.sh <段名>` 的发布面由 `doc_surface.py` 守（ADR-HSF-038），本门禁不重复核对它的 case 标签，
只核对所有脚本（含 `ci.sh`）的**多余参数纪律**。

用法: shell_surface.py [check [仓库根]] | [selftest] | [--help]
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
import time
from pathlib import Path

USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [仓库根]", "selftest": ""}
# 第十九轮（G-21 第二批，ADR-HSF-046）：参数界从方括号文案迁到结构化 ARG_SPEC，两处互相对账。
ARG_SPEC = {"check": (0, 1), "selftest": (0, 0)}
USAGE = "用法: shell_surface.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--root …]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))
REL_SCRIPTS = "hsf-ias/scripts"
BOGUS = "--__HSF_PROBE_BOGUS__"
PROBE_TIMEOUT = 25
STUB_EXIT = 44
SIDE_EFFECT_TOOLS = ("kubectl", "docker", "helm", "nerdctl", "podman", "mosquitto_passwd",
                     "openssl", "psql", "mysql", "curl", "wget", "rsync", "scp",
                     "systemctl", "trivy", "cosign", "skopeo")
TOOL_WORD = re.compile(r"(?<![\w/.-])(%s)\b" % "|".join(SIDE_EFFECT_TOOLS))
DECLARED_ARG = re.compile(r"\$\{1[:\-}]|\$1(?!\w)")
GUARD_RE = re.compile(r'"\$#"\s*-?[nltg][et]\b|\$\#\s*-?[nltg][et]\b|\[\[\s+\$\#\s*-?[nltg][et]\b')


def arity_error(mode: str, extra: int) -> bool:
    """广告的调用形状即参数契约（ADR-HSF-042/046）：上界读 `ARG_SPEC` 的 max，
    `advertised_positional()` 从文案推导的个数由 selftest 断言与 max 相等——结构与文案互相对账。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


def classify(text: str) -> dict:
    return {"tools": sorted({m.group(1) for m in TOOL_WORD.finditer(text)}),
            "declared_arg": bool(DECLARED_ARG.search(text)),
            "has_guard": bool(GUARD_RE.search(text))}


def build_box(scripts: dict) -> Path:
    """只放脚本副本与替身工具的临时树；调用方负责删除。"""
    box = Path(tempfile.mkdtemp(prefix="hsf-shellbox-"))
    bin_dir = box / "bin"
    bin_dir.mkdir()
    dst = box / REL_SCRIPTS
    dst.mkdir(parents=True)
    for name, body in scripts.items():
        p = dst / name
        p.write_text(body, encoding="utf-8")
        p.chmod(0o755)
    for tool in SIDE_EFFECT_TOOLS:
        stub = bin_dir / tool
        stub.write_text('#!/usr/bin/env bash\nprintf "%%s|%%s\\n" "%s" "$*" >> "$HSF_HITLOG"\nexit %d\n'
                        % (tool, STUB_EXIT), encoding="utf-8", newline="\n")
        stub.chmod(0o755)
    return box


def resolve_bash() -> str:
    """本机上有多个叫 `bash` 的东西：Windows 的 WSL 桥接壳会带着 rancher-desktop 的发行版报错 rc=1 退出。
    跑一次 `exit 0` 才算找到壳——否则整轮探测会把「壳起不来」误读成「脚本拒收了参数」。"""
    cands = [os.environ.get("HSF_BASH"), shutil.which("bash"),
             r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe",
             "/bin/bash"]
    for c in cands:
        if not c or not Path(c).exists():
            continue
        try:
            p = subprocess.run([c, "-c", "printf ok"], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if p.returncode == 0 and (p.stdout or "").strip() == "ok":
            return c
    return ""


def run_probe(box: Path, script: Path, args: list, timeout: float, shell: str) -> tuple:
    env = dict(os.environ)
    env["PATH"] = str(box / "bin") + os.pathsep + env.get("PATH", "")
    env["HSF_HITLOG"] = str(box / "hits.log")
    env["HSF_PROBE"] = "1"
    if not shell:
        return 127, []
    try:
        p = subprocess.run([shell, str(script)] + args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, timeout=timeout, cwd=str(box))
        rc = p.returncode
    except subprocess.TimeoutExpired:
        rc = 124
    log = Path(env["HSF_HITLOG"])
    hits = [ln.strip() for ln in log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()] \
        if log.exists() else []
    if log.exists():
        log.unlink()
    return rc, hits


def lint_script(box: Path, script: Path, timeout: float, shell: str) -> tuple:
    info = classify(script.read_text(encoding="utf-8", errors="replace"))
    bad = []
    rc0, hits0 = run_probe(box, script, [], timeout, shell)
    rc1, hits1 = run_probe(box, script, [BOGUS], timeout, shell)
    if rc1 == 124:
        bad.append("E_SH_PROBE_TIMEOUT %s 带垃圾参数时超时（无人值守会挂住发布窗口）" % script.name)
    elif hits1:
        bad.append("E_SH_UNGUARDED_SIDE_EFFECT %s 带 `%s` 仍调用了副作用工具 %s（打错一个旗标＝变更已发出）"
                   % (script.name, BOGUS, ",".join(h.split("|")[0] for h in hits1[:3])))
    elif rc1 == 0:
        bad.append("E_SH_SILENT_IGNORE %s 带 `%s` 却 exit=0——被忽略的参数就是假绿通道" % (script.name, BOGUS))
    same_shape = (rc1 == rc0 and hits1 == hits0 and rc1 != 0)
    if not info["declared_arg"] or info["has_guard"]:
        return bad, info, same_shape
    rc2, hits2 = run_probe(box, script, ["PLACEHOLDER_ONLY_ONE"], timeout, shell)
    if rc2 == 124:
        pass
    elif rc2 == 0 or hits2:
        bad.append("E_SH_SHORT_ARG_ACCEPTED %s 用 `${1}` 却无 `$#` 守卫，少给参数仍继续（exit=%s tools=%s）"
                   % (script.name, rc2, ",".join(h.split("|")[0] for h in hits2[:3]) or "-"))
    return bad, info, same_shape


def check(root: Path, timeout: float = PROBE_TIMEOUT, force_shell=None) -> tuple:
    src_dir = Path(root) / REL_SCRIPTS
    sources = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in sorted(src_dir.glob("*.sh"))}
    if not sources:
        return (["E_SH_BLIND_SCRIPTS %s 下一个 .sh 都没读到（根目录传错？）——扫不到脚本的 0 违规不是通过" % src_dir],
                {"scripts": 0, "tool_refs": 0, "violations": 1})
    box = build_box(sources)
    bad = []
    tool_refs = 0
    same_shape_n = 0
    shell = resolve_bash() if force_shell is None else force_shell
    if not shell:
        shutil.rmtree(box, ignore_errors=True)
        return (["E_SH_NO_SHELL 找不到可用的 POSIX 壳（试过 HSF_BASH/which(bash)/Git bash）——"
                 "探测跑不起来时不得把 0 违规当成通过"],
                {"scripts": len(sources), "tool_refs": 0, "same_shape": 0, "violations": 1, "bash": ""})
    try:
        for name in sources:
            extra, info, same = lint_script(box, box / REL_SCRIPTS / name, timeout, shell)
            bad.extend(extra)
            tool_refs += len(info["tools"])
            same_shape_n += 1 if same else 0
    finally:
        shutil.rmtree(box, ignore_errors=True)
    if not tool_refs:
        bad.append("E_SH_BLIND_TOOLS 读了 %d 个脚本却没有一个引用被替身的副作用工具——替身面为空，安全结论无从证明"
                   % len(sources))
    return bad, {"scripts": len(sources), "tool_refs": tool_refs, "same_shape": same_shape_n,
                 "violations": len(bad), "bash": shell}


GUARDED = '#!/usr/bin/env bash\nset -euo pipefail\nif [ "$#" -gt 0 ]; then echo "用法: guarded.sh"; exit 2; fi\nkubectl apply -f k8s/x.yaml\n'
NOARG_SILENT = "#!/usr/bin/env bash\nset -e\nkubectl apply -f k8s/x.yaml\n"
EATS_ARG = '#!/usr/bin/env bash\nif [ "$#" -gt 0 ]; then shift; fi\ncat /etc/hostname >/dev/null 2>&1 || true\necho done\nexit 0\n'
REQ_WITH_GUARD = '#!/usr/bin/env bash\nset -euo pipefail\nif [ "$#" -lt 2 ]; then echo "用法: dep.sh <a> <b>"; exit 2; fi\nmosquitto_passwd -b "$1" "$2"\n'
REQ_NO_GUARD = '#!/usr/bin/env bash\nset -euo pipefail\nmosquitto_passwd -b "${1:-}" "${2:-}"\n'
HANG = "#!/usr/bin/env bash\nsleep 5\n"
CLEAN = '#!/usr/bin/env bash\necho "只是本地打印，不碰任何外部工具"\n'


def selftest() -> tuple:
    bad = []
    n = 0

    def run(label, want, scripts, timeout=PROBE_TIMEOUT):
        nonlocal n
        n += 1
        found, _ = check(_fixture_root(scripts), timeout=timeout)
        if want and not any(want in b for b in found):
            bad.append("selftest %s：期望 %s，实得 %s" % (label, want, found or ["<无违规>"]))
        if not want and found:
            bad.append("selftest %s：期望无违规，实得 %s" % (label, found))

    run("基线：带 `$#` 守卫的破坏性脚本 → 绿", "", {"guarded.sh": GUARDED})
    run("完全不看参数的 kubectl 脚本 → 必红（触达副作用工具）", "E_SH_UNGUARDED_SIDE_EFFECT",
        {"naive.sh": NOARG_SILENT})
    run("把垃圾参数吃掉后照常跑 → 必红", "E_SH_SILENT_IGNORE", {"eat.sh": EATS_ARG})
    run("声明必填参数且有 `$#` 守卫 → 绿", "", {"dep.sh": REQ_WITH_GUARD})
    run("用 `${1}` 却没有守卫，少给照跑 → 必红", "E_SH_SHORT_ARG_ACCEPTED", {"dep.sh": REQ_NO_GUARD})
    run("探测超时 → 必红", "E_SH_PROBE_TIMEOUT", {"hang.sh": HANG}, timeout=1)
    run("无副作用工具的纯本地脚本 → 必红（替身面为空即结论为空）", "E_SH_BLIND_TOOLS", {"clean.sh": CLEAN})
    run("scripts 目录为空 → 必红（哑门禁不得报绿）", "E_SH_BLIND_SCRIPTS", {})
    n += 1
    found, _ = check(_fixture_root({"naive.sh": NOARG_SILENT}), force_shell="")
    if "E_SH_NO_SHELL" not in " ".join(found):
        bad.append("selftest 无可用壳 → 必红：期望 E_SH_NO_SHELL，实得 %s" % (found or ["<无违规>"]))

    n += 1
    real = Path(__file__).resolve().parents[2]
    _, st = check(real)
    if not st["scripts"] or not st["tool_refs"]:
        bad.append("selftest：真实仓库 shell 面为空 → 扫描面失效")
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
        rc_extra = main([sys.argv[0], "selftest", BOGUS])
        rc_bogus = main([sys.argv[0], "frobnicate-mode"])
    n += 1
    if rc_extra != 2:
        bad.append("selftest 参数纪律：`selftest %s` 实跑 exit=%s，应为 2" % (BOGUS, rc_extra))
    n += 1
    if rc_bogus != 2:
        bad.append("selftest 参数纪律：未广告模式实跑 exit=%s，应为 2" % rc_bogus)
    return bad, n, st["scripts"], st["tool_refs"]


def _fixture_root(scripts: dict) -> Path:
    root = Path(tempfile.mkdtemp(prefix="hsf-shellfix-"))
    dst = root / REL_SCRIPTS
    dst.mkdir(parents=True)
    for name, body in scripts.items():
        (dst / name).write_text(body, encoding="utf-8")
    return root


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
        bad, cases, scripts, tools = selftest()
        print("SHELL-SURFACE %s cases=%d scripts=%d tool_refs=%d violations=%d"
              % ("FAIL" if bad else "PASS", cases, scripts, tools, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    if mode == "check":
        root = Path(argv[2]) if len(argv) > 2 else Path(__file__).resolve().parents[2]
        t0 = time.time()
        bad, st = check(root)
        print("SHELL-SURFACE %s scripts=%d tool_refs=%d bash=%s same_shape=%d probe_s=%.1f violations=%d"
              % ("FAIL" if bad else "OK", st["scripts"], st["tool_refs"],
                 Path(st.get("bash") or "-").name, st.get("same_shape", 0), time.time() - t0, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
