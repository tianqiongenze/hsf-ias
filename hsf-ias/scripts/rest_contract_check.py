#!/usr/bin/env python3
"""REST 发布面与文档口径的双向核对（纯离线只读，不 import 服务、不建端点、不发请求，也不写仓库内文件）。

第七轮把 GraphQL 的"文档即契约"写成退出码（`sdl_contract_check.py`），但 `docs/28` **G-17** 明确记下
覆盖面界限：不含网关 supergraph 组合、已发布客户端回归与 `rs`/`uplink` 的 **REST 面**。REST 侧此前
连"文档写过的端点是否存在"都没人核对过——本工具补这一段，规则对称：

- `E_REST_DOC_ONLY`：文档写过某 `METHOD /path`，代码里没有任何路由命中，且未登记在延迟/外呼台账里
  （= 对外承诺了一个不存在的端点）。
- `E_REST_METHOD_MISMATCH`：路径模板存在，但方法不同（= 文档教人用错动词，405 由客户端承担）。
- `E_REST_CODE_ONLY`：代码里注册了路由，全部文档一次都没写过（= 上线了没人知道的接口）。
- `E_REST_LEDGER_STALE`：台账里登记的"延迟/外呼"端点其实已经有路由（= 台账过期，规则被绕过）。
- `E_REST_LEDGER_REF`：台账条目缺 `reason`/`ref`，或 `ref` 指向的编号在文档里查不到（= 编造豁免）。
- `E_REST_LEDGER_UNMENTIONED`：台账条目在文档里根本没有对应写法（= 无人使用的死条目）。
- `E_REST_BLIND_ROUTES`：整棵服务树读到的路由数为 0（= 仓库根传错或服务目录搬家，门禁正在扫空气）。
- `E_REST_BLIND_DOCS`：扫到了文档却一条端点写法都没匹配到（= 正则或文档格式失效，"全绿"只是没看见）。
  这两条是**对门禁自己**的判定：`violations=0` 只有在扫描面非空时才有意义。

路由**一律从源码 AST 实读**（`@app.get("/path")` 一类装饰器），台账只承载"文档有、代码无"的例外，
每条例外必须给出可回溯的决策引用——与 ADR-HSF-038 决策 2「单一来源」、第十一轮"不接受自己例外"同一口径。
路径匹配按 FastAPI 语义逐段比对：`{xxx}` 是通配段，因此文档写 `/tasks/{batch}/payload` 或
`/tasks/P3-ACC-20261114-V1/payload` 都能命中代码里的 `/tasks/{batch_code}/payload`——参数名不参与比较。
文档扫描面 = `README.md` + `docs/*.md` + `docs/adr/*.md` + `hsf-ias/services/*/README.md`
（服务级 REST 速查表同样是对外文档面，第九/十/十一轮"手工白名单"教训：漏一面就等于没有那面）。

用法: rest_contract_check.py [check [仓库根]] | [selftest] | [--help]
"""
from __future__ import annotations

import ast
import contextlib
import io
import json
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
# 第十九轮（G-21 第二批，ADR-HSF-046）：参数界从方括号文案迁到结构化 ARG_SPEC，两处互相对账。
ARG_SPEC = {"check": (0, 1), "selftest": (0, 0)}
USAGE = "用法: rest_contract_check.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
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


METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH")
_PARAM = "\x00param"
REST_RE = re.compile(r"\b(" + "|".join(METHODS) + r")\s+(/[A-Za-z0-9_.{}~$/%-]*)")
DOC_GLOBS = ("README.md", "docs/*.md", "docs/adr/*.md", "hsf-ias/services/*/README.md")
REL_DOC_ROOT = "hsf-ias"
LEDGER_REL = ("hsf-ias", "contracts", "rest_doc_only.json")


def segs(path: str) -> tuple:
    parts = [s for s in path.split("/") if s != ""]
    return tuple(_PARAM if (s.startswith("{") and s.endswith("}")) else s for s in parts)


def matches(a: tuple, b: tuple) -> bool:
    if len(a) != len(b):
        return False
    return all(x == y or x == _PARAM or y == _PARAM for x, y in zip(a, b))


def doc_files(root: Path) -> list:
    out = []
    for pat in DOC_GLOBS:
        if "*" in pat:
            out.extend(sorted(root.glob(pat)))
        else:
            p = root / pat
            if p.is_file():
                out.append(p)
    return out


def documented(root: Path) -> list:
    hits = []
    for f in doc_files(root):
        for lineno, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in REST_RE.finditer(line):
                hits.append({"method": m.group(1), "path": m.group(2), "segs": segs(m.group(2)),
                             "where": "%s:%d" % (f.name, lineno)})
    return hits


def routes(root: Path) -> list:
    out = []
    svc_dir = root / REL_DOC_ROOT / "services"
    for py in sorted(svc_dir.rglob("*.py")):
        if "tests" in py.parts:
            continue
        svc = py.relative_to(svc_dir).parts[0]
        try:
            tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                    continue
                method = dec.func.attr.upper()
                if method not in METHODS or not isinstance(dec.func.value, ast.Name):
                    continue
                if dec.func.value.id not in ("app", "router") or not dec.args:
                    continue
                first = dec.args[0]
                if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
                    continue
                if not first.value.startswith("/"):
                    continue
                out.append({"service": svc, "method": method, "path": first.value,
                            "segs": segs(first.value), "func": node.name,
                            "where": "%s/%s:%d" % (svc, py.name, node.lineno)})
    return out


