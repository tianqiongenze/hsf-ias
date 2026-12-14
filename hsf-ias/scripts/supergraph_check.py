# -*- coding: utf-8 -*-
"""超图组合门禁：五个子图的真实 SDL 能否被 Apollo 联邦组合器解析（docs/28 G-17 ① 代码半边，ADR-HSF-047）。

修复前的状况：「supergraph 组合是否可解析」是 G-17 唯一剩下的**离线不可证项**——AB-21 的门禁只比对
四个子图的类型形状（文本级解析器而非 GraphQL parser），五个子图能不能拼成一个超图，只有网关启动
那一刻才知道。本门禁把它变成离线可证：

  1. 逐个子进程导入子图 schema 模块，取 `schema.as_str()`——与子图 `_service { sdl }` 走的是同一个
     打印函数，也就是网关启动时真正抓到的那份 SDL（不是文档抄件，不是手写副本）；
  2. 交给 `gw/node_modules` 里的 `@apollo/composition` 组合——网关自己的组合库、同一版本，
     结论才等价于「网关启动那一刻 supergraph 能不能拼出来」；
  3. 组合失败（字段冲突、键字段类型不一致、键不可满足等）即 exit=1，并原样打印组合器的报错；
  4. 网关 `gateway.js` 的默认子图清单与本门禁的子图清单必须同源——网关多组一个门禁没查过的子图，
     或门禁查了一个网关根本不组的子图，都是漂移。

node 或 `gw/node_modules` 不在时输出 **SKIP 而非 PASS**（`STRICT=1` 时 SKIP 视为失败，与
`supply_chain.py` 同口径）。只用标准库 + gw 已装依赖；不出网、不连集群、不改任何子图。

用法：python scripts/supergraph_check.py [selftest|check]
     STRICT=1 时 SKIP 视为阻塞。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]              # hsf-ias
GW_DIR = ROOT / "gw"
COMPOSE_JS = ROOT / "scripts" / "supergraph_compose.js"
STRICT = os.environ.get("STRICT", "0") == "1"

USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": "", "selftest": ""}
ARG_SPEC = {"check": (0, 0), "selftest": (0, 0)}       # 两个模式都不接受位置参数与旗标
USAGE = "用法: supergraph_check.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))


def arity_error(mode: str, extra: int) -> bool:
    """广告的调用形状就是参数契约（ADR-HSF-042/046）：多余参数 exit=2，不被静默忽略。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


