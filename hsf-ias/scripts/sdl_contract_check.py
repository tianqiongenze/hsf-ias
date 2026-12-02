"""SDL 契约一致性门禁：docs/05 已发布 SDL ↔ 子图实际打印 schema 必须一致。

动机（第七轮，`docs/25` §17.10 / ADR-HSF-037）：`docs/05` 卷首冻结声明写明"**本文 SDL 即线上契约**（A-05-3）"，
但仓库此前没有任何机制保证文档里的 ```graphql 块与代码实际打印的 SDL 同步。首次盘点命中
`auditLogs(userId:)` 与 12 处 `page/size` 可空性漂移（文档 `ID`/`Int!` vs 代码 `String`/`Int`）——
按文档写客户端的接入方传 `userId: 42` 会被直接拒绝，属真实互操作缺陷而非文风问题。
实体侧的 `AuditLog.userId` 同型漂移在解析器补上单行写法（`expand_inline`）后才进入比较面，
这条时序本身就是"漏检比误报更危险"的实证，记录在 `docs/25` §17.10。

比较口径（有意不对称，四条都写在这里以免被当成漏检）：
- `Query`/`Mutation` 根字段：**双向穷尽**。文档声明但代码没有 → 漂移；代码发布但文档没写 → 漂移。
  唯一例外是联邦自动注入的 `_entities`/`_service`（计入白名单，不参与契约评审）。
- 其余 `type`（实体/分页载荷）：**只校验文档声明过的字段**（文档对实体是节选视图，
  例如省略 `@requires`/`@external` 说明列与内部字段；对实体做穷尽会把"文档没抄全"误报成漂移）。
- `enum`/`input`：**双向穷尽**（见 `parse_decls`）。客户端要 switch 取值、要按字段构造入参，
  节选视图无意义；`scalar _Any` 之类联邦内部声明由 `DECL_RE` 只匹配 `enum|input` 天然排除。
- 参数**默认值不参与比较**（文档只写类型与默认值语义），但**可空性参与比较**：
  strawberry 对带默认值的入参打印为 `Int! = 1`，文档若写 `Int` 即为漂移（客户端显式传 `null` 的行为不同）。

每个子图在**独立子进程**里打印 schema：各服务的模块名同为 `app.schema`，同进程导入会互相污染。

用法：python scripts/sdl_contract_check.py [check [--quiet]] | [selftest]   默认 check
退出码：0=一致，1=有漂移/空面，2=用法错误（多给的位置参数被静默忽略等于「传哪个仓库都绿」，
见 ADR-HSF-040/042/046，故一律 exit=2）。

selftest（第十九轮，ADR-HSF-046/G-21 收口）：四条比较口径此前从未机器自证——
  1. 根字段双向穷尽：文档有代码无（漂移）与代码有文档无（未评审发布）都必须命中；
  2. enum/input 穷尽 + 成员类型比较：多值/少值/类型不同各自变红；
  3. 实体节选视图：文档声明过的字段类型漂移命中，代码多出的字段不误报；
  4. 空比较面 fields=0 必红（扫不到字段的 drift=0 不是契约对齐）。
比较面走**同一组 parse/compare 函数**（不另写第二份判定——与 static_gate 第十八轮
「selftest 绿的是另一个门禁」同口径）；夹具把 `DOCS`/`code_block` 指到临时目录的合成文档
与合成子图（同进程 import，避免子进程开销），真实仓库仍由 `check` 每轮覆盖。
"""
import io
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]                       # hsf-ias
DOCS = ROOT.parent / "docs" / "05-GraphQL接口与集成设计.md"
SUBGRAPHS = ("iam", "land", "project", "facility")
ROOTS = ("Query", "Mutation")
FEDERATION_INTERNALS = {"_entities", "_service"}                 # 联邦注入，非人写契约
SIG_RE = re.compile(r"^ {2}(\w+)\s*(\((?:[^()]|\([^()]*\))*\))?\s*:\s*([^\n{]+?)\s*$", re.M)