def ledger_path(root: Path) -> Path:
    return root.joinpath(*LEDGER_REL)


def load_ledger(root: Path) -> list:
    p = ledger_path(root)
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("entries", []) if isinstance(data, dict) else data


def docs_text(root: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in doc_files(root))


def check(root: Path) -> tuple:
    docs = documented(root)
    rts = routes(root)
    ledger = load_ledger(root)
    text = docs_text(root)
    bad = []
    covered = set()

    for d in docs:
        exact = [r for r in rts if r["method"] == d["method"] and matches(d["segs"], r["segs"])]
        if exact:
            for r in exact:
                covered.add((r["service"], r["method"], r["path"]))
            continue
        other = [r for r in rts if r["method"] != d["method"] and matches(d["segs"], r["segs"])]
        led = [e for e in ledger if e.get("method") == d["method"] and matches(d["segs"], segs(e.get("path", "")))]
        if other and not led:
            bad.append("E_REST_METHOD_MISMATCH %s %s 文档写过（%s），代码只在 %s 下注册（%s）"
                       % (d["method"], d["path"], d["where"], other[0]["method"], other[0]["where"]))
        elif not led:
            bad.append("E_REST_DOC_ONLY %s %s 文档写过（%s）但无路由命中，且未登记 %s"
                       % (d["method"], d["path"], d["where"], "/".join(LEDGER_REL)))

    for e in ledger:
        method, path = e.get("method", ""), e.get("path", "")
        if any(r["method"] == method and matches(segs(path), r["segs"]) for r in rts):
            bad.append("E_REST_LEDGER_STALE %s %s 台账称未发布，但路由已存在" % (method, path))
        if not (e.get("reason") or "").strip():
            bad.append("E_REST_LEDGER_REF %s %s 台账条目缺 reason（豁免必须写理由）" % (method, path))
        ref = (e.get("ref") or "").strip()
        if not ref or ref not in text:
            bad.append("E_REST_LEDGER_REF %s %s 台账引用 %r 在文档中查不到（不得凭空造豁免）"
                       % (method, path, ref))
        if not any(d["method"] == method and matches(d["segs"], segs(path)) for d in docs):
            bad.append("E_REST_LEDGER_UNMENTIONED %s %s 台账条目在文档中无对应写法（死条目）" % (method, path))

    for r in rts:
        if (r["service"], r["method"], r["path"]) in covered:
            continue
        if not any(d["method"] == r["method"] and matches(d["segs"], r["segs"]) for d in docs):
            bad.append("E_REST_CODE_ONLY %s %s（%s，处理函数 %s）已注册但全部文档未写过"
                       % (r["method"], r["path"], r["where"], r["func"]))

    if not rts:
        bad.append("E_REST_BLIND_ROUTES %s 下没读到任何路由（仓库根传错？服务树搬家？），扫不到东西的门禁不得报绿"
                   % (root / REL_DOC_ROOT / "services"))
    if not docs:
        bad.append("E_REST_BLIND_DOCS 扫了 %d 个文档却一条端点写法都没匹配到（正则失效？文档改格式？），"
                   "读面失效不等于契约全对" % len(doc_files(root)))

    stats = {"routes": len(rts), "doc_hits": len(docs),
             "doc_pairs": len({"%s %s" % (d["method"], "/".join(d["segs"])) for d in docs}),
             "ledger": len(ledger), "files": len(doc_files(root))}
    return bad, stats


def sandbox(docs, rts, ledger=None, files=None) -> Path:
    """在临时目录里搭一棵合成仓库（README + docs/ + services/demo + contracts/），返回仓库根。

    调用方通过 `release()` 统一清理，避免 selftest 结束后在系统临时目录留下残骸。
    """
    root = Path(tempfile.mkdtemp())
    BOXES.append(root)
    (root / "docs").mkdir(parents=True)
    (root / "README.md").write_text(docs, encoding="utf-8")
    for name, body in (files or {}).items():
        (root / "docs" / name).write_text(body, encoding="utf-8")
    sdir = root / REL_DOC_ROOT / "services" / "demo" / "app"
    sdir.mkdir(parents=True)
    (sdir / "main.py").write_text("".join(
        '@app.%s("%s")\ndef f%d():\n    pass\n' % (r["method"].lower(), r["path"], i)
        for i, r in enumerate(rts)), encoding="utf-8")
    cdir = root / REL_DOC_ROOT / "contracts"
    cdir.mkdir(parents=True)
    (cdir / "rest_doc_only.json").write_text(
        json.dumps({"entries": ledger or []}, ensure_ascii=False), encoding="utf-8")
    return root


