#!/usr/bin/env python3
r"""门禁环境自证：跑门禁的解释器是否就是那份被锁定的依赖所在的解释器（纯离线只读，不安装、不联网、不写文件）。

第十六轮的直接起因是**同型事故第三次复发**：
- `docs/25` §16 记录「`ci.sh all` 在 common 收集阶段因缺 PyJWT 停止」；
- `docs/25` §17.2 把它**作废**，理由是「PyJWT 2.10.1 在 `.venv-hsf` 中，失败源于误用系统解释器」；
- 第十六轮复跑（`hsf-ias/logs/ci_r16_all.txt`）同一形状再次出现：`bash scripts/ci.sh all` 不显式指定解释器时
  落到 `C:\Python314\python.exe`，land 服务在 pytest collection 阶段抛
  `MissingArgumentsAnnotationsError: Missing annotation for argument "info" in field "land_parcels"`，
  而带 venv 的那次（`hsf-ias/logs/ci_r16_final.txt`）**exit=0**。

关键在于：这台机器的系统解释器**什么包都不缺**——`strawberry-graphql 0.327.7 / pydantic 2.13.4 /
pytest 9.0.3`，全部能 import；偏离的只是 `requirements-base.txt` 里锁定的
`strawberry-graphql==0.254.1 / pydantic==2.10.6 / pytest==8.*`。所以「依赖能不能 import」这种体检
根本抓不到它，只有**拿锁文件逐条比版本**才抓得到。也就是说门禁的结论取决于 PATH 上先撞到哪个
python——这与 ADR-HSF-040（空扫描面不得报绿）、ADR-HSF-042（被忽略的参数即假绿通道）是同一类缺陷：
门禁的前提没有被自证，绿灯就不等于「按被锁定的环境跑过」。

判定（blocking 全部 exit=1）：
- `E_ENV_NO_LOCK`：整棵树读到 0 条锁定依赖行（仓库根传错？锁文件搬家？）——扫不到锁的 0 违规不是通过。
- `E_ENV_SPEC_UNSUPPORTED`：锁文件里出现 `==` 之外的写法（`>=`、裸包名、区间），本工具无法核对，
  宁可红也不静默跳过（`requirements-base.txt` 卷首写明是「锁定依赖」，且 `supply_chain.py` 已把
  未锁版本判 FAIL，两处同一口径）。
- `E_ENV_MISSING`：锁定包在当前解释器里不存在。
- `E_ENV_PIN_MISMATCH`：存在但版本落在锁定的 `==X` / `==X.*` 之外——本轮真实复发的正是这一条。
- `E_ENV_SHADOWED`：调用方没显式选择解释器（`CI_ENV_SOURCE` 缺省为 `path-default`）却存在项目 venv，
  即「结论由 PATH 决定」。`ci.sh` 会显式声明它是按 `PYTHON` 还是按项目 venv 选的，所以正常 CI 不会命中。
- `E_ENV_BLIND_VERSIONS`：解释器一个已安装分发包都枚举不到（元数据面失效，与 BLIND_* 同口径）。

版本比较不实现 PEP 440：`==X` 取字面相等，`==X.*` 取 `X.` 前缀相等。够用且可解释——锁文件本身就是
字面锁定，任何想用区间表达式的改动都该同时改这里的规则，而不是让门禁猜。

用法: ci_env.py [check [仓库根]] | [selftest] | [--help]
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
USAGE = "用法: ci_env.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--root …]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))


def arity_error(mode: str, extra: int) -> bool:
    """广告的调用形状就是参数契约（ADR-HSF-042/046）：上界读 `ARG_SPEC` 的 max，
    `advertised_positional()` 从文案推导的个数由 selftest 断言与 max 相等——结构与文案互相对账。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


REL_IAS = "hsf-ias"
BASE_REQ = "requirements-base.txt"
SERVICE_REQ = "services/*/requirements.txt"
VENV_NAMES = (".venv-hsf", ".venv")
SPEC_RE = re.compile(r"^([A-Za-z0-9_.\-]+)\s*(\[[^\]]*\])?\s*==\s*([0-9][0-9A-Za-z_.*]*)$")
INCLUDE_RE = re.compile(r"^(?:-r|--requirement(?:=|\s+))\s*(\S+)")


def canon(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_lines(root: Path) -> list:
    """实读锁文件并就地展开 `-r` 包含，返回 [{file, spec, name, want, bad_spec}]。

    包含链必须展开：`services/iam/requirements.txt` 只有一行 `-r ../../requirements-base.txt`，
    不展开就等于把 9 个服务里 4 个的依赖面读成 0 条。
    """
    out = []
    seeds = [root / REL_IAS / BASE_REQ] + sorted((root / REL_IAS).glob(SERVICE_REQ))
    for seed in seeds:
        stack = [(seed, ())]
        while stack:
            f, chain = stack.pop()
            if not f.is_file() or f in chain:
                continue
            for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
                s = raw.split("#")[0].strip()
                if not s:
                    continue
                inc = INCLUDE_RE.match(s)
                if inc:
                    stack.append(((f.parent / inc.group(1)).resolve(), chain + (f,)))
                    continue
                m = SPEC_RE.match(s)
                out.append({"file": "%s/%s" % (f.parent.name, f.name), "spec": s,
                            "name": canon(m.group(1)) if m else "",
                            "want": (m.group(3) if m else ""), "bad_spec": (m is None)})
    return out


def real_versions() -> dict:
    try:
        from importlib.metadata import distributions
    except Exception:
        return {}
    out = {}
    for d in distributions():
        n = d.metadata["Name"]
        if n:
            out[canon(n)] = d.version
    return out


def satisfies(installed: str, want: str) -> bool:
    if want.endswith(".*"):
        return installed == want[:-2] or installed.startswith(want[:-1])
    return installed == want


def same_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))
    except OSError:
        return os.path.normcase(str(a)) == os.path.normcase(str(b))


