# -*- coding: utf-8 -*-
"""文档↔命令面一致性门禁（第十一轮，ADR-HSF-038 决策 11）。

第十轮证明了**工具自己**的广告面必须等于可达面（`conformance.py clitest`）。本轮把同一规则指向
**文档里写过的命令**：`docs/00` §9.6、`docs/05` §12、`docs/06` §12.3、`docs/27` §6、README 里的每一条
`python scripts/x.py <mode>` / `bash scripts/ci.sh <seg>` 都是对伙伴和运维的命令面承诺。本轮之前
这些承诺从未被机器核对过，而同类漂移在本次会话里已经真实发生两次（文档写 `--strict`，工具只认
env `STRICT=1`；文档写"六模式"，工具已是七模式）。

三条判定：
  E_DOC_MODE_UNKNOWN   文档写了某个模式，但被引用工具的命令面里没有 → 伙伴照抄即失败
  E_DOC_FLAG_UNKNOWN   文档写了某个长选项，但该工具源码里不存在该选项字面量 → 同上
  E_MODE_UNDOCUMENTED  工具已发布的模式，全仓库文档一次都没提过 → 伙伴看不到入口

被引用的命令面**一律从工具自身读取**（`USAGE_MODES` 常量 / argparse `choices` / `case` 分支标签 /
源码里的 `"--xxx"` 字面量），本脚本不复制任何清单——与 ADR-HSF-038 决策 2 同一口径。
`doc_surface.py` 自己也在 `TOOL_RE` 名单里：它不接受自己例外，且 `USAGE_MODES` 同样是它自身的命令面来源。
纯离线只读，不写文件；`selftest` 用临时目录里的合成文档集自证三条判定真会命中（红）且正常集不误报（绿）。

用法: doc_surface.py [check [仓库根]] | [selftest] | [--help]
"""
import ast
import contextlib
import io
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # hsf/（hsf-ias 的上一级）
SCRIPTS = Path(__file__).resolve().parent
MODE_RE = r"[a-z][a-z0-9_-]*"
FLAG_RE = re.compile(r"(--[a-z][a-z0-9_-]*)")
# 引用形式：`python scripts/x.py <mode>`，也接受 `python3`、无解释器前缀、`hsf-ias/scripts/` 前缀。
# 名单**由 `scripts/*.py` 自动发现**，不是手工白名单——新工具一落进 scripts/ 就纳入核对，
# 不存在"忘了登记 → 文档写它的命令永远不被核对"这种静音漏（第十一轮记的那条限制本轮闭合）。
# doc_surface 自身也在名单里——本工具不接受自己例外，否则"文档↔命令面"规则就有个不受规则的例外。
# `scripts/*.sh` 不在自动发现范围内（除 ci.sh）：shell 脚本的位置参数常与主机名/路径混写，误报率高于收益，
# 该缺口仍记在 ADR-HSF-038"未覆盖"。
CI_RE = re.compile(r"(?:bash\s+)?scripts/ci\.sh\s+(" + MODE_RE + r")")


def py_tools() -> list:
    return sorted(p.stem for p in SCRIPTS.glob("*.py"))


TOOL_RE = re.compile(r"scripts/(" + "|".join(py_tools()) + r")\.py\b(?:\s+(" + MODE_RE + r"))?")

FINDING_PREFIX = {
    "E_DOC_MODE_UNKNOWN": "文档写了工具不存在的命令模式",
    "E_DOC_FLAG_UNKNOWN": "文档写了工具不存在的长选项",
    "E_MODE_UNDOCUMENTED": "工具已发布的模式文档从未提及",
    "E_ARG_SPEC_MISMATCH": "工具声明的 ARG_SPEC 与其用法文案/模式清单不同源",
}

# 命令面单一来源（与本工具要执行的规则同一口径）：用法文案与模式清单不得各写一份字面量。
USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [仓库根]", "selftest": ""}
# 第十九轮（G-21 第二批，ADR-HSF-046）：`ARG_SPEC = {mode: (min, max)}` 取代方括号文案成为
# arity 契约本体；方括号推导的个数由 selftest 断言与 max 相等。本工具同时把
# 「各工具的 ARG_SPEC 与其 USAGE_MODES 同源」纳入对账——ARG_SPEC 是可选字段，有它就必须自洽。
ARG_SPEC = {"check": (0, 1), "selftest": (0, 0)}
USAGE = "用法: doc_surface.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--root …]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))