# ── 命令面自述（第十九轮，G-21 收口 / ADR-HSF-046）───────────────────────────────
# 与其它门禁同一惯用法：模式清单、用法文案、参数界三处同源；doc_surface.py 的对账从这里读。
# check 的 --quiet 是旗标不是位置参数，故 ARG_SPEC 全部 (0, 0)。
USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [--quiet]", "selftest": ""}
ARG_SPEC = {"check": (0, 0), "selftest": (0, 0)}
USAGE = "用法: sdl_contract_check.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--quiet]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))


def arity_error(mode: str, extra: int) -> bool:
    """上界：多给的位置参数一律拒绝——被忽略的参数等于「传哪个仓库都绿」（ADR-HSF-040/042/046）。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


CHILD = """
import os, sys
os.environ.setdefault("JWT_SECRET", "sdl-contract-check")
os.environ.setdefault("SM4_FIELD_KEY", "0" * 32)
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
from app import schema as S
print(S.schema.as_str())
"""


INLINE_RE = re.compile(r"^type (\w+)[^\n{]*\{ ([^{}\n]*)\}\s*$", re.M)
FIELD_SPLIT_RE = re.compile(r"(\w+)\s*(\((?:[^()]|\([^()]*\))*\))?\s*:\s*"
                            r"([A-Za-z_][\w!()\[\] ]*?)(?=\s+\w+\s*(?:\(|:)|\s*$)")


def strip_comments(text):
    """去掉 GraphQL 行注释与**字段后置描述串**，只留类型形状。

    - `#` 行注释：文档习惯在字段后写编码规则说明（`code: String! # F+6位…`），不剥会被当成类型，产生 8 条假漂移。
    - 后置描述串：`areaMu: Float "亩"` 是合法 SDL，但 strawberry 打印时把描述放到字段**上一行**，
      两侧形状不同而语义相同，故一并剥掉。文档描述串内不含 `#`，整行截断安全。
    """
    text = re.sub(r"(?m)#.*$", "", text)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', "", text)


def expand_inline(block):
    """把 `type PartyPage { total: Int! page: Int! ... }` 这类单行写法展开成缩进行。

    文档的载荷类型习惯写成一行；不展开则这些类型的字段完全不在比较面内（漏检比误报更危险）。
    """
    def repl(m):
        lines = []
        for fm in FIELD_SPLIT_RE.finditer(m.group(2)):
            sig = fm.group(1) + (fm.group(2) or "") + ": " + fm.group(3).strip()
            lines.append("  " + re.sub(r"\s+", " ", sig))
        return "type %s {\n%s\n}" % (m.group(1), "\n".join(lines))

    return INLINE_RE.sub(repl, strip_comments(block))


def parse_types(block):
    """SDL 文本 → {TypeName: {field: (参数名→类型, 返回类型)}}，参数默认值剔除。

    本函数只看 `type`；`enum`/`input` 的取值与字段集合由 `parse_decls` 穷尽比较，
    根字段参数引用的枚举名在本函数内仍参与类型字符串比对。
    """
    out = {}
    for tname, body in re.findall(r"^type (\w+)[^\n{]*\{(.*?)\n\}", expand_inline(block), re.M | re.S):
        fields = {}
        for m in SIG_RE.finditer(body):
            args = {}
            raw = m.group(2) or ""
            for a in raw[1:-1].split(",") if raw else []:
                if ":" not in a:
                    continue
                an, at = a.split(":", 1)
                args[an.strip()] = re.split(r"\s*=\s*", at.strip())[0].strip()
            fields[m.group(1)] = (args, m.group(3).replace(" ", ""))
        out[tname] = fields
    return out


def doc_blocks():
    """按"## N. <svc> 子图"切段取段内第一个 ```graphql 围栏的原始 SDL 文本。

    不能"标题列表 zip 围栏列表"——文中 §7 REST、§11 映射示例、§12 事件 envelope 也带围栏，会错位。
    """
    out = {}
    for sec in re.split(r"(?m)^## ", io.open(DOCS, encoding="utf-8").read()):
        m = re.match(r"\d+\. (\w+) 子图", sec)
        if not m or m.group(1) not in SUBGRAPHS:
            continue
        fence = re.search(r"```graphql\n(.*?)\n```", sec, re.S)
        if not fence:
            continue
        out[m.group(1)] = fence.group(1)
    missing = [s for s in SUBGRAPHS if s not in out]
    if missing:
        raise SystemExit("SDL-CONTRACT FAIL 文档中找不到子图 SDL 块: %s" % ",".join(missing))
    return out


def code_block(svc):
    svc_root = ROOT / "services" / svc
    env = dict(os.environ, PYTHONIOENCODING="utf-8")   # 子图 SDL 含中文描述，Windows 默认 cp936 会让 utf-8 解码崩
    r = subprocess.run([sys.executable, "-c", CHILD, str(svc_root), str(ROOT / "services" / "common")],
                       capture_output=True, text=True, encoding="utf-8", env=env)
    if r.returncode != 0:
        raise SystemExit("SDL-CONTRACT FAIL 无法打印 %s 子图 SDL:\n%s" % (svc, r.stderr[-800:]))
    return r.stdout


def _sig(tname, fname, args, ret):
    a = ", ".join("%s: %s" % kv for kv in args.items())
    return "%s.%s(%s): %s" % (tname, fname, a, ret) if a else "%s.%s: %s" % (tname, fname, ret)


DECL_RE = re.compile(r"^(enum|input) (\w+)[^\n{]*\{(.*?)\}", re.M | re.S)
ENUM_VALUE_RE = re.compile(r"[A-Z][A-Z0-9_]+")


def parse_decls(block):
    """enum/input → {(kind, 名称): {成员: 类型}}（enum 的成员类型恒为空串）。

    比较口径与 `type` 不同，是**穷尽**的：枚举取值和入参字段是客户端要 switch / 构造的形状，
    节选视图没有意义——多一个值、少一个值、input 字段类型不同都会让照文档写的客户端出错。
    文档里枚举既有单行写法（`enum FacilityType { WELL … }`）也有分行写法，故统一按"花括号内
    全部大写标识符"取集合，与 strawberry 逐行打印的形态等价。
    """
    out = {}
    text = strip_comments(block)
    for kind, name, body in DECL_RE.findall(text):
        if kind == "enum":
            out[(kind, name)] = {v: "" for v in ENUM_VALUE_RE.findall(body)}
        else:
            # strawberry 对带默认值的入参打印为 `holderId: ID = null`，`=` 会截断 FIELD_SPLIT_RE
            # 的类型组从而整行漏读（首轮 9 条"文档声明但代码未实现"全是这种假漂移）；默认值
            # 不参与比较，故先剥掉。
            out[(kind, name)] = {m.group(1): m.group(3).replace(" ", "")
                                 for m in FIELD_SPLIT_RE.finditer(re.sub(r"=[^,}\n]+", "", body))}
    return out


def compare():
    drift, internals, checked, members = [], 0, 0, 0
    blocks = doc_blocks()
    for svc in SUBGRAPHS:
        code_blk, doc_blk = code_block(svc), blocks[svc]
        cd, dd = parse_types(code_blk), parse_types(doc_blk)
        for r in ROOTS:
            dd.setdefault(r, {})
        dd_decl, cd_decl = parse_decls(doc_blk), parse_decls(code_blk)
        for key in sorted(set(dd_decl) | set(cd_decl)):
            dm, cm = dd_decl.get(key, {}), cd_decl.get(key, {})
            kind, name = key
            if not cm:
                drift.append("%s: 代码中不存在文档声明的 %s %s" % (svc, kind, name))
                continue
            if not dm:
                drift.append("%s: %s %s 代码已发布但文档未声明（取值集合未经评审）" % (svc, kind, name))
                continue
            for mem in sorted(set(dm) | set(cm)):
                members += 1
                if mem not in cm:
                    drift.append("%s %s.%s.%s —— 文档声明但代码未实现" % (svc, kind, name, mem))
                elif mem not in dm:
                    drift.append("%s %s.%s.%s —— 代码已发布但文档未声明" % (svc, kind, name, mem))
                elif dm[mem] != cm[mem]:
                    drift.append("%s %s.%s.%s 字段类型 文档=%s 代码=%s"
                                 % (svc, kind, name, mem, dm[mem], cm[mem]))
        for tname in sorted(set(dd) | set(cd)):
            doc_f, code_f = dd.get(tname, {}), cd.get(tname, {})
            if tname in ROOTS:
                names = [n for n in sorted(set(doc_f) | set(code_f))
                         if not (tname == "Query" and n in FEDERATION_INTERNALS)]
                internals += sum(1 for n in set(doc_f) | set(code_f)
                                 if tname == "Query" and n in FEDERATION_INTERNALS)
                exhaustive = True
            else:
                names, exhaustive = sorted(doc_f), False   # 实体只校验文档声明过的字段
            if tname not in cd and doc_f:
                drift.append("%s: 代码中不存在文档声明的类型 %s" % (svc, tname))
                continue
            for fname in names:
                checked += 1
                if fname not in code_f:
                    drift.append("%s %s" % (svc, _sig(tname, fname, *doc_f[fname])
                                            + " —— 文档声明但代码未实现"))
                    continue
                if exhaustive and fname not in doc_f:
                    drift.append("%s %s —— 代码已发布但文档未声明（契约未评审）"
                                 % (svc, _sig(tname, fname, *code_f[fname])))
                    continue
                da, dr = doc_f[fname]
                ca, cr = code_f[fname]
                if dr != cr:
                    drift.append("%s.%s 返回类型 文档=%s 代码=%s" % (svc, tname + "." + fname, dr, cr))
                for an in sorted(set(da) | set(ca)):
                    if da.get(an) != ca.get(an):
                        drift.append("%s.%s(%s) 参数类型 文档=%s 代码=%s"
                                     % (svc, tname + "." + fname, an, da.get(an), ca.get(an)))
    return drift, internals, checked, members


def selftest() -> int:
    """四条比较口径的红→绿自证：全部走 parse_types/parse_decls/compare 同一条路径。

    夹具把模块级 `DOCS` 指到临时合成文档、`code_block` 换成读合成子图 SDL 的替身——
    compare() 只依赖这两面，所以「selftest 绿的是另一个门禁」不可能发生（第十八轮口径）。
    """
    import contextlib
    bad, cases = [], 0
    saved_docs, saved_code_block = DOCS, code_block
    try:
        def fixture_compare(doc_sdl: str, code_sdl: str):
            """把两面都换成夹具后跑 compare()，返回 (drift, internals, checked, members)。

            夹具文档按 SUBGRAPHS 逐子图复制同一段 SDL——compare() 按子图切段，缺一段即
            `doc_blocks()` 的「找不到子图 SDL 块」守卫先红，那不是本用例要证明的判定。
            """
            with tempfile.TemporaryDirectory(prefix="sdl-box-") as td:
                blocks = "\n\n".join("## %d. %s 子图\n\n```graphql\n%s```\n"
                                     % (i + 1, svc, doc_sdl)
                                     for i, svc in enumerate(SUBGRAPHS))
                docs = Path(td) / "05-GraphQL接口与集成设计.md"
                docs.write_text(blocks, encoding="utf-8")
                globals()["DOCS"] = docs
                globals()["code_block"] = lambda svc: code_sdl
                return compare()

        def expect(label, want_sub, doc_sdl, code_sdl):
            nonlocal cases
            cases += 1
            drift, _i, checked, _m = fixture_compare(doc_sdl, code_sdl)
            if not any(want_sub in d for d in drift):
                bad.append("selftest %s：期望含 %r，实得 %s（fields=%d）"
                           % (label, want_sub, drift or ["<零漂移>"], checked))

        def expect_clean(label, doc_sdl, code_sdl):
            nonlocal cases
            cases += 1
            drift, _i, checked, _m = fixture_compare(doc_sdl, code_sdl)
            if drift:
                bad.append("selftest %s：期望零漂移，实得 %s" % (label, drift))

        GOLDEN = (
            "type Query {\n"
            "  plots(page: Int!, size: Int!): PlotPage!\n"
            "}\n\n"
            "type Mutation {\n"
            "  sendTask(input: TaskInput!): Task!\n"
            "}\n\n"
            "type PlotPage {\n"
            "  total: Int!\n"
            "  page: Int!\n"
            "  size: Int!\n"
            "  items: [Plot!]!\n"
            "}\n\n"
            "type Plot {\n"
            "  code: String!\n"
            "  areaMu: Float!\n"
            "}\n\n"
            "enum TaskKind { IRRIGATION FERTILIZATION }\n\n"
            "input TaskInput {\n"
            "  kind: TaskKind!\n"
            "  note: String\n"
            "}\n")

        expect_clean("基线：文档与代码逐字一致 → 零漂移", GOLDEN, GOLDEN)

        expect("根字段：文档有代码无 → 必红", "plots", 
               GOLDEN + "  ghostQuery: Int!\n", GOLDEN.replace("  plots(page: Int!, size: Int!): PlotPage!\n", ""))
        expect("根字段：代码有文档无 → 必红（未评审发布）", "sendTask",
               "type Query {\n  plots(page: Int!, size: Int!): PlotPage!\n}\n\n"
               "type Mutation {}\n", GOLDEN)
        expect("根字段：可空性漂移（PlotPage! vs PlotPage）→ 必红", "PlotPage",
               GOLDEN.replace("): PlotPage!", "): PlotPage"), GOLDEN)
        expect("实体字段：文档声明过的类型漂移（Float! vs String!）→ 必红", "areaMu",
               GOLDEN.replace("  areaMu: Float!\n", "  areaMu: String!\n"), GOLDEN)
        expect_clean("实体节选视图：代码多出的字段不误报", GOLDEN,
                     GOLDEN + "  extraInternal: Int\n")
        expect("enum：代码已发布但文档未声明（取值集合未经评审）→ 必红", "取值集合未经评审",
               GOLDEN, GOLDEN + "enum ExtraKind { OTHER }\n")
        expect("enum：文档声明但代码未实现 → 必红", "未实现",
               GOLDEN.replace("enum TaskKind { IRRIGATION FERTILIZATION }",
                              "enum TaskKind { IRRIGATION FERTILIZATION GHOST }"), GOLDEN)
        expect("input：成员类型漂移（String vs Int）→ 必红", "note",
               GOLDEN.replace("  note: String\n", "  note: Int\n"), GOLDEN)
        expect("input：代码已发布但文档未声明成员 → 必红", "文档未声明",
               GOLDEN, GOLDEN.replace("input TaskInput {\n",
                                      "input TaskInput {\n  extraField: Int\n"))

        cases += 1
        with tempfile.TemporaryDirectory(prefix="sdl-empty-") as td:
            docs = Path(td) / "05-GraphQL接口与集成设计.md"
            docs.write_text("## 1. iam 子图\n\n没有围栏。\n", encoding="utf-8")
            globals()["DOCS"] = docs
            globals()["code_block"] = saved_code_block
            try:
                doc_blocks()
                bad.append("selftest 空比较面：缺围栏的文档未触发 SystemExit——「扫不到字段的 "
                           "drift=0 不是契约对齐」的守卫失效")
            except SystemExit as exc:
                if "找不到子图 SDL 块" not in str(exc):
                    bad.append("selftest 空比较面：SystemExit 信息异常：%s" % exc)
    finally:
        globals()["DOCS"] = saved_docs
        globals()["code_block"] = saved_code_block

    cases += 1
    if set(ARG_HINTS) != set(USAGE_MODES) or set(ARG_SPEC) != set(USAGE_MODES):
        bad.append("selftest：ARG_HINTS/ARG_SPEC 与 USAGE_MODES 不同源")
    cases += 1
    for mode in USAGE_MODES:
        lo, hi = ARG_SPEC[mode]
        if hi != advertised_positional(mode) or lo > hi:
            bad.append("selftest 参数纪律：ARG_SPEC 与用法文案不同源：%s 广告位置参数 %d 个、界=%s"
                       % (mode, advertised_positional(mode), ARG_SPEC[mode]))
    cases += 1
    if not (arity_error("check", 1) and arity_error("selftest", 1)
            and not arity_error("check", 0) and not arity_error("selftest", 0)):
        bad.append("selftest 参数纪律：arity 界与 `ARG_SPEC` 不同源")
    import contextlib as _cl
    cases += 1
    buf = io.StringIO()
    with _cl.redirect_stdout(buf), _cl.redirect_stderr(buf):
        rc_bogus = main(["sdl_contract_check.py", "DUMMY"])
        rc_mode = main(["sdl_contract_check.py", "frobnicate"])
    for label, rc in (("check 带位置参数", rc_bogus), ("未广告模式", rc_mode)):
        if rc != 2:
            bad.append("selftest 参数纪律：%s 实跑 exit=%s，应为 2" % (label, rc))

    for line in bad:
        print("  " + line)
    print("SDL-CONTRACT-SELFTEST %s cases=%d violations=%d" % ("FAIL" if bad else "PASS", cases, len(bad)))
    return 1 if bad else 0


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    head = argv[1] if len(argv) > 1 else "check"
    if head in ("-h", "--help"):
        print(USAGE)
        return 0
    if head.startswith("-"):
        # 历史调用形状 `sdl_contract_check.py [--quiet]`（无模式前缀）：旗标不是模式，
        # 仍按默认 check 处理；`--quiet` 是广告过的唯一旗标，其余旗标按未广告拒收。
        unknown = [a for a in argv[1:] if a != "--quiet"]
        if unknown:
            print(USAGE + "  ← 未广告的旗标：%s" % " ".join(unknown), file=sys.stderr)
            return 2
        mode, rest, quiet = "check", [], True
    else:
        mode = head
        if mode not in USAGE_MODES:
            print(USAGE + "  ← 未广告的模式名：%s" % head, file=sys.stderr)
            return 2
        # check 广告的唯一旗标是 --quiet（`[--quiet]`）；selftest 无旗标面。
        allowed_flags = ("--quiet",) if mode == "check" else ()
        unknown = [a for a in argv[2:] if a.startswith("-") and a not in allowed_flags]
        if unknown:
            print(USAGE + "  ← 未广告的旗标：%s" % " ".join(unknown), file=sys.stderr)
            return 2
        rest = [a for a in argv[2:] if not a.startswith("-")]
        quiet = "--quiet" in argv[2:]
    if arity_error(mode, len(rest)):
        print(USAGE + "  ← `%s` 不接受位置参数（被忽略的参数等于「传哪个仓库都绿」）：%s"
              % (mode, " ".join(rest)), file=sys.stderr)
        return 2
    if mode == "selftest":
        return selftest()
    drift, internals, checked, members = compare()
    if not checked:
        print("SDL-CONTRACT FAIL fields=0 —— SDL 比较面为空（文档改格式？类型读不到？），"
              "扫不到字段的 drift=0 不是契约对齐", file=sys.stderr)
        return 1
    if drift:
        for d in drift:
            print("DRIFT | " + d)
        print("SDL-CONTRACT FAIL drift=%d（fields=%d enum_input_members=%d federation_internals=%d）"
              % (len(drift), checked, members, internals))
        return 1
    if not quiet:
        print("SDL-CONTRACT OK subgraphs=%d fields=%d enum_input_members=%d drift=0 federation_internals=%d"
              % (len(SUBGRAPHS), checked, members, internals))
    return 0


if __name__ == "__main__":
    sys.exit(main())