def venv_candidates(root: Path, env: dict) -> list:
    out = []
    ve = (env.get("VIRTUAL_ENV") or "").strip()
    if ve:
        out.append(Path(ve))
    out.append(root / VENV_NAMES[0])
    out.append(root / VENV_NAMES[1])
    out.append(root.parent / VENV_NAMES[0])
    uniq, seen = [], set()
    for c in out:
        exe = python_in(c)
        if exe and str(exe) not in seen:
            seen.add(str(exe))
            uniq.append(exe)
    return uniq


def python_in(venv: Path):
    for rel in (("Scripts", "python.exe"), ("bin", "python"), ("Scripts", "python"), ("bin", "python.exe")):
        p = venv.joinpath(*rel)
        if p.exists():
            return p
    return None


def describe(exe: str, pyver: str, source: str, venvs: list) -> str:
    return ("ENV interpreter=%s python=%s chosen_by=%s project_venvs=%s"
            % (exe, pyver, source, ",".join(str(v) for v in venvs) or "none"))


def check(root: Path, env=None, versions=None, exe=None, pyver=None) -> tuple:
    env = dict(os.environ) if env is None else env
    versions = real_versions() if versions is None else versions
    exe = sys.executable if exe is None else exe
    pyver = ("%d.%d.%d" % sys.version_info[:3]) if pyver is None else pyver
    root = Path(root).resolve()
    source = env.get("CI_ENV_SOURCE", "path-default")
    venvs = venv_candidates(root, env)
    lines = lock_lines(root)
    bad = []
    unique = {}

    for e in lines:
        if e["bad_spec"]:
            bad.append("E_ENV_SPEC_UNSUPPORTED %s 锁行 %r 不是 `包==版本` 形态，本门禁无法核对"
                       % (e["file"], e["spec"]))
            continue
        unique.setdefault((e["name"], e["want"]), e["file"])
    for (name, want), srcfile in sorted(unique.items()):
        have = versions.get(name)
        if have is None:
            bad.append("E_ENV_MISSING %s==%s 在解释器 %s 里未安装（锁定来源 %s）"
                       % (name, want, exe, srcfile))
        elif not satisfies(have, want):
            bad.append("E_ENV_PIN_MISMATCH %s 锁定 ==%s，当前解释器是 %s（%s）——能 import 不等于按锁跑的"
                       % (name, want, have, exe))

    if not lines:
        bad.append("E_ENV_NO_LOCK %s 下读到 0 条锁定依赖行（仓库根传错？锁文件改名？）——扫不到锁的门禁不得报绿"
                   % (root / REL_IAS))
    elif not unique and not bad:
        bad.append("E_ENV_NO_LOCK %s 锁文件里没有任何可核对的 `==` 行" % (root / REL_IAS))
    if lines and not versions:
        bad.append("E_ENV_BLIND_VERSIONS 解释器 %s 枚举不到任何已安装分发包，版本核对是在拿空表比" % exe)
    if source == "path-default" and venvs and not any(same_path(v, exe) for v in venvs):
        bad.append("E_ENV_SHADOWED 未显式选择解释器（CI_ENV_SOURCE=path-default）而项目 venv 另有其人：%s"
                   " ——门禁结论将由 PATH 决定，请 `PYTHON=%s bash scripts/ci.sh all`"
                   % (", ".join(str(v) for v in venvs), venvs[0]))

    stats = {"specs": len(lines), "unique": len(unique), "source": source,
             "interpreter": exe, "python": pyver, "venvs": len(venvs), "lock_files": len({e["file"] for e in lines})}
    return bad, stats


def sandbox(base_lines, service_lines=None, with_venv=False) -> Path:
    """临时目录里搭一棵合成仓库（hsf-ias 锁文件 + services/*  + 可选 .venv-hsf），返回仓库根。"""
    root = Path(tempfile.mkdtemp())
    BOXES.append(root)
    ias = root / REL_IAS
    (ias / "services" / "demo").mkdir(parents=True)
    (ias / BASE_REQ).write_text("\n".join(base_lines) + "\n", encoding="utf-8")
    for name, body in (service_lines or {}).items():
        (ias / "services" / name / "requirements.txt").write_text("\n".join(body) + "\n", encoding="utf-8")
    if with_venv:
        python_in_ = (root / VENV_NAMES[0] / "Scripts")
        python_in_.mkdir(parents=True)
        (python_in_ / "python.exe").write_text("", encoding="utf-8")
    return root