def selftest() -> tuple:
    bad = []
    n = 0

    def expect(label, want_code, docs, rts, ledger=None, files=None):
        nonlocal n
        n += 1
        found, _ = check(sandbox(docs, rts, ledger, files))
        if not any(want_code in b for b in found):
            bad.append("selftest %s：期望 %s，实得 %s" % (label, want_code, found or ["<无违规>"]))

    def expect_clean(label, docs, rts, ledger=None, files=None):
        nonlocal n
        n += 1
        found, _ = check(sandbox(docs, rts, ledger, files))
        if found:
            bad.append("selftest %s：期望无违规，实得 %s" % (label, found))

    rts = [{"method": "GET", "path": "/alerts"}, {"method": "POST", "path": "/tasks/{batch_code}/send"},
           {"method": "GET", "path": "/tasks/{batch_code}/payload"}]

    expect_clean("基线：文档与路由一一对应 → 绿",
                 "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\n", rts)
    expect_clean("参数名不参与比较 + 字面量分段也命中 → 绿",
                 "GET /alerts\nPOST /tasks/ABC-123/send\nGET /tasks/{b}/payload\n", rts)
    expect("文档承诺了不存在的端点 → 必红", "E_REST_DOC_ONLY",
           "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\nPOST /sim/alerts/{id}/transition\n",
           rts, files={"a.md": "POST /sim/alerts/{id}/transition 见 A-05-2\n"})
    expect("路由已注册但文档没写 → 必红", "E_REST_CODE_ONLY",
           "GET /alerts\nPOST /tasks/{batch}/send\n",
           rts + [{"method": "GET", "path": "/internal/debug"}])
    expect("路径存在但方法不同 → 必红", "E_REST_METHOD_MISMATCH",
           "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\nDELETE /alerts\n", rts)
    expect("台账称未发布但路由已存在 → 必红", "E_REST_LEDGER_STALE",
           "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\n"
           "POST /sim/alerts/{id}/transition\n", rts,
           ledger=[{"method": "POST", "path": "/sim/alerts/{id}/transition", "reason": "二期 P2",
                    "ref": "A-05-2"}, {"method": "GET", "path": "/alerts", "reason": "延迟", "ref": "A-05-2"}],
           files={"a.md": "POST /sim/alerts/{id}/transition 见 A-05-2\n"})
    expect("台账引用查不到 → 必红", "E_REST_LEDGER_REF",
           "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\n"
           "POST /sim/alerts/{id}/transition\n", rts,
           ledger=[{"method": "POST", "path": "/sim/alerts/{id}/transition", "reason": "二期 P2",
                    "ref": "A-99-9"}],
           files={"a.md": "POST /sim/alerts/{id}/transition\n"})
    expect("台账条目缺 reason → 必红", "E_REST_LEDGER_REF",
           "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\n"
           "POST /sim/alerts/{id}/transition\n", rts,
           ledger=[{"method": "POST", "path": "/sim/alerts/{id}/transition", "ref": "A-05-2"}],
           files={"a.md": "POST /sim/alerts/{id}/transition 见 A-05-2\n"})
    expect("台账死条目（文档里没写过）→ 必红", "E_REST_LEDGER_UNMENTIONED",
           "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\n", rts,
           ledger=[{"method": "POST", "path": "/gone/{id}", "reason": "已废止", "ref": "A-05-2"}],
           files={"a.md": "引用 A-05-2\n"})
    expect_clean("台账合法 → 文档承诺的延迟端点不再算违规",
                 "GET /alerts\nPOST /tasks/{batch}/send\nGET /tasks/{batch}/payload\n"
                 "POST /sim/alerts/{id}/transition\n", rts,
                 ledger=[{"method": "POST", "path": "/sim/alerts/{id}/transition", "reason": "二期 P2",
                          "ref": "A-05-2"}],
                 files={"a.md": "POST /sim/alerts/{id}/transition 冻结于 A-05-2\n"})
    expect("根读错导致路由表为空 → 必红（哑门禁不得报绿）", "E_REST_BLIND_ROUTES",
           "GET /alerts\n", [])
    expect("文档里一条端点都没匹配到 → 必红（读面失效不是全绿）", "E_REST_BLIND_DOCS",
           "这一篇只讲部署，没有相邻的方法词。\n", rts)

    n += 1
    if not routes(Path(__file__).resolve().parents[2]):
        bad.append("selftest：真实仓库路由表为空 → 读取面失效")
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
    n += 1
    if not documented(Path(__file__).resolve().parents[2]):
        bad.append("selftest：真实文档端点表为空 → 扫描面失效")
    release()
    return bad, n, len(rts)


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
        print("REST-CONTRACT %s cases=%d violations=%d" % ("FAIL" if bad else "PASS", cases, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    if mode == "check":
        root = Path(argv[2]) if len(argv) > 2 else Path(__file__).resolve().parents[2]
        bad, st = check(root)
        print("REST-CONTRACT %s routes=%d doc_hits=%d doc_pairs=%d ledger=%d files=%d violations=%d"
              % ("FAIL" if bad else "OK", st["routes"], st["doc_hits"], st["doc_pairs"], st["ledger"],
                 st["files"], len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