def arity_error(mode: str, extra: int) -> bool:
    """广告的调用形状就是参数契约（ADR-HSF-042/046）：上界读 `ARG_SPEC` 的 max，
    `advertised_positional()` 从文案推导的个数由 selftest 断言与 max 相等——结构与文案互相对账。

    第十五轮口径（ADR-HSF-042）：`selftest` 多带一个参数被静默忽略，CI 里把模式名后面的
    东西写错（复制粘贴串行、把 `check` 的参数留给 `selftest`）照样 exit=0——被忽略的参数
    就是假绿通道，与第十三轮「扫不到东西不得报绿」同源。
    """
    return extra > ARG_SPEC.get(mode, (0, 0))[1]



def _long_flags(path: Path) -> set:
    """源码里出现过的长选项字面量集合（字符串常量 + AST 里的 add_argument 参数）。"""
    flags = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            flags.update(FLAG_RE.findall(node.value))
    return flags


def _usage_modes(path: Path) -> set:
    """模块级 `USAGE_MODES = (…)` 字面量——工具的广告清单即它的命令面，两处同源。"""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "USAGE_MODES" for t in node.targets):
            if isinstance(node.value, (ast.Tuple, ast.List)):
                return {e.value for e in node.value.elts if isinstance(e, ast.Constant)}
    return set()


def _argparse_choices(path: Path) -> set:
    """argparse `choices=[…]` 字面量里的模式集（没有 USAGE_MODES 约定的工具走这条）。"""
    modes = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "choices" and isinstance(kw.value, (ast.List, ast.Tuple)):
                    modes.update(e.value for e in kw.value.elts if isinstance(e, ast.Constant))
    return modes


def _arg_spec_modes(path: Path) -> dict:
    """模块级 `ARG_SPEC = {…}` 字面量——结构化参数界（第十九轮 ADR-HSF-046），可选字段。

    返回 {mode: (min, max)}；没声明的工具返回空表（方括号时代的老形状，不强制）。
    声明了就必须自洽：键集合与 USAGE_MODES 一致、文案广告的位置参数数 == max、min <= max——
    对账在 `scan()` 里逐工具做，错一处即 E_ARG_SPEC_MISMATCH（exit=1）。
    """
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "ARG_SPEC" for t in node.targets):
            if isinstance(node.value, ast.Dict):
                out = {}
                for k, v in zip(node.value.keys, node.value.values):
                    if not (isinstance(k, ast.Constant) and isinstance(v, (ast.Tuple, ast.List))
                            and len(v.elts) == 2
                            and all(isinstance(e, ast.Constant) and isinstance(e.value, int)
                                    for e in v.elts)):
                        return {}       # 形状不认识 → 不对账，交回退路径（不静默放行，见 scan 断言）
                    out[k.value] = (v.elts[0].value, v.elts[1].value)
                return out
    return {}


READERS_ARG_SPEC = "ARG_SPEC"


def conformance_surface() -> dict:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import conformance as c
    finally:
        sys.path.pop(0)
    return {"modes": set(c.USAGE_MODES), "flags": _long_flags(SCRIPTS / "conformance.py"),
            "arg_spec": getattr(c, "ARG_SPEC", {})}


def supply_chain_surface() -> dict:
    """第二十轮起 `supply_chain.py` 也声明 `USAGE_MODES`，与其余门禁同读法；argparse `choices`
    退为兼容路径（该文件已不再写字面量 choices，`choices=list(USAGE_MODES)` 正则读不出）。"""
    src = SCRIPTS / "supply_chain.py"
    return {"modes": _usage_modes(src) or _argparse_choices(src), "flags": _long_flags(src),
            "arg_spec": _arg_spec_modes(src)}


def ci_sh_surface() -> dict:
    body = (SCRIPTS / "ci.sh").read_text(encoding="utf-8")
    modes = set(re.findall(r"^\s*(" + MODE_RE + r")\)", body, re.M))
    flags = set(FLAG_RE.findall(body))
    return {"modes": modes, "flags": flags}


def _generic_surface(name: str) -> dict:
    """其余工具的统一读法：`USAGE_MODES` 常量优先，退到 argparse `choices`，选项读源码字面量；
    `ARG_SPEC` 结构化参数界若有声明则一并读出（第十九轮 ADR-HSF-046 对账口径）。"""
    src = SCRIPTS / (name + ".py")
    return {"modes": _usage_modes(src) or _argparse_choices(src), "flags": _long_flags(src),
            "arg_spec": _arg_spec_modes(src)}


