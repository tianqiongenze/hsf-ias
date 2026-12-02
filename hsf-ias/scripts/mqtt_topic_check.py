#!/usr/bin/env python3
"""MQTT 主题面的三方核对（纯离线只读，不 import 服务、不连 broker、不发报文，也不写仓库内文件）。

`docs/28` G-17 记录的 REST/GraphQL 之外的最后一块契约面是 MQTT 主题面：此前没有任何命令核对过
「文档写过的主题」与「代码里的主题常量」「mosquitto 实际放行的 ACL pattern」三者是否一致。
主题面与 REST 面的差别在于它有**第三个真相来源**——broker 授权文件：代码有常量但 ACL 没放开，
等于上线了一个发不出去的主题；ACL 放开了但代码和文档都没有，等于白给一条授权通道。因此本工具读三面：

- 代码面：`hsf-ias/services/**` 里名字含 TOPIC 的字符串常量（AST 实读，值为斜杠路径才算主题模板；
  `hsf.project.created` 一类点分领域事件名属另一张面，由 `docs/03` §4.7 字典冻结，本工具不冒充覆盖）。
- 授权面：`hsf-ias/k8s/30-mqtt.yaml` 的 `acl` 键里 `topic|pattern` + `read|write|readwrite` 行（注释行不算；
  `$SYS/…` 行属 broker 内部面，计入授权面统计 `acl_sys`，但不参与命名空间与陈旧判定）。
- 文档面：`README.md` + `docs/*.md` + `docs/adr/*.md` + `hsf-ias/services/*/README.md` 里的 `hsf/…/…` 形串。

判定：

- `E_MQTT_DOC_ONLY`：文档写过某主题，代码模板与 ACL 都不覆盖，且未登记在台账里（对外承诺了一个不存在的通道）。
  两个入口可以免除它，但两者本身都要被审：契约里把命名空间声明为 `acl: closed`（声明即"文档有、通道未落地"
  的单一来源，随后由 `E_MQTT_CLOSED_CLAIM` 管住文档措辞），或台账条目 `kind: not-a-topic`
  （该条目同时豁免这条假主题与它带出的第二段命名空间，免得台账变成越补越红的洞）。
- `E_MQTT_CODE_ONLY`：代码里有主题模板，全部文档一次都没写过（上线了没人知道的通道）。
- `E_MQTT_ACL_UNMATCHED`：`acl: open` 命名空间下的代码模板没有任何 ACL pattern 能匹配（真机连得上也发不出去）。
- `E_MQTT_ACL_STALE`：某条 ACL pattern 在代码模板与文档主题里都匹配不到东西（放行了没人用的通道）。
- `E_MQTT_ACL_OPEN_CONTRADICTION`：契约里声明 `acl: closed` 的命名空间，ACL 里却出现可匹配它的 read/write 行
  （= 声明与授权不一致，正是 `hsf/cmd` 下行最不该出现的形态）。
- `E_MQTT_NS_UNDECLARED`：代码/ACL/文档任一面出现了未在契约里声明的第二段命名空间。
- `E_MQTT_NS_DEAD`：契约声明的命名空间三面皆无证据（死声明）。
- `E_MQTT_CLOSED_CLAIM`：文档某行出现 `acl: closed` 命名空间的主题，却没有关闭标记（预留/不放开/冻结/仅…）
  ——把「影子层不得被读成已上线」钉成退出码。
- `E_MQTT_LEDGER_REF`：台账条目缺 `reason`/`ref`，或 `ref` 在文档里查不到（= 编造豁免）。
- `E_MQTT_LEDGER_UNUSED`：台账条目已无必要（文档里没写过该主题，或代码/ACL 已覆盖它）。
- `E_MQTT_BLIND_CODE` / `E_MQTT_BLIND_DOCS` / `E_MQTT_BLIND_ACL`：任一读取面为空即红。
  第十三轮的口径：`violations=0` 只有在三面都非空时才有意义，扫不到东西的门禁不得报绿。

文档面分词有三条**正向**排除规则（不是文件名黑名单，命中理由会随统计打印）：
① 去掉首段后能在仓库里解析到真实目录/文件的串 = 文件路径（`hsf/docs/04`）；
② 末段带已知源码/文档后缀 = 文件路径（`hsf/services/iot/app/mqtt_sub.py`）；
③ 只有两段的串 = 命名空间词而非主题模板（`hsf/sensor`），仅计入命名空间证据。
被排除的串仍会计数打印，排除规则失效时（0 命中）由 `E_MQTT_BLIND_DOCS` 兜住。

用法: mqtt_topic_check.py [check [仓库根]] | [selftest] | [--help]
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
USAGE = "用法: mqtt_topic_check.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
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


REL = "hsf-ias"
SERVICES_REL = (REL, "services")
ACL_REL = (REL, "k8s", "30-mqtt.yaml")
CONTRACT_REL = (REL, "contracts", "mqtt_surface.json")
DOC_GLOBS = ("README.md", "docs/*.md", "docs/adr/*.md", "hsf-ias/services/*/README.md")

TOPIC_RE = re.compile(r"hsf(?:/[A-Za-z0-9_{}%+<>#\.\-]{1,48}){1,8}")
EXT_RE = re.compile(r"\.(md|rst|py|pyc|yaml|yml|json|sql|sh|ps1|bat|txt|toml|ini|cfg|go|js|jsx|ts|tsx|vue|css|html|"
                    r"csv|tsv|log|lock|env|exe|dll|so|bin|img|deb|rpm|jar|war|whl|zip|gz|tar|pdf|docx|xlsx|pptx|"
                    r"png|jpg|jpeg|gif|svg|woff2?|mod|sum)$", re.I)
ONE_LEVEL = re.compile(r"^(?:\{[^}]*\}|<[^<>]*>|%[uU]|\+|\.\.\.|x|X)$")
ACL_RE = re.compile(r"^\s*(topic|pattern)\s+(read|write|readwrite)\s+(\S+)\s*$")
USER_RE = re.compile(r"^\s*user\s+(\S+)")
CLOSE_MARK = re.compile(r"预留|不实现|不放开|不放行|不接入|不开|未开放|仅命名|恒关|关闭|冻结|待|废止|不订阅|不得|"
                        r"维持|影子|Proposed|ACTUATION_ACCEPTED")


def shape(token: str) -> tuple:
    """把主题串规范成层级元组：`#`→多元通配，单层通配（`+`/`{x}`/`<x>`/`%u`/`...`）→ONE，其余原样。"""
    out = []
    for seg in [s for s in token.split("/") if s != ""]:
        if seg == "#":
            out.append("#")
        elif ONE_LEVEL.match(seg):
            out.append("+")
        else:
            out.append(seg)
    return tuple(out)


def mqtt_match(pattern: tuple, topic: tuple) -> bool:
    if "#" in pattern[:-1]:
        return False
    if pattern and pattern[-1] == "#":
        head = pattern[:-1]
        return len(topic) >= len(head) and all(a == b or a == "+" for a, b in zip(head, topic))
    return len(pattern) == len(topic) and all(a == b or a == "+" for a, b in zip(pattern, topic))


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


def is_repo_path(root: Path, token: str) -> bool:
    """正向判定「这是仓库里的路径」：去掉首段（仓库目录名 hsf）后逐级解析到真实目录/文件即成立。"""
    parts = token.split("/")
    if parts[0] != "hsf":
        return False
    rel = parts[1:]
    for i in range(1, len(rel) + 1):
        cand = root.joinpath(*rel[:i])
        if cand.exists():
            return True
    return False


def classify(root: Path, token: str) -> str:
    """返回 keep / path / ext / namespace 四类之一，供统计与排除审计。"""
    if is_repo_path(root, token):
        return "path"
    if EXT_RE.search(token.split("/")[-1]):
        return "ext"
    if len([s for s in token.split("/") if s]) < 3:
        return "namespace"
    return "keep"


def doc_topics(root: Path) -> tuple:
    hits, dropped = [], {"path": set(), "ext": set(), "namespace": set()}
    for f in doc_files(root):
        for lineno, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in TOPIC_RE.finditer(line):
                tok = m.group(0).rstrip("/.-")
                kind = classify(root, tok)
                if kind == "keep":
                    hits.append({"topic": tok, "segs": shape(tok), "ns": tok.split("/")[1],
                                 "where": "%s:%d" % (f.name, lineno), "line": line.strip()})
                else:
                    dropped[kind].add(tok)
    return hits, dropped


def code_templates(root: Path) -> tuple:
    """AST 读取名字含 TOPIC 的常量：斜杠串→主题模板，点分串→领域事件名（另一张面，单独返回）。"""
    topics, events, ns_roots = [], [], []
    svc = root.joinpath(*SERVICES_REL)
    for py in sorted(svc.rglob("*.py")) if svc.is_dir() else []:
        if "tests" in py.parts or "__pycache__" in py.parts:
            continue
        rel = py.relative_to(svc)
        try:
            tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                val = node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names = [node.target.id]
                val = node.value
            else:
                continue
            if val is None or not any("TOPIC" in n.upper() for n in names):
                continue
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                text = val.value
            elif isinstance(val, ast.JoinedStr):
                text = "".join(str(x.value) if isinstance(x, ast.Constant) else "{x}" for x in val.values)
            elif isinstance(val, ast.Tuple):
                text = "/".join(str(x.value) for x in val.elts if isinstance(x, ast.Constant))
            else:
                continue
            if not text.startswith("hsf"):
                continue
            is_ns_root = isinstance(val, ast.Tuple)
            for n in names:
                item = {"name": n, "topic": text, "segs": shape(text),
                        "ns": (text.split("/") + [""])[1] if "/" in text else text.split(".")[0],
                        "service": rel.parts[0], "where": "%s/%s:%d" % (rel.parts[0], py.name, node.lineno)}
                if is_ns_root:
                    ns_roots.append(item)
                elif "/" in text and len(item["segs"]) >= 2:
                    topics.append(item)
                elif "." in text:
                    events.append(item)
    return topics, events, ns_roots


def acl_patterns(root: Path) -> list:
    out, cur = [], None
    p = root.joinpath(*ACL_REL)
    if not p.is_file():
        return out
    for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.strip().startswith("#"):
            continue
        um = USER_RE.match(line)
        if um:
            cur = um.group(1)
            continue
        am = ACL_RE.match(line)
        if am:
            pat = am.group(3)
            out.append({"kind": am.group(1), "access": am.group(2), "pattern": pat, "user": cur,
                        "segs": shape(pat), "ns": (pat.split("/") + [""])[1], "hsf": pat.startswith("hsf/"),
                        "where": "%s:%d" % (ACL_REL[-1], lineno)})
    return out


def load_contract(root: Path) -> dict:
    p = root.joinpath(*CONTRACT_REL)
    if not p.is_file():
        return {"namespaces": [], "entries": []}
    return json.loads(p.read_text(encoding="utf-8"))


def docs_text(root: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in doc_files(root))


def check(root: Path) -> tuple:
    docs, dropped = doc_topics(root)
    topics, events, ns_roots = code_templates(root)
    acl = acl_patterns(root)
    contract = load_contract(root)
    nss = {n.get("ns"): n for n in contract.get("namespaces", []) if n.get("ns")}
    ledger = contract.get("entries", [])
    text = docs_text(root)
    bad = []

    # 台账里 kind=not-a-topic 的条目：既豁免该串本身，也豁免它带出的第二段命名空间
    # （否则一条假主题会连环触发 NS_UNDECLARED，把台账变成越补越红的洞）。
    exempt_ns = {e.get("topic", "").split("/")[1] for e in ledger
                 if e.get("kind") == "not-a-topic" and len(e.get("topic", "").split("/")) > 1}
    # —— 命名空间声明面 ——
    observed = ({t["ns"] for t in topics} | {a["ns"] for a in acl if a["hsf"]}
                | {d["ns"] for d in docs if d["ns"] not in exempt_ns} | {e["ns"] for e in ns_roots})
    for ns in sorted(observed):
        if ns and ns not in nss:
            bad.append("E_MQTT_NS_UNDECLARED `%s/%s/…` 出现在代码/ACL/文档任一面，但未登记在 %s 的 namespaces 里"
                       % ("hsf", ns, "/".join(CONTRACT_REL)))
    for ns, decl in nss.items():
        if ns not in observed:
            bad.append("E_MQTT_NS_DEAD %s 声明的命名空间 `%s/%s` 在代码模板、ACL、文档主题中皆无证据（死声明）"
                       % ("/".join(CONTRACT_REL), "hsf", ns))

    # —— 文档 ↔ 代码 ——
    covered_code = set()
    for d in docs:
        hit = [t for t in topics if mqtt_match(t["segs"], d["segs"]) or mqtt_match(d["segs"], t["segs"])]
        hit_acl = [a for a in acl if a["hsf"] and mqtt_match(a["segs"], d["segs"])]
        led = [e for e in ledger if shape(e.get("topic", "")) == d["segs"]]
        if hit:
            covered_code.update(id(t) for t in hit)
        reserved = bool(nss.get(d["ns"])) and nss[d["ns"]].get("acl") == "closed"
        if hit or hit_acl or led or reserved:
            continue
        bad.append("E_MQTT_DOC_ONLY `hsf/%s/…` 文档写过（%s）但代码模板与 ACL 均不覆盖，且未登记 %s"
                   % (d["ns"], d["where"], "/".join(CONTRACT_REL)))
    for t in topics:
        if id(t) in covered_code:
            continue
        if not any(mqtt_match(t["segs"], d["segs"]) or mqtt_match(d["segs"], t["segs"]) for d in docs):
            bad.append("E_MQTT_CODE_ONLY `%s`（%s，常量 %s）已存在于代码但全部文档未写过"
                       % (t["topic"], t["where"], t["name"]))

    # —— ACL ↔ 代码/文档 ——
    for t in topics:
        decl = nss.get(t["ns"]) or {}
        if decl.get("acl") != "open":
            continue
        need = "read" if ("FILTER" in t["name"].upper() or "SUB" in t["name"].upper()) else "write"
        cover = [a for a in acl if a["access"] in (need, "readwrite") and mqtt_match(a["segs"], t["segs"])]
        if not cover:
            bad.append("E_MQTT_ACL_UNMATCHED 代码模板 `%s`（%s）需要 %s 权限，但 %s 中没有匹配它的 ACL pattern"
                       % (t["topic"], t["where"], need, "/".join(ACL_REL)))
    for a in acl:
        if not a["hsf"]:
            continue
        if not any(mqtt_match(a["segs"], t["segs"]) for t in topics) and not any(mqtt_match(a["segs"], d["segs"]) for d in docs):
            bad.append("E_MQTT_ACL_STALE ACL %s %s（user=%s，%s）在代码模板与文档主题里都匹配不到东西"
                       % (a["access"], a["pattern"], a["user"], a["where"]))
    for ns, decl in nss.items():
        if decl.get("acl") != "closed":
            continue
        open_rows = [a for a in acl if a["hsf"] and mqtt_match(a["segs"], shape("hsf/%s/#" % ns))]
        if open_rows:
            bad.append("E_MQTT_ACL_OPEN_CONTRADICTION 契约声明 `%s/%s` 为 acl=closed（%s），但 ACL 实际存在 %s 行：%s"
                       % ("hsf", ns, decl.get("ref", "?"), ", ".join(sorted({a["access"] for a in open_rows})),
                          ", ".join(a["where"] for a in open_rows)))

    # —— 关闭态命名空间的文档口径 ——
    for ns, decl in nss.items():
        if decl.get("acl") != "closed":
            continue
        for d in docs:
            if d["ns"] != ns:
                continue
            if not CLOSE_MARK.search(d["line"]):
                bad.append("E_MQTT_CLOSED_CLAIM 文档 %s 写了 acl=closed 的主题 `hsf/%s/…` 却无关闭标记"
                           "（预留/不实现/不放开/恒关/冻结），易被读成已上线：\"%s\""
                           % (d["where"], ns, d["line"][:80]))

    # —— 台账自身 ——
    for e in ledger:
        tok = e.get("topic", "")
        if not (e.get("reason") or "").strip():
            bad.append("E_MQTT_LEDGER_REF `%s` 台账条目缺 reason（豁免必须写理由）" % tok)
        ref = (e.get("ref") or "").strip()
        if not ref or ref not in text:
            bad.append("E_MQTT_LEDGER_REF `%s` 台账引用 %r 在文档中查不到（不得凭空造豁免）" % (tok, ref))
        mentioned = any(shape(tok) == d["segs"] for d in docs)
        if not mentioned:
            bad.append("E_MQTT_LEDGER_UNUSED `%s` 台账条目在文档中已无对应主题写法（死条目）" % tok)
        if mentioned and (any(mqtt_match(shape(tok), t["segs"]) or mqtt_match(t["segs"], shape(tok)) for t in topics)
                          or any(a["hsf"] and mqtt_match(a["segs"], shape(tok)) for a in acl)):
            bad.append("E_MQTT_LEDGER_UNUSED `%s` 台账称例外，但代码模板或 ACL 已覆盖它（应删条目）" % tok)

    # —— 门禁自己 ——
    if not topics:
        bad.append("E_MQTT_BLIND_CODE %s 下一个含 TOPIC 的斜杠主题常量都没读到（仓库根传错？服务树搬家？）"
                   % root.joinpath(*SERVICES_REL))
    if not docs:
        bad.append("E_MQTT_BLIND_DOCS 扫了 %d 个文档却一条 `hsf/x/y` 主题都没匹配到（正则失效？文档改格式？"
                   "排除规则过严？），读面失效不等于契约全对" % len(doc_files(root)))
    if not acl:
        bad.append("E_MQTT_BLIND_ACL %s 里没读到任何 topic|pattern 授权行（清单搬家？格式改动？），"
                   "没有授权面的核对是空转" % "/".join(ACL_REL))

    stats = {"topics": len(topics), "events": len(events), "acl": len(acl),
             "acl_sys": len(acl) - len([a for a in acl if a["hsf"]]),
             "doc_topics": len(docs), "doc_pairs": len({d["ns"] for d in docs}),
             "namespaces": len(nss), "ledger": len(ledger), "files": len(doc_files(root)),
             "ns_roots": len(ns_roots),
             "dropped": sum(len(v) for v in dropped.values())}
    return bad, stats


def sandbox(root_files: dict, acl_text: str, contract: dict, extra: dict = None) -> Path:
    """合成仓库：docs/README + services/demo/app/m.py（TOPIC 常量）+ k8s/30-mqtt.yaml + contracts/。"""
    root = Path(tempfile.mkdtemp())
    BOXES.append(root)
    (root / "docs").mkdir(parents=True)
    (root / "README.md").write_text(root_files.get("README.md", ""), encoding="utf-8")
    for name, body in (extra or {}).items():
        (root / "docs" / name).write_text(body, encoding="utf-8")
    sdir = root.joinpath(*SERVICES_REL, "demo", "app")
    sdir.mkdir(parents=True)
    (sdir / "m.py").write_text("".join('TOPIC_%s = "%s"\n' % (k.upper(), v)
                                       for k, v in root_files.get("topics", {}).items()), encoding="utf-8")
    kdir = root / REL / "k8s"
    kdir.mkdir(parents=True)
    (kdir / "30-mqtt.yaml").write_text(acl_text, encoding="utf-8")
    cdir = root / REL / "contracts"
    cdir.mkdir(parents=True)
    (cdir / "mqtt_surface.json").write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
    return root


def acl_of(*rows) -> str:
    return "\n".join(list(rows) + [""])


NS_SENSOR = {"ns": "sensor", "acl": "open", "reason": "二期唯一上行数据主题", "ref": "ADR-HSF-018"}
NS_CMD = {"ns": "cmd", "acl": "closed", "reason": "仅预留命名，ACL 未放开", "ref": "ADR-HSF-030"}
# 基线契约只声明有证据的命名空间：第十三轮口径同样适用于夹具——声明了却没证据，就该被 NS_DEAD 抓住。
BASE_CONTRACT = {"namespaces": [NS_SENSOR], "entries": []}
CMD_CONTRACT = {"namespaces": [NS_SENSOR, NS_CMD], "entries": []}
BASE_TOPICS = {"fmt": "hsf/sensor/{deviceCode}/{metric}", "filter": "hsf/sensor/+/+"}
BASE_ACL = acl_of("user hsf-sim", "topic write hsf/sensor/#", "user hsf-iot", "topic read hsf/sensor/#")


def selftest() -> tuple:
    bad = []
    n = 0

    def expect(label, want_code, files, acl_text, contract, extra=None):
        nonlocal n
        n += 1
        found, _ = check(sandbox(files, acl_text, contract, extra))
        if not any(want_code in b for b in found):
            bad.append("selftest %s：期望 %s，实得 %s" % (label, want_code, found or ["<无违规>"]))

    def expect_clean(label, files, acl_text, contract, extra=None):
        nonlocal n
        n += 1
        found, st = check(sandbox(files, acl_text, contract, extra))
        if found:
            bad.append("selftest %s：期望无违规，实得 %s（stats=%s）" % (label, found, st))

    base_docs = "主题表 `hsf/sensor/{deviceCode}/{metric}` 与订阅 `hsf/sensor/+/+`\n"
    base_files = {"README.md": base_docs, "topics": BASE_TOPICS}

    expect_clean("基线：文档/代码/ACL 三面一致 → 绿", base_files, BASE_ACL, BASE_CONTRACT)
    expect("文档承诺了不存在的主题（hsf/data）→ 必红", "E_MQTT_DOC_ONLY",
           {"README.md": base_docs + "上行 `hsf/data/#`\n", "topics": BASE_TOPICS}, BASE_ACL,
           {"namespaces": [NS_SENSOR], "entries": []})
    expect("代码模板文档没写 → 必红", "E_MQTT_CODE_ONLY",
           {"README.md": base_docs, "topics": dict(BASE_TOPICS, cmd="hsf/cmd/{deviceCode}/{action}")},
           BASE_ACL, CMD_CONTRACT)
    expect("open 命名空间的代码模板无 ACL 覆盖 → 必红", "E_MQTT_ACL_UNMATCHED",
           base_files, acl_of("user hsf-sim", "topic write hsf/other/#"), BASE_CONTRACT)
    expect("ACL 放行了没人用的主题 → 必红", "E_MQTT_ACL_STALE",
           base_files, acl_of("user hsf-sim", "topic write hsf/sensor/#",
                              "topic read hsf/sensor/#", "topic readwrite hsf/legacy/#"), BASE_CONTRACT)
    expect("声明 closed 但 ACL 实际放开 → 必红", "E_MQTT_ACL_OPEN_CONTRADICTION",
           {"README.md": base_docs + "`hsf/cmd/{deviceCode}/{action}` 仅预留命名，不实现\n",
            "topics": dict(BASE_TOPICS, cmd="hsf/cmd/{deviceCode}/{action}")},
           acl_of("user hsf-sim", "topic write hsf/sensor/#", "topic read hsf/sensor/#",
                  "user hsf-ops", "topic write hsf/cmd/#"), CMD_CONTRACT)
    expect("未声明的命名空间 → 必红", "E_MQTT_NS_UNDECLARED",
           {"README.md": base_docs + "`hsf/telemetry/{deviceCode}` 仅预留命名\n", "topics": BASE_TOPICS},
           BASE_ACL, BASE_CONTRACT)
    expect("死命名空间声明 → 必红", "E_MQTT_NS_DEAD",
           base_files, BASE_ACL,
           {"namespaces": BASE_CONTRACT["namespaces"] + [
               {"ns": "gone", "acl": "closed", "reason": "已废止", "ref": "ADR-HSF-018"}], "entries": []})
    expect("closed 主题在文档里无关闭标记 → 必红", "E_MQTT_CLOSED_CLAIM",
           {"README.md": base_docs + "`hsf/cmd/{deviceCode}/{action}` 平台可直接下发\n",
            "topics": dict(BASE_TOPICS, cmd="hsf/cmd/{deviceCode}/{action}")},
           BASE_ACL, CMD_CONTRACT)
    expect_clean("closed 主题带预留标记 → 绿（hsf/cmd 现状）",
                 {"README.md": base_docs + "| `hsf/cmd/{deviceCode}/{action}` | 仅预留命名，不实现 |\n",
                  "topics": dict(BASE_TOPICS, cmd="hsf/cmd/{deviceCode}/{action}")},
                 BASE_ACL, CMD_CONTRACT)
    expect_clean("契约声明 acl=closed 的命名空间 = 文档有、通道未落地的单一来源（不必再进台账）",
                 {"README.md": base_docs + "| `hsf/telemetry/{deviceCode}` | 仅预留命名，不实现 |\n",
                  "topics": BASE_TOPICS}, BASE_ACL,
                 {"namespaces": [NS_SENSOR, {"ns": "telemetry", "acl": "closed", "reason": "仅预留命名",
                                             "ref": "ADR-HSF-018"}], "entries": []})
    expect_clean("台账 kind=not-a-topic 同时豁免假主题与它带出的命名空间",
                 {"README.md": base_docs + "passwd 用户名简写：`hsf/pass-user/a/b`（引用 ADR-HSF-018）\n",
                  "topics": BASE_TOPICS}, BASE_ACL,
                 {"namespaces": [NS_SENSOR],
                  "entries": [{"topic": "hsf/pass-user/a/b", "kind": "not-a-topic",
                               "reason": "用户名列表简写，非主题", "ref": "ADR-HSF-018"}]})
    expect("台账条目缺 reason → 必红", "E_MQTT_LEDGER_REF",
           {"README.md": base_docs + "`hsf/other/x/y`\n", "topics": BASE_TOPICS}, BASE_ACL,
           dict(BASE_CONTRACT, entries=[{"topic": "hsf/other/x/y", "ref": "ADR-HSF-018"}]))
    expect("台账引用查不到 → 必红", "E_MQTT_LEDGER_REF",
           {"README.md": base_docs + "`hsf/other/x/y`\n", "topics": BASE_TOPICS}, BASE_ACL,
           dict(BASE_CONTRACT, entries=[{"topic": "hsf/other/x/y", "reason": "外呼", "ref": "ADR-HSF-099"}]))
    expect("台账死条目 → 必红", "E_MQTT_LEDGER_UNUSED",
           {"README.md": base_docs, "topics": BASE_TOPICS}, BASE_ACL,
           dict(BASE_CONTRACT, entries=[{"topic": "hsf/other/x/y", "reason": "外呼", "ref": "ADR-HSF-018"}]))
    expect("台账称例外但代码已覆盖 → 必红", "E_MQTT_LEDGER_UNUSED",
           {"README.md": base_docs + "`hsf/sensor/A/B`\n", "topics": BASE_TOPICS}, BASE_ACL,
           dict(entries=[{"topic": "hsf/sensor/A/B", "reason": "外呼", "ref": "ADR-HSF-018"}],
                namespaces=BASE_CONTRACT["namespaces"] + [
                    {"ns": "other", "acl": "closed", "reason": "占位", "ref": "ADR-HSF-018"}]))
    expect_clean("台账合法豁免 → 文档承诺的外呼主题不再算违规",
                 {"README.md": base_docs + "`hsf/other/x/y` 属上级平台外呼通道，HSF 侧不实现，引用 ADR-HSF-018\n",
                  "topics": BASE_TOPICS}, BASE_ACL,
                 dict(BASE_CONTRACT, entries=[{"topic": "hsf/other/x/y", "reason": "上级外呼通道",
                                               "ref": "ADR-HSF-018"}],
                      namespaces=BASE_CONTRACT["namespaces"] + [
                          {"ns": "other", "acl": "closed", "reason": "仅外呼引用", "ref": "ADR-HSF-018"}]))
    expect("仓库路径串不得当主题（hsf/docs/04）→ 绿面但命名空间不误报", "E_MQTT_BLIND_DOCS",
           {"README.md": "见 `hsf/docs/04-数据架构.md` 与 `hsf-ias/services/iot/app/mqtt_sub.py`\n",
            "topics": BASE_TOPICS}, BASE_ACL, BASE_CONTRACT)
    expect("代码面为空 → 必红（哑门禁不得报绿）", "E_MQTT_BLIND_CODE",
           {"README.md": base_docs, "topics": {}}, BASE_ACL, BASE_CONTRACT)
    expect("ACL 面为空 → 必红", "E_MQTT_BLIND_ACL", base_files, "# 没有授权行\n", BASE_CONTRACT)
    expect_clean("$SYS 授权行属 broker 内部面：不得算 hsf 命名空间、也不得算陈旧 ACL",
                 base_files, acl_of("user hsf-sim", "topic write hsf/sensor/#", "topic read hsf/sensor/#",
                                    "topic read $SYS/broker/#"), BASE_CONTRACT)

    n += 1  # 夹具自身也要有非空断言：合成仓库写歪了路径时，17 条用例会在同一个错误前提上一齐变绿
    box = sandbox(base_files, BASE_ACL, BASE_CONTRACT)
    if not acl_patterns(box) or not load_contract(box).get("namespaces"):
        bad.append("selftest：合成仓库的 ACL/契约读取面为空 → 夹具路径写歪（哑夹具比哑门禁更隐蔽）")
    n += 1
    box = sandbox(base_files, BASE_ACL, BASE_CONTRACT)
    (box.joinpath(*SERVICES_REL) / "demo" / "app" / "m.py").write_text("\n".join([
        'TOPIC_PREFIX = ("hsf", "sensor")',
        'TOPIC_CREATED = "hsf.project.created"', ""]), encoding="utf-8")
    tp, ev, nr = code_templates(box)
    if [t["topic"] for t in tp] or [e["topic"] for e in ev] != ["hsf.project.created"] \
            or [x["topic"] for x in nr] != ["hsf/sensor"]:
        bad.append("selftest 元组前缀/点分事件名归类失效：topics=%s events=%s ns=%s"
                   % (tp, ev, nr))
    n += 1
    real = Path(__file__).resolve().parents[2]
    real_topics, real_events, real_ns = code_templates(real)
    if not real_topics or not real_events or not real_ns:
        bad.append("selftest：真实仓库主题模板/事件名/命名空间前缀任一为空 → 读取面失效")
    n += 1
    if not acl_patterns(real):
        bad.append("selftest：真实仓库 ACL 为空 → 授权面失效")
    n += 1
    if not doc_topics(real)[0]:
        bad.append("selftest：真实文档主题表为空 → 扫描面失效")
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
    if classify(real, "hsf/sensor") != "namespace" or classify(real, "hsf/docs/adr") not in ("path", "namespace"):
        bad.append("selftest：分词排除规则（命名空间/仓库路径）与预期不符")
    n += 1
    if mqtt_match(shape("hsf/sensor/#"), shape("hsf/sensor/A/B")) is False:
        bad.append("selftest：`#` 通配语义失效")
    release()
    return bad, n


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
        bad, cases = selftest()
        print("MQTT-TOPIC %s cases=%d violations=%d" % ("FAIL" if bad else "PASS", cases, len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    if mode == "check":
        root = Path(argv[2]) if len(argv) > 2 else Path(__file__).resolve().parents[2]
        bad, st = check(root)
        print("MQTT-TOPIC %s topics=%d events=%d ns_roots=%d acl=%d acl_sys=%d doc_hits=%d "
              "namespaces=%d doc_pairs=%d ledger=%d files=%d dropped=%d violations=%d"
              % ("FAIL" if bad else "OK", st["topics"], st["events"], st["ns_roots"], st["acl"],
                 st["acl_sys"], st["doc_topics"], st["namespaces"], st["doc_pairs"], st["ledger"],
                 st["files"], st["dropped"], len(bad)))
        for b in bad:
            print("  " + b)
        return 1 if bad else 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