def subgraph_schemas() -> list[str]:
    """子图 schema 文件清单——只从 static_gate 的 SUBGRAPH_SCHEMAS 读，不另抄一份。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import static_gate
    finally:
        sys.path.pop(0)
    return list(static_gate.SUBGRAPH_SCHEMAS)


def _subgraph(rel: str) -> tuple[str, Path, str]:
    """`services/<svc>/app/<file>.py` → (子图名, 服务目录, 模块名 `app.<file>`)。"""
    path = Path(rel)
    return path.parts[1], ROOT / path.parts[0] / path.parts[1], "app." + path.stem


def dump_sdl(rel: str) -> tuple[str | None, str | None]:
    """子进程导入子图 schema 模块并取 `schema.as_str()`；失败返回 (None, 原因)。

    五个服务都把自己的包命名为 `app`，同进程导入必然串包（pytest.ini 同一教训），所以一个子图
    一个子进程、各自以服务目录为 cwd。`hsf_common.web` 导入即要求 JWT_SECRET（R-07 fail-closed），
    这里给一个**运行期随机**的一次性值：只让导入过门槛，不出这个进程，也不写进任何文件。
    """
    _name, svc_dir, module = _subgraph(rel)
    code = ("import importlib, json, os, sys\n"
            "sys.path.insert(0, os.path.join('..', 'common'))\n"
            "mod = importlib.import_module(%r)\n"
            "print(json.dumps({'sdl': mod.schema.as_str()}))\n" % module)
    env = dict(os.environ)
    env["JWT_SECRET"] = secrets.token_hex(32)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.run([sys.executable, "-c", code], cwd=svc_dir, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "%s: %s" % (type(exc).__name__, exc)
    if proc.returncode != 0:
        tail = [ln for ln in (proc.stderr or proc.stdout).strip().splitlines() if ln.strip()]
        return None, tail[-1] if tail else "exit=%s 且无输出" % proc.returncode
    try:
        sdl = json.loads(proc.stdout.strip().splitlines()[-1])["sdl"]
    except (ValueError, KeyError, IndexError):
        return None, "子进程输出不是 {sdl: …} JSON"
    if not str(sdl).strip():
        return None, "SDL 为空"
    return str(sdl), None


def compose(scenarios: list[dict], node: str | None = None, gw_dir: Path | None = None) -> dict:
    """一次 node 进程组合全部场景。返回 {status: DONE|SKIP|FATAL, results|reason}。"""
    node = shutil.which(node or "node")         # 指定了却找不到，与没装是同一种 SKIP
    if not node:
        return {"status": "SKIP", "reason": "node 不在 PATH（npm ci --prefix gw 之后重试）"}
    if not ((gw_dir or GW_DIR) / "node_modules" / "@apollo" / "composition").is_dir():
        return {"status": "SKIP", "reason": "gw/node_modules 未安装（npm ci --prefix gw）"}
    try:
        proc = subprocess.run([node, str(COMPOSE_JS)], input=json.dumps({"scenarios": scenarios}),
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "FATAL", "reason": "%s: %s" % (type(exc).__name__, exc)}
    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout).strip()[-300:]
        return {"status": "FATAL", "reason": "node 侧输出不是 JSON：%s" % (detail or "exit=%s" % proc.returncode)}
    if payload.get("skipped"):
        return {"status": "SKIP", "reason": "%s：%s" % (payload["skipped"], str(payload.get("detail", ""))[:160])}
    if payload.get("fatal") or not isinstance(payload.get("results"), list):
        return {"status": "FATAL", "reason": payload.get("fatal") or "node 侧没有返回 results"}
    return {"status": "DONE", "results": payload["results"]}


def gateway_subgraphs() -> list[str]:
    """gateway.js 默认子图清单（`'name=url'` 字面量）；env 覆盖形态不在离线面内。"""
    text = (GW_DIR / "gateway.js").read_text(encoding="utf-8")
    return re.findall(r"^\s*'([a-z][a-z0-9]*)=https?://", text, re.M)


def _skip_exit(reason: str) -> int:
    print("SUPERGRAPH CHECK SKIP reason=%s" % reason)
    return 1 if STRICT else 0


def _fatal_exit(reason) -> int:
    # 组合器自身出错不是「组合失败」也不是 SKIP：必须把原话打出来，绝不静默 exit=1
    print("SUPERGRAPH FAIL E_SUPERGRAPH_COMPOSER —— %s" % (reason or "无原因"), file=sys.stderr)
    return 1


def check() -> int:
    probe = compose([])                         # 先判可用性：SKIP/FATAL 时不去碰任何子图
    if probe["status"] != "DONE":
        return _skip_exit(probe["reason"]) if probe["status"] == "SKIP" else _fatal_exit(probe["reason"])
    rels = subgraph_schemas()
    if not rels:
        print("SUPERGRAPH FAIL E_SUPERGRAPH_BLIND —— 子图清单为空（static_gate.SUBGRAPH_SCHEMAS 被改空？），"
              "扫不到子图的 PASS 不是组合通过", file=sys.stderr)
        return 1
    names = sorted(_subgraph(r)[0] for r in rels)
    wired = sorted(gateway_subgraphs())
    if names != wired:
        print("SUPERGRAPH FAIL E_SUPERGRAPH_SET_DRIFT —— 网关默认子图 %s 与门禁子图清单 %s 不同源"
              % (wired, names), file=sys.stderr)
        return 1
    sources = []
    for rel in rels:
        sdl, err = dump_sdl(rel)
        if err is not None:
            print("SUPERGRAPH FAIL E_SUPERGRAPH_SDL %s —— 取不到子图 SDL：%s" % (rel, err), file=sys.stderr)
            return 1
        name = _subgraph(rel)[0]
        sources.append({"name": name, "url": "http://%s-svc/graphql" % name, "sdl": sdl})
    outcome = compose([{"id": "repo", "sources": sources}])
    if outcome["status"] != "DONE":
        return _skip_exit(outcome["reason"]) if outcome["status"] == "SKIP" else 1
    result = outcome["results"][0]
    if result["status"] != "OK":
        for message in result["errors"]:
            print("COMPOSE-ERROR | %s" % message, file=sys.stderr)
        print("SUPERGRAPH FAIL subgraphs=%d errors=%d —— 五个子图拼不出超图，网关启动即 400"
              % (len(sources), len(result["errors"])), file=sys.stderr)
        return 1
    print("SUPERGRAPH CHECK PASS subgraphs=%d sdl_sha256=%s sdl_bytes=%d"
          % (len(sources), result["sdl_sha256"][:16], result["sdl_bytes"]))
    return 0


# ── 自证：合成子图走与 check 同一个 compose()，每条判红分支各自承重 ──────────
LINK = 'extend schema @link(url: "https://specs.apollo.dev/federation/v2.3", import: ["@key", "@shareable"])\n'
A = {"name": "a", "url": "http://a/graphql",
     "sdl": LINK + "type Query { hello: String! }\ntype Party @key(fields: \"id\") { id: ID! name: String! }\n"}
B_OK = {"name": "b", "url": "http://b/graphql",
        "sdl": LINK + "type Query { world: String! }\n"
               "extend type Party @key(fields: \"id\") { id: ID! orgCode: String! }\n"}
B_CLASH = {"name": "b", "url": "http://b/graphql",
           "sdl": LINK + "type Query { world: String! }\n"
                  "type Party @key(fields: \"id\") { id: ID! name: String! }\n"}
B_KEY_TYPE = {"name": "b", "url": "http://b/graphql",
              "sdl": LINK + "type Query { world: String! }\n"
                     "extend type Party @key(fields: \"id\") { id: String! }\n"}
B_UNSAT = {"name": "b", "url": "http://b/graphql",
           "sdl": LINK + "type Query { world: String! }\n"
                  "extend type Party @key(fields: \"name\") { orgCode: String! }\n"}
EMPTY = {"name": "c", "url": "http://c/graphql", "sdl": "   \n"}
SCENARIOS = [
    {"id": "ok", "sources": [A, B_OK]},
    {"id": "clash", "sources": [A, B_CLASH]},
    {"id": "key-type", "sources": [A, B_KEY_TYPE]},
    {"id": "unsat", "sources": [A, B_UNSAT]},
    {"id": "empty", "sources": [A, EMPTY]},
    {"id": "no-sources", "sources": []},
]
COMPOSE_CASES = len(SCENARIOS)                 # 依赖 node 的合成场景数（全部 SKIP → 整体 SKIP）


def selftest() -> int:
    findings, cases, skipped = [], 0, []

    def expect(name, got, ok, needle=None):
        nonlocal cases
        cases += 1
        if got.get("status") == "SKIP":
            skipped.append(name)
            return
        text = " ".join(got.get("errors") or [])
        if ok and got.get("status") == "OK" and got.get("sdl_sha256"):
            return
        if not ok and got.get("status") == "FAIL" and (needle is None or needle.lower() in text.lower()):
            return
        findings.append({"case": name, "expect": "OK" if ok else "FAIL 含 %r" % needle,
                         "got": "%s %s" % (got.get("status"), text[:240])})

    # 一次 node 进程跑完六个场景（与 check 同一个 compose()，不是另写一套判定）
    outcome = compose(SCENARIOS)
    if outcome["status"] == "DONE":
        results = {r["id"]: r for r in outcome["results"]}
    else:
        results = {s["id"]: {"status": "SKIP"} for s in SCENARIOS}
    expect("实体扩展可组合 → OK", results["ok"], True)
    expect("同一实体字段在两个子图重复定义且未 @shareable → 必红", results["clash"], False, "name")
    expect("键字段类型不一致 → 必红", results["key-type"], False, "id")
    expect("键指向本子图没有的字段（他方提供、不可 @requires）→ 必红", results["unsat"], False, "name")
    expect("子图 SDL 为空 → 必红", results["empty"], False)
    expect("场景里一个子图都没有 → 必红（扫不到不得报绿）", results["no-sources"], False, "bl")

    # SKIP 口径：node 不在 / 组合库未装 → 不得变成 PASS；STRICT=1 时 exit=1，否则 exit=0
    cases += 2
    if compose(SCENARIOS[:1], node="definitely-not-a-node-binary")["status"] != "SKIP":
        findings.append({"case": "node 不在 → SKIP", "expect": "SKIP", "got": "非 SKIP"})
    with tempfile.TemporaryDirectory(prefix="supergraph-") as td:
        if compose(SCENARIOS[:1], gw_dir=Path(td))["status"] != "SKIP":
            findings.append({"case": "组合库未装 → SKIP", "expect": "SKIP", "got": "非 SKIP"})
    # node 侧自己报 skipped / 输出不是 JSON / 自报 fatal：这三条分支只有真跑过 node 才走得到，
    # 上面两条预检用例到不了。第二十轮反证把 `if payload.get("skipped")` 改成永假，自证照样绿——
    # 一条走不到的分支等于没有。这里替身 subprocess.run，让三条分支各自承重。
    saved_run = subprocess.run
    try:
        subprocess.run = lambda *_a, **_k: subprocess.CompletedProcess(
            [], 0, stdout='{"skipped": "@apollo/composition require failed", "detail": "x"}\n', stderr="")
        node_side_skip = compose(SCENARIOS[:1])
        subprocess.run = lambda *_a, **_k: subprocess.CompletedProcess(
            [], 1, stdout="", stderr="ReferenceError: require is not defined")
        node_side_garbage = compose(SCENARIOS[:1])
        subprocess.run = lambda *_a, **_k: subprocess.CompletedProcess(
            [], 0, stdout='{"fatal": "boom"}\n', stderr="")
        node_side_fatal = compose(SCENARIOS[:1])
    finally:
        subprocess.run = saved_run
    cases += 3
    if node_side_skip.get("status") != "SKIP":
        findings.append({"case": "node 侧自报 skipped → SKIP（不得变成 PASS/FATAL）",
                         "expect": "SKIP", "got": node_side_skip})
    if node_side_garbage.get("status") != "FATAL" or "JSON" not in str(node_side_garbage.get("reason")):
        findings.append({"case": "node 侧输出不是 JSON → FATAL 且带原话",
                         "expect": "FATAL", "got": node_side_garbage})
    if node_side_fatal.get("status") != "FATAL" or node_side_fatal.get("reason") != "boom":
        findings.append({"case": "node 侧自报 fatal → FATAL 且保留原话",
                         "expect": "FATAL boom", "got": node_side_fatal})
    saved_strict, saved_which = globals()["STRICT"], shutil.which
    try:
        shutil.which = lambda *_a, **_k: None            # check() 第一步即 SKIP，不碰任何子图
        globals()["STRICT"] = True
        strict_out = io.StringIO()
        with contextlib.redirect_stdout(strict_out):
            strict_rc = check()
        globals()["STRICT"] = False
        loose_out = io.StringIO()
        with contextlib.redirect_stdout(loose_out):
            loose_rc = check()
    finally:
        globals()["STRICT"], shutil.which = saved_strict, saved_which
    cases += 4
    if strict_rc != 1:
        findings.append({"case": "STRICT=1 时 SKIP 视为失败", "expect": "exit=1", "got": strict_rc})
    if loose_rc != 0:
        findings.append({"case": "非 STRICT 时 SKIP 不阻塞", "expect": "exit=0", "got": loose_rc})
    if "SKIP" not in loose_out.getvalue():
        findings.append({"case": "SKIP 必须被打印出来", "expect": "stdout 含 SKIP", "got": "无"})
    # 组合器自身出错（FATAL）必须带原话 exit=1——本轮首跑的教训：node 侧 API 写错时 check() 静默返回 1
    saved_compose = globals()["compose"]
    try:
        globals()["compose"] = lambda *_a, **_k: {"status": "FATAL", "reason": "composer exploded"}
        fatal_out = io.StringIO()
        with contextlib.redirect_stdout(fatal_out), contextlib.redirect_stderr(fatal_out):
            fatal_rc = check()
    finally:
        globals()["compose"] = saved_compose
    cases += 1
    if fatal_rc != 1 or "E_SUPERGRAPH_COMPOSER" not in fatal_out.getvalue() or "composer exploded" \
            not in fatal_out.getvalue():
        findings.append({"case": "组合器出错必须带原话 exit=1", "expect": "exit=1 且打印原因",
                         "got": "%s %r" % (fatal_rc, fatal_out.getvalue()[:120])})

    # 命令面：参数纪律实跑
    cases += 5
    for argv_tail, want in ((["check", "DUMMY"], 2), (["selftest", "DUMMY"], 2), (["frobnicate"], 2),
                            (["check", "--quiet"], 2), (["-h"], 0)):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = main(["supergraph_check.py"] + argv_tail)
        if rc != want:
            findings.append({"case": "参数纪律:%s" % " ".join(argv_tail), "expect": want, "got": rc})
    cases += 1
    if set(ARG_SPEC) != set(USAGE_MODES) or set(ARG_HINTS) != set(USAGE_MODES):
        findings.append({"case": "ARG_SPEC/ARG_HINTS 与 USAGE_MODES 同源", "expect": "键集合相等",
                         "got": (sorted(ARG_SPEC), sorted(ARG_HINTS), list(USAGE_MODES))})
    cases += 1
    if any(advertised_positional(m) != ARG_SPEC[m][1] - ARG_SPEC[m][0] for m in USAGE_MODES):
        findings.append({"case": "ARG_SPEC 与用法文案对账", "expect": "max−min == 文案可选位置参数数",
                         "got": {m: ARG_SPEC[m] for m in USAGE_MODES}})

    # 真实仓库的离线半边（不需要 node）：网关默认子图清单与门禁清单同源
    cases += 1
    rels = subgraph_schemas()
    names = sorted(_subgraph(r)[0] for r in rels)
    if not names or names != sorted(gateway_subgraphs()):
        findings.append({"case": "网关默认子图清单与门禁清单同源", "expect": sorted(gateway_subgraphs()),
                         "got": names})

    status = "FAIL" if findings else ("SKIP" if len(skipped) >= COMPOSE_CASES else "PASS")
    for f in findings:
        print("FINDING | %s expect=%s got=%s" % (f["case"], f["expect"], f["got"]))
    print("SUPERGRAPH-SELFTEST %s cases=%d violations=%d skipped=%d"
          % (status, cases, len(findings), len(skipped)))
    if status == "PASS":
        return 0
    return 1 if STRICT or status == "FAIL" else 0


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    mode = argv[1] if len(argv) > 1 else "check"
    if mode in ("-h", "--help"):
        print(USAGE)
        return 0
    if mode not in USAGE_MODES:
        print(USAGE + "  ← 未广告的模式名：%s" % mode, file=sys.stderr)
        return 2
    extra = argv[2:]
    if extra or arity_error(mode, len(extra)):
        print(USAGE + "  ← `%s` 不接受任何参数：%s" % (mode, " ".join(extra) or "多余参数"), file=sys.stderr)
        return 2
    return selftest() if mode == "selftest" else check()


if __name__ == "__main__":
    sys.exit(main())