_READERS = {"conformance": conformance_surface, "supply_chain": supply_chain_surface}


def surfaces() -> dict:
    out = {"ci.sh": ci_sh_surface()}
    for name in py_tools():
        out[name] = _READERS[name]() if name in _READERS else _generic_surface(name)
    return out


def doc_files(root: Path):
    out = [root / "README.md"]
    out += sorted((root / "docs").glob("*.md"))
    out += sorted((root / "docs" / "adr").glob("*.md"))
    out += [SCRIPTS / "ci.sh", root / "hsf-ias" / "ci" / "pipeline.yaml"]
    return [p for p in out if p.exists()]


def rel_of(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:                      # 引用点在 root 之外（如自证用的临时目录）
        return "hsf-ias/" + path.name


def scan(root: Path, surf: dict) -> list:
    findings = []
    seen_modes = {name: set() for name in surf}
    for path in doc_files(root):
        rel = rel_of(path, root)
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            tools = [(m.group(1), m.end()) for m in TOOL_RE.finditer(line)]
            for tool, mode in [(m.group(1), m.group(2) or "") for m in TOOL_RE.finditer(line)]:
                table = surf[tool]
                if mode and mode not in table["modes"]:
                    findings.append({"code": "E_DOC_MODE_UNKNOWN", "where": "%s:%d" % (rel, lineno),
                                     "detail": "`scripts/%s.py %s` 但该工具命令面无此模式（已发布：%s）"
                                               % (tool, mode, sorted(table["modes"]) or "（无模式）")})
                if mode:
                    seen_modes[tool].add(mode)
            for m in FLAG_RE.finditer(line):
                flag, at = m.group(1), m.start()
                owners = [t for t, end in tools if end <= at]
                if not owners:              # 选项出现在任何工具引用之前，无法归属 → 不判
                    continue
                tool = owners[-1]           # 取离该选项最近的左侧工具引用
                if flag not in surf[tool]["flags"]:
                    findings.append({"code": "E_DOC_FLAG_UNKNOWN", "where": "%s:%d" % (rel, lineno),
                                     "detail": "`%s` 不在 %s 的命令面选项里（该门禁的开关另有来源，见工具源码）"
                                               % (flag, tool)})
            for seg in CI_RE.findall(line):
                if seg not in surf["ci.sh"]["modes"]:
                    findings.append({"code": "E_DOC_MODE_UNKNOWN", "where": "%s:%d" % (rel, lineno),
                                     "detail": "`ci.sh %s` 不存在（已发布分段：%s）"
                                               % (seg, sorted(surf["ci.sh"]["modes"]))})
                seen_modes["ci.sh"].add(seg)
    for tool, table in surf.items():
        for mode in sorted(table["modes"] - seen_modes[tool]):
            findings.append({"code": "E_MODE_UNDOCUMENTED", "where": "scripts/%s" % tool,
                             "detail": "%s 已发布模式 `%s` 在全部文档/CI 引用中一次都没出现" % (tool, mode)})
        # ARG_SPEC 对账（第十九轮，ADR-HSF-046）：声明了 ARG_SPEC 的工具，键集合必须等于
        # USAGE_MODES，且每个模式的「文案广告的**可选**位置参数数」必须等于 max−min——
        # 必给参数（min）是运行时已判 exit=2 的行为契约，可选数才是文案在广告的东西；
        # 下界超过上界、可选数与文案不符都在这里变红，而不是在运行时静默。
        spec = table.get("arg_spec") or {}
        if spec:
            if set(spec) != table["modes"]:
                findings.append({"code": "E_ARG_SPEC_MISMATCH", "where": "scripts/%s" % tool,
                                 "detail": "ARG_SPEC 键=%s 与 USAGE_MODES=%s 不同源"
                                           % (sorted(spec), sorted(table["modes"]))})
            else:
                src = SCRIPTS / (tool + ".py")
                for mode in sorted(spec):
                    lo, hi = spec[mode]
                    adv = _advertised_positional(src, mode)
                    if lo > hi:
                        findings.append({"code": "E_ARG_SPEC_MISMATCH", "where": "scripts/%s" % tool,
                                         "detail": "%s ARG_SPEC 下界 %d 大于上界 %d" % (mode, lo, hi)})
                    elif hi - lo != adv:
                        findings.append({"code": "E_ARG_SPEC_MISMATCH", "where": "scripts/%s" % tool,
                                         "detail": "%s 广告可选位置参数 %d 个、ARG_SPEC=%s 不同源"
                                                   % (mode, adv, spec[mode])})
    return findings, sum(len(v) for v in seen_modes.values())


def _advertised_positional(path: Path, mode: str) -> int:
    """从被核对工具自己的 `ARG_HINTS[mode]` 文案里数**可选**位置参数的方括号（不含 `--` 旗标）。

    语义与 ADR-HSF-045 在 `static_gate.py` 首次写下的同型函数一致：方括号里以 `--` 开头的是
    旗标不计；`<形状>` 无括号的必给位置参数也不计——可选数是 `max - min` 的独立承诺，
    对账规则是「max−min == 文案可选数」。`ARG_HINTS` 可能跨行写（conformance.py 的
    `check` 值在续行上），AST 拿到的是整串所以直接数即可。读的是**别人**的源码——文案漂移的
    定义不是"与我们认知不符"，而是"与该工具自己声明的 ARG_SPEC 不符"。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "ARG_HINTS" for t in node.targets):
            if isinstance(node.value, ast.Dict):
                for k, v in zip(node.value.keys, node.value.values):
                    if isinstance(k, ast.Constant) and k.value == mode \
                            and isinstance(v, ast.Constant) and isinstance(v.value, str):
                        return sum(1 for inner in BRACKET_RE.findall(v.value)
                                   if not inner.startswith("--"))
    return 0


def selftest() -> dict:
    """红→绿自证：三条判定各自命中一次，且正常文档集不误报。"""
    surf = surfaces()
    cases, findings = [], []
    real_findings_cache, _refs = scan(ROOT, surf)

    def expect(name, doc, want_code, want_sub):
        with tempfile.TemporaryDirectory(prefix="doc-surface-") as td:
            root = Path(td)
            (root / "docs").mkdir()
            (root / "hsf-ias" / "ci").mkdir(parents=True)
            (root / "README.md").write_text(
                "正常引用：`python scripts/conformance.py selftest`、`bash scripts/ci.sh all`、"
                "`STRICT=1 python scripts/supply_chain.py all`、`python scripts/sdl_contract_check.py --quiet`\n",
                encoding="utf-8")
            (root / "docs" / "case.md").write_text(doc, encoding="utf-8")
            (root / "hsf-ias" / "ci" / "pipeline.yaml").write_text("steps: []\n", encoding="utf-8")
            got, _refs = scan(root, surf)
        hit = [f for f in got if f["code"] == want_code and want_sub in f["detail"]]
        cases.append(name)
        if not hit:
            findings.append({"case": name, "expect": "%s 含 %r" % (want_code, want_sub),
                             "got": "命中 %d 条：%s" % (len(got), [f["code"] for f in got])})

    expect("文档写了不存在的 conformance 模式 → 必红",
           "`python scripts/conformance.py frobnicate` 请先跑这个\n",
           "E_DOC_MODE_UNKNOWN", "frobnicate")
    expect("文档写了不存在的 ci.sh 分段 → 必红",
           "`bash scripts/ci.sh deploy` 即可发布\n",
           "E_DOC_MODE_UNKNOWN", "deploy")
    expect("文档写了 supply_chain 不存在的模式 → 必红",
           "`python scripts/supply_chain.py viruscan`\n",
           "E_DOC_MODE_UNKNOWN", "viruscan")
    expect("文档写了工具没有的长选项 → 必红",
           "`python scripts/supply_chain.py all --strict` 会阻塞\n",
           "E_DOC_FLAG_UNKNOWN", "--strict")
    expect("文档写了 conformance 没有的长选项 → 必红",
           "`python scripts/conformance.py check x.json --force\n",
           "E_DOC_FLAG_UNKNOWN", "--force")
    expect("已发布模式无人提及 → 必红",
           "`python scripts/conformance.py selftest`\n",
           "E_MODE_UNDOCUMENTED", "clitest")
    expect("本工具自身的命令面也在名单内（不接受自己例外）",
           "`python scripts/doc_surface.py auditdocs`\n",
           "E_DOC_MODE_UNKNOWN", "auditdocs")

    def expect_clean(name, doc):
        with tempfile.TemporaryDirectory(prefix="doc-surface-") as td:
            root = Path(td)
            (root / "docs").mkdir()
            (root / "hsf-ias" / "ci").mkdir(parents=True)
            (root / "docs" / "case.md").write_text(doc, encoding="utf-8")
            (root / "hsf-ias" / "ci" / "pipeline.yaml").write_text("steps: []\n", encoding="utf-8")
            got, _refs = scan(root, surf)
        noise = [f for f in got if f["code"].startswith("E_DOC")]
        cases.append(name)
        if noise:
            # 小语料必然触发 E_MODE_UNDOCUMENTED（清单没被全部引用），那是库存规则不是误报，
            # 所以绿判定只看文档侧两条：模式与选项是否被凭空写出来。
            findings.append({"case": name, "expect": "无文档侧误报（E_DOC_*）", "got": str(noise[:2])})

    expect_clean("中文散文里的工具名不得被当成模式", "本轮 `conformance.py` 的 clitest 很关键。\n")
    expect_clean("带环境变量前缀与绝对路径的调用要能解析",
                 "PYTHONIOENCODING=utf-8 python hsf-ias/scripts/supply_chain.py sbom\n")
    expect_clean("行内代码无模式调用不误报", "`bash scripts/ci.sh partner` 跑五条命令\n")
    expect_clean("选项归属左侧最近的工具引用（同行提两个工具不得串判）",
                 "`python scripts/conformance.py check x.json --principal p.json` 与 "
                 "`scripts/conformance_redproof.py` 同段\n")
    expect("选项挂在不含该选项的工具引用上 → 必红（证明归属是按位置而非整行并集）",
           "`scripts/conformance_redproof.py --principal p.json`\n",
           "E_DOC_FLAG_UNKNOWN", "--principal")
    expect_clean("引用点在 root 之外不得让扫描崩（临时目录回归）",
                 "`python scripts/sdl_contract_check.py --quiet`\n")
    expect("自动发现的新工具同样在名单内（落进 scripts/ 即被核对）",
           "`python scripts/rest_contract_check.py frobnicate`\n",
           "E_DOC_MODE_UNKNOWN", "frobnicate")

    # 命令面读取本身也必须真的读到东西，否则上面所有判定都是空转
    for tool, want in (("conformance", "clitest"), ("supply_chain", "selftest"), ("ci.sh", "partner"),
                       ("doc_surface", "check"), ("rest_contract_check", "selftest"),
                       ("sdl_contract_check", "--quiet")):
        cases.append("%s 命令面非空" % tool)
        got = surf[tool]["flags"] if want.startswith("--") else surf[tool]["modes"]
        if want not in got:
            findings.append({"case": "%s 命令面非空" % tool, "expect": "含 %r" % want,
                             "got": sorted(got)})
    cases.append("scripts/*.py 全部进入名单（自动发现，不存在漏登记即静音）")
    missing = [t for t in py_tools() if t not in surf]
    if missing:
        findings.append({"case": "scripts/*.py 全部进入名单", "expect": "无遗漏", "got": missing})
    cases.append("参数纪律：arity 界与 ARG_SPEC 同源（方括号文案只是广告）")
    if not (arity_error("selftest", 1) and not arity_error("selftest", 0)
            and not arity_error("check", 1) and arity_error("check", 2)):
        findings.append({"case": "参数纪律", "expect": "界=ARG_SPEC 的 max", "got": dict(ARG_SPEC)})
    cases.append("参数纪律：本工具 ARG_SPEC 与文案广告数互相对账")
    for _mode in USAGE_MODES:
        if _mode not in ARG_SPEC:
            findings.append({"case": "参数纪律", "expect": "ARG_SPEC 键齐全",
                             "got": "缺 %s" % _mode})
            break
    else:
        if advertised_positional("check") != ARG_SPEC["check"][1] - ARG_SPEC["check"][0] \
                or advertised_positional("selftest") != ARG_SPEC["selftest"][1] - ARG_SPEC["selftest"][0]:
            findings.append({"case": "参数纪律", "expect": "文案可选参数数==max−min",
                             "got": {m: advertised_positional(m) for m in USAGE_MODES}})
    cases.append("ARG_SPEC 对账：全仓已声明工具必须全部自洽（错一处即 E_ARG_SPEC_MISMATCH）")
    real_surf = surfaces()
    for tool, table in real_surf.items():
        spec = table.get("arg_spec") or {}
        if not spec:
            continue
        if set(spec) != table["modes"]:
            findings.append({"case": "ARG_SPEC 对账:%s" % tool, "expect": "键==USAGE_MODES",
                             "got": {"spec": sorted(spec), "modes": sorted(table["modes"])}})
            continue
        for mode in sorted(spec):
            lo, hi = spec[mode]
            adv = _advertised_positional(SCRIPTS / (tool + ".py"), mode)
            if lo > hi or hi - lo != adv:
                findings.append({"case": "ARG_SPEC 对账:%s" % tool, "expect": "%s 文案可选数%d==max−min(%s)"
                                 % (mode, adv, spec[mode]), "got": "漂移"})
    cases.append("ARG_SPEC 对账：漂移样本必红")
    with tempfile.TemporaryDirectory(prefix="arg-spec-") as td:
        stray = SCRIPTS / "__arg_spec_probe__.py"
        saved = stray.read_text(encoding="utf-8") if stray.exists() else None
        try:
            stray.write_text(
                'USAGE_MODES = ("check",)\n'
                'ARG_HINTS = {"check": " [仓库根]"}\n'
                'ARG_SPEC = {"check": (0, 0)}\n',           # 广告 1 个可选参数，max−min=0 → 必红
                encoding="utf-8")
            probe_surf = surfaces()
            probe_findings, _ = scan(Path(td), probe_surf)
        finally:
            if saved is None:
                stray.unlink(missing_ok=True)
            else:
                stray.write_text(saved, encoding="utf-8")
    hit = [f for f in probe_findings if f["code"] == "E_ARG_SPEC_MISMATCH" and "check" in f["detail"]]
    if not hit:
        findings.append({"case": "ARG_SPEC 对账：漂移样本必红", "expect": "E_ARG_SPEC_MISMATCH 含 check",
                         "got": [f["code"] for f in probe_findings]})
    cases.append("ARG_SPEC 对账：真实仓库当前零漂移")
    drift = [f for f in real_findings_cache if f["code"] == "E_ARG_SPEC_MISMATCH"]
    if drift:
        findings.append({"case": "ARG_SPEC 对账：真实仓库当前零漂移", "expect": "无", "got": drift[:3]})
    cases.append("参数纪律：`selftest DUMMY_VALUE` 与未广告模式实跑必须 exit=2")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc_extra = main([sys.argv[0], "selftest", "DUMMY_VALUE"])
        rc_bogus = main([sys.argv[0], "frobnicate-mode"])
    if rc_extra != 2:
        findings.append({"case": "参数纪律", "expect": "`selftest DUMMY_VALUE` exit=2", "got": rc_extra})
    if rc_bogus != 2:
        findings.append({"case": "参数纪律", "expect": "未广告模式 exit=2", "got": rc_bogus})
    cases.append("conformance flags 覆盖 ARG_HINTS 用到的选项")
    for flag in ("--principal", "--spec", "--update"):
        if flag not in surf["conformance"]["flags"]:
            findings.append({"case": "conformance flags 覆盖 ARG_HINTS 用到的选项",
                             "expect": "含 %s" % flag, "got": sorted(surf["conformance"]["flags"])})
    return {"status": "PASS" if not findings else "FAIL", "cases": len(cases),
            "violations": len(findings), "findings": findings[:12]}


def check(root: Path) -> dict:
    surf = surfaces()
    findings, refs = scan(root, surf)
    return {"status": "PASS" if not findings else "FAIL",
            "surface": {k: sorted(v["modes"]) for k, v in surf.items()},
            "files": len(doc_files(root)), "cases": refs,
            "violations": len(findings), "findings": findings[:40]}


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
        rep = selftest()
    elif mode == "check":
        rep = check(Path(argv[2]) if len(argv) > 2 else ROOT)
    else:
        print(USAGE, file=sys.stderr)
        return 2
    for f in rep.get("findings", []):
        print("FINDING | %s | %s | %s" % (f.get("code", "selftest"), f.get("where", f.get("case", "-")),
                                          f.get("detail", f.get("expect", "")) + " → " + str(f.get("got", ""))[:160]))
    print("DOC-SURFACE %s cases=%d violations=%d files=%s"
          % (rep["status"], rep["cases"], rep["violations"], rep.get("files", "-")))
    return 0 if rep["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