def selftest() -> tuple:
    bad = []
    n = 0
    OKV = {"strawberry-graphql": "0.254.1", "pydantic": "2.10.6", "pytest": "8.4.2", "pyjwt": "2.10.1"}

    def run(label, want, base, versions=None, services=None, env=None, with_venv=False, root=None):
        nonlocal n
        n += 1
        r = root or sandbox(base, services, with_venv)
        found, _ = check(r, env=env if env is not None else {"CI_ENV_SOURCE": "PYTHON-env"},
                         versions=versions if versions is not None else OKV,
                         exe="/usr/bin/fakepython", pyver="3.13.0")
        if want and not any(want in b for b in found):
            bad.append("selftest %s：期望 %s，实得 %s" % (label, want, found or ["<无违规>"]))
        if not want and found:
            bad.append("selftest %s：期望无违规，实得 %s" % (label, found))

    run("基线：锁文件与解释器版本一致 → 绿", "", ["strawberry-graphql==0.254.1", "pydantic==2.10.6"])
    run("`==X.*` 前缀命中 → 绿", "", ["pytest==8.*"], dict(OKV, **{"pytest": "8.4.2"}))
    run("`==X.*` 前缀不符 → 必红", "E_ENV_PIN_MISMATCH", ["pytest==8.*"], dict(OKV, **{"pytest": "9.0.3"}))
    run("字面版本不符 → 必红（第十六轮复发的正是这条）", "E_ENV_PIN_MISMATCH",
        ["strawberry-graphql==0.254.1"], dict(OKV, **{"strawberry-graphql": "0.327.7"}))
    run("锁定包未安装 → 必红", "E_ENV_MISSING", ["graphql-core==3.2.5"],
        {k: v for k, v in OKV.items() if k != "graphql-core"})
    run("`-r` 包含必须展开 → 必红", "E_ENV_PIN_MISMATCH",
        ["strawberry-graphql==0.254.1"], {"strawberry-graphql": "0.327.7"},
        services={"demo": ["-r ../../%s" % BASE_REQ]})
    run("非 `==` 写法 → 必红（不得静默跳过）", "E_ENV_SPEC_UNSUPPORTED", ["uvicorn>=0.34"], OKV)
    run("锁文件为空 → 必红（扫不到锁不得报绿）", "E_ENV_NO_LOCK", [], OKV)
    run("枚举不到分发包 → 必红（空版本表即哑门禁）", "E_ENV_BLIND_VERSIONS",
        ["strawberry-graphql==0.254.1"], {}, )
    run("PATH 决定结论 → 必红（存在项目 venv 却未显式选择）", "E_ENV_SHADOWED",
        ["strawberry-graphql==0.254.1"], OKV, env={}, with_venv=True)
    run("ci.sh 声明按项目 venv 选择 → 绿", "", ["strawberry-graphql==0.254.1"], OKV,
        env={"CI_ENV_SOURCE": "project-venv"}, with_venv=True)

    n += 1
    real_root = Path(__file__).resolve().parents[2]
    if not lock_lines(real_root):
        bad.append("selftest：真实仓库锁面为空 → 读取面失效")
    n += 1
    if not real_versions():
        bad.append("selftest：当前解释器枚举不到分发包 → 核对面失效")
    n += 1
    real_bad, _ = check(real_root)
    if real_bad:
        bad.append("selftest：当前解释器未满足被锁定的依赖（见 %s）——本轮门禁自身先红"
                   % "; ".join(real_bad[:2]))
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
        bad.append("selftest 参数纪律：`selftest DUMMY_VALUE` 实跑 exit=%s，应为 2" % rc_extra)
    n += 1
    if rc_bogus != 2:
        bad.append("selftest 参数纪律：未广告模式实跑 exit=%s，应为 2" % rc_bogus)
    n += 1
    if satisfies("2.13.4", "2.10.*") or not satisfies("2.10.6", "2.10.*") or not satisfies("2.10", "2.10.*"):
        bad.append("selftest：`==X.*` 前缀语义与规则不符（不得把 2.13.4 读成 2.10.*）")
    release()
    return bad, n, len(OKV)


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
        bad, cases, _ = selftest()
        print("CI-ENV %s cases=%d violations=%d" % ("FAIL" if bad else "PASS", cases, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    if mode == "check":
        root = Path(argv[2]) if len(argv) > 2 else Path(__file__).resolve().parents[2]
        bad, st = check(root)
        print(describe(st["interpreter"], st["python"], st["source"],
                      [str(v) for v in venv_candidates(Path(root).resolve(), dict(os.environ))]))
        print("CI-ENV %s lock_files=%d specs=%d unique=%d violations=%d"
              % ("FAIL" if bad else "OK", st["lock_files"], st["specs"], st["unique"], len(bad)))
        for b in bad:
            print("  " + b)
        if bad:
            print("  处置：按锁文件重建隔离环境（pip install -r %s/%s），不要放宽锁或跳过本门禁"
                  % (root / REL_IAS, BASE_REQ))
        return 1 if bad else 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
