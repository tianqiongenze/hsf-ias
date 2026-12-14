# -*- coding: utf-8 -*-
"""HSF 静态门禁（grep 式，进 CI/部署前置）：逐条对应 CONVENTIONS.md §2 的真实事故修复项。

检查项（命中即报错，退出码 1）：
  1. tidb-read        —— §0/§2.9 不存在 tidb-read 主机名，双池 host 一律 tidb.infra.svc.cluster.local:4000
  2. 保留字裸用       —— §2.2 保留字做列名必须反引号（检查 DDL 列定义形态）
  3. CHAR(12)         —— §2.3 编码列宽最小 CHAR(16)（最长 18 位时 CHAR(20)，宁可宽不可窄）
  4. PartyRef         —— §2.4 联邦桩必须 @key + _resolve_reference 模式，不允许旁路桩类型
  5. JSONResponse+generate_latest —— §2.8 /metrics 必须 Response(generate_latest())，JSONResponse 转义引号毁 Prometheus
  6. CDN 引用         —— §0/§2.12 局域网客户端不可达 CDN，前端库文件必须进镜像
  7. federation Schema —— §2.4 四子图 schema.py 必须用 strawberry.federation.Schema 且显式 types=[...]，
                          未注册实体不进 SDL、网关组合直接 400；
                          R-12 增查：五子图（四子图+rs）构造必须含 enable_federation_2=True
                          （参数逃逸盲区收口——rs 缺参曾仅靠人工发现）

二期检查项（docs/07 §6.4 冻结，CONVENTIONS-P2 T-2/T-3）：
  8. ioredis          —— T-3 红线：全仓代码+package.json 禁用 ioredis（检查 require/import/依赖键
                          使用形态；注释豁免；自动生成锁文件豁免，失配由 npm ci 自行拦截）
  9. iot 缺 timescale DSN —— services/iot 必含 TIMESCALE_DSN 与 paho-mqtt（paho.mqtt 同计；目录缺失=交付缺失）
 10. sim 规则引擎残留 —— D-07-1 职责移交：services/sim 源码不得再含 RULE_DROUGHT 等 4 条冻结规则符号
                          （注释行豁免；值域生成 next_value/METRIC_RANGES 属 sim 保留职责不在检查面）
 11. 新服务缺探针/limits —— iot/ratelimit 代码必含 /healthz+/readyz+/metrics（§2.14）；
                          k8s 清单对应 workload 必含 readinessProbe+livenessProbe+resources.limits（§2.15）
 12. gw 缺 RATE_MODE/RATE_SVC —— §5.2/§5.3 gw 必含 RATE_MODE（svc 默认/local 回退开关）与 RATE_SVC
 13. E2E<17           —— §6.1 E2E 用例数 ≥17（e2e_browser.py 的 rec() 首参去重计数，try/except 同名合并）
 14. gw 缺查询护栏     —— R-26/ADR-HSF-026（2026-11-14）：gw 必含深度/复杂度护栏实现
                          （QUERY_DEPTH_MAX/QUERY_FIELD_COUNT_MAX/QUERY_TOO_DEEP 符号在位；
                          QUERY_GUARD=off 为运行时回退开关，代码必须存在——开关以代码存在为前提）
 INFO CI 组合校验提示 —— R-26 实施路径②（docs/24 §4）：子图 SDL 变更 → gw 本地组合 → supergraph
                          SDL 快照 diff 留档（内网无 rover，以 gw 组合输出为等价物；supergraph SDL
                          快照建议落 docs/adr/ 或 docs/23 附录取证）；R-12 enable_federation_2 门禁项
                          （检查项 7）已并入本清单

 15. 扫描面为空 —— `files=0` 必红（第十三轮「扫不到东西不得报绿」口径补到本门禁自己头上）
 16. selftest（第十八轮）—— 规则名从**本文件源码**的 `findings.append(("名字", …))` 字面量自述，
     损坏夹具必须把每一条打红一次；新增规则却没配红证明 → selftest 当场变红。在此之前，
     本门禁的 `violations=0` 只被证明过"这次没响"，从未被证明过"规则会响"。

用法: static_gate.py [check [--root 仓库根]] | [selftest]（默认 check，仓库根默认脚本上级目录）
"""
import argparse
import ast
import contextlib
import io
import re
import sys
import tempfile
from pathlib import Path

# Windows GBK 控制台兼容：强制 UTF-8 输出，异常字符降级不抛错
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SELF = Path(__file__).resolve()

# ── 命令面自述（第十八轮，G-21 收口 / ADR-HSF-045）───────────────────────────────
# 与其它门禁同一惯用法：模式清单、用法文案、参数上下界三处同源，`arg_probe.py` 与 `doc_surface.py`
# 都从这里读，不留第二份清单。`ARG_SPEC = {mode: (min, max)}` 是本轮补上的**下界**——ADR-HSF-042
# 的守卫只数 `ARG_HINTS` 的方括号，能表达"最多给几个"，表达不了"必须给几个"，且把 `--root 值`
# 这种旗标-取值对误计为位置参数。旗标与位置参数在此分开计数。
USAGE_MODES = ("check", "selftest")
ARG_HINTS = {"check": " [--root 仓库根]", "selftest": ""}
ARG_SPEC = {"check": (0, 0), "selftest": (0, 0)}
USAGE = "用法: static_gate.py " + " | ".join("[%s%s]" % (m, ARG_HINTS[m]) for m in USAGE_MODES)
BRACKET_RE = re.compile(r"\[([^\]]*)\]")


def advertised_positional(mode: str) -> int:
    """用法文案里**位置参数**的方括号数（`[--root …]` 这类以 `--` 开头的是旗标，不计）。"""
    return sum(1 for inner in BRACKET_RE.findall(ARG_HINTS.get(mode, "")) if not inner.startswith("--"))


def arity_error(mode: str, extra: int) -> bool:
    """上界：多给的位置参数一律拒绝——被忽略的参数等于「CI 里怎么写都绿」（ADR-HSF-040/042）。
    本门禁没有"必须给参数"的模式，故只用上界；下界随 `ARG_SPEC` 的 min 一起留给需要的工具
    （`conformance.py samples <目录>` 一类），不在此放一段无人走的代码。"""
    return extra > ARG_SPEC.get(mode, (0, 0))[1]


# 规则定义文件自身：这些文件按设计必须写出被禁字面量（黑名单表/自检夹具），
# 只对"引用型"规则（CDN、ioredis）豁免；其余检查照常执行。豁免范围在证据里可核对。
DETECTOR_SOURCES = {"static_gate.py", "supply_chain.py", "supply_chain_fixtures.json"}

# 各规则作用的文件后缀
EXT_ALL = {".py", ".sql", ".sh", ".js", ".ts", ".html", ".css", ".yaml", ".yml"}
EXT_CODE = {".py", ".sql"}          # SQL/代码规则
EXT_WEB = {".html", ".js", ".css", ".py", ".ts"}  # CDN 规则

# 四子图 federation schema 检查路径（相对仓库根）
SUBGRAPH_SCHEMAS = ["services/iam/app/schema.py", "services/land/app/schema.py",
                    "services/project/app/schema.py", "services/facility/app/schema.py",
                    "services/rs/app/main.py"]   # 三期 rs 子图内嵌 main.py（联邦 _service 契约防回归）

CDN_PATTERNS = [
    "unpkg.com", "cdn.jsdelivr.net", "cdnjs.cloudflare.com", "ajax.googleapis.com",
    "fonts.googleapis.com", "fonts.gstatic.com", "bootcdn.net", "cdn.bootcss.com",
    "staticfile.org", "baomitu.com", "lib.sinaapp.com",
]
RESERVED = ("column", "order", "desc", "group", "condition")
# 保留字裸用做列名：未反引号的保留字后紧跟 SQL 类型关键字（DDL 列定义形态）
RESERVED_RE = re.compile(
    r"(?<![`\w])(%s)\s+(CHAR\(|VARCHAR\(|BIGINT\b|INT\b|DATETIME|DECIMAL\(|TEXT\b|DATE\b|FLOAT\b)"
    % "|".join(RESERVED), re.IGNORECASE)
JSON_METRICS_RE = re.compile(r"JSONResponse\([^)]*generate_latest", re.IGNORECASE | re.DOTALL)

# ── 二期检查项常量（docs/07 §6.4；CONVENTIONS-P2 T-2/T-3）──────────────────────
# 锁文件豁免：自动生成物，检查项 ① 冻结范围=代码+package.json（package-lock 失配由 npm ci 拦截）
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
# ioredis 使用形态：require()/import 导入 或 package.json 依赖键——只禁使用，注释里的历史决策说明豁免
IOREDIS_RE = re.compile(
    r"""require\s*\(\s*['"]ioredis|from\s+['"]ioredis|['"]ioredis['"]\s*:|import\s+[^;\n]*['"]ioredis['"]""")
# 二期新增服务（iot=时序+规则引擎+决策；ratelimit=全局限流，CONVENTIONS-P2 T-2）
P2_NEW_SVCS = ("iot", "ratelimit")
P2_ENDPOINTS = ("/healthz", "/readyz", "/metrics")   # CONVENTIONS §2.14 / docs/07 §6.4④
# D-07-1 冻结规则符号（sim 一期 4 条告警规则移交 iot；值域生成不在检查面）
P2_RULE_SYMBOLS_RE = re.compile(
    r"\b(RULE_DROUGHT|RULE_WATERLOGGING|RULE_GALE|RULE_PEST)\b")
P2_E2E_MIN = 17        # docs/07 §6.1：一期 13 条全保留 + 新增 6 条 = 19 ≥ 17

# ── 三期检查项常量（docs/08 §7；CONVENTIONS-P3 U/V/X）──────────────────────────
P3_NEW_SVCS = ("rs", "uplink")            # U-1：三期新增服务
P3_REBUILD_SVCS = ("gw", "sim", "iot", "web", "rs", "uplink")   # U-2：3.0 镜像集
P3_E2E_MIN = 25                           # X-1：一期 13 + 二期 6 + 三期 6
P3_DL_RE = re.compile(                    # V-1 红线：rs 禁深度学习推理依赖
    r"\b(import\s+torch|from\s+torch|import\s+tensorflow|from\s+tensorflow|"
    r"['\"]torch['\"]|['\"]tensorflow['\"]|onnxruntime|paddle)")


def iter_files(root: Path):
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.resolve()
        if rel == SELF:                      # 门禁自身含规则字面量，跳过
            continue
        if any(part in (".git", "node_modules", "__pycache__", ".zcode", "logs")
               for part in p.parts):
            continue
        # 运行期日志不属评审面：放在仓库根的临时日志曾把 files 计数抬高 1，使指标随操作而漂移
        if p.suffix.lower() in (".log", ".pyc"):
            continue
        yield p


def _is_detector_source(path: Path) -> bool:
    """规则定义文件（黑名单表/自检夹具）按设计含有被禁字面量——引用型规则对其豁免。"""
    return path.name in DETECTOR_SOURCES and path.parent.name == "scripts"


def check_file(path: Path, findings: list):
    ext = path.suffix.lower()
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError as e:
        findings.append(("读文件失败", f"{path}:0", str(e)))
        return
    for lineno, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        # 1. tidb-read 主机名
        if ext in EXT_ALL and "tidb-read" in low:
            findings.append(("tidb-read", f"{path}:{lineno}", line.strip()[:120]))
        # 2. 保留字裸用列定义
        if ext in EXT_CODE and RESERVED_RE.search(line):
            findings.append(("保留字裸用", f"{path}:{lineno}", line.strip()[:120]))
        # 3. CHAR(12) 编码列宽不足
        if ext in EXT_CODE and re.search(r"CHAR\(12\)", line, re.IGNORECASE):
            findings.append(("CHAR(12)", f"{path}:{lineno}", line.strip()[:120]))
        # 4. PartyRef 旁路桩
        if ext in EXT_CODE and "PartyRef" in line:
            findings.append(("PartyRef", f"{path}:{lineno}", line.strip()[:120]))
        # 5. JSONResponse 包 generate_latest（/metrics 被转义）——注释行豁免（约定原文常被注释引用）
        if ext in EXT_CODE and "generate_latest" in low and "JSONResponse" in line \
                and not line.lstrip().startswith(("#", "--", "//")):
            findings.append(("JSONResponse*generate_latest", f"{path}:{lineno}", line.strip()[:120]))
        # 6. CDN 引用
        if ext in EXT_WEB and not _is_detector_source(path):
            hit = next((d for d in CDN_PATTERNS if d.lower() in low), None)
            if hit is None and re.search(r"(?<![\w.])cdn\.[\w-]+\.(com|net|org)", low):
                hit = "cdn.*"
            if hit:
                findings.append(("CDN引用", f"{path}:{lineno}", line.strip()[:120]))
        # 8. ioredis 使用（P2/T-3 红线：二期一律不用；使用形态=import/require/依赖键，
        #    注释与自动生成锁文件豁免——IOREDIS_RE 命中即真实引用）
        if (ext in EXT_ALL or ext == ".json") and path.name not in LOCK_FILES \
                and not _is_detector_source(path) and IOREDIS_RE.search(line):
            findings.append(("ioredis", f"{path}:{lineno}", line.strip()[:120]))
    # 5 的跨行形态（JSONResponse(...) 括号内换行跟 generate_latest）
    if path.suffix.lower() in EXT_CODE and JSON_METRICS_RE.search(text):
        findings.append(("JSONResponse*generate_latest", f"{path}:0", "跨行 JSONResponse(... generate_latest ...)"))


def check_federation(root: Path, findings: list):
    """§2.4：四子图必须 strawberry.federation.Schema(... types=[...])；裸 strawberry.Schema 视为未启用联邦。
    R-12（docs/24 §4）：构造还必须含 enable_federation_2=True（Federation 2 形态契约参数）——
    该参数此前从 check 面逃逸（rs 子图缺参仅靠人工发现），逐子图按"构造调用内嵌参数"形态校验，
    避免注释行出现同字样造成的假通过。"""
    for rel in SUBGRAPH_SCHEMAS:
        p = root / rel
        if not p.is_file():
            findings.append(("federation Schema", rel + ":0", "子图 schema 文件缺失（四子图必须显式 types 注册）"))
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        flat = re.sub(r"\s+", "", text)
        if "strawberry.federation.Schema(" not in flat and "strawberry.federation.Schema(" not in text:
            findings.append(("federation Schema", rel + ":0", "未使用 strawberry.federation.Schema"))
            continue
        if "types=[" not in flat:
            findings.append(("federation Schema", rel + ":0", "Schema 未显式声明 types=[...]（未注册实体不进 SDL，网关组合 400）"))
        # R-12：参数必须内嵌于 Schema( 构造调用（strip 空白后匹配到首个右括号），注释同字样不豁免门禁
        ctor = []
        for m in re.finditer(r"strawberry\.federation\.Schema\(", flat):
            ctor.append(flat[m.end():m.end() + 200].split(")")[0])
        if not any("enable_federation_2=True" in c for c in ctor):
            findings.append(("federation Schema", rel + ":0",
                             "federation Schema 构造缺 enable_federation_2=True"
                             "（R-12：Federation 2 形态契约参数必传，CONVENTIONS.md §2.4/docs/03 §5.6/docs/05 §1.2）"))
        if re.search(r"(?<![\w.])strawberry\.Schema\(", text):
            findings.append(("federation Schema", rel + ":0", "误用非联邦 strawberry.Schema"))


def _dir_text(base: Path) -> str:
    """目录内全部文件文本拼接（跳过 __pycache__；供 P2 存在性检查用）。"""
    return "".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in sorted(base.rglob("*")) if p.is_file() and "__pycache__" not in p.parts)


def check_iot_dsn(root: Path, findings: list):
    """§6.4②：services/iot 必含 TIMESCALE_DSN 与 paho-mqtt/paho.mqtt；目录缺失=二期交付缺失（T-2）。"""
    base = root / "services" / "iot"
    if not base.is_dir():
        findings.append(("iot缺timescale DSN", "services/iot:0", "iot 服务目录缺失（二期必交付，CONVENTIONS-P2 T-2）"))
        return
    text = _dir_text(base)
    if "TIMESCALE_DSN" not in text:
        findings.append(("iot缺timescale DSN", "services/iot:0",
                         "未含 TIMESCALE_DSN（时序连接必须走该 env，docs/07 §1.4：postgresql://hsf:***@hsf-timescale:5432/hsf_ts）"))
    if not re.search(r"paho[-.]mqtt", text):
        findings.append(("iot缺timescale DSN", "services/iot:0",
                         "未含 paho-mqtt/paho.mqtt（MQTT 订阅依赖，T-2：paho-mqtt 订阅 hsf/sensor/+/+）"))


def check_sim_rules(root: Path, findings: list):
    """§6.4③/D-07-1：sim 源码不得再含规则引擎符号（4 条冻结规则已移交 iot；值域生成不在检查面）。"""
    base = root / "services" / "sim"
    if not base.is_dir():
        return                       # sim 目录缺失由其它机制兜底，此处不重复报
    for p in sorted(base.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue             # 注释行豁免（迁移说明性注释允许，同检查项 5 豁免口径）
            if P2_RULE_SYMBOLS_RE.search(line):
                findings.append(("sim规则引擎残留", f"{p}:{lineno}", line.strip()[:120]))


def check_p2_new_services(root: Path, findings: list):
    """§6.4④：新增服务（iot/ratelimit）代码必含 /healthz+/readyz+/metrics；
    k8s 清单对应 workload 必存在且含 readinessProbe+livenessProbe+resources.limits。"""
    for svc in P2_NEW_SVCS:
        # 代码面：探针/metrics 三端点
        base = root / "services" / svc
        if not base.is_dir():
            findings.append(("新服务缺探针/limits", f"services/{svc}:0",
                             "新服务目录缺失（二期必交付，CONVENTIONS-P2 T-2）"))
        else:
            text = _dir_text(base)
            for ep in P2_ENDPOINTS:
                if ep not in text:
                    findings.append(("新服务缺探针/limits", f"services/{svc}:0",
                                     f"代码未含 {ep}（CONVENTIONS §2.14：/healthz 不依赖DB /readyz 校验依赖 /metrics 暴露）"))
        # 清单面：iot/ratelimit 的 Deployment 必存在且带探针与 resources.limits（§2.14/§2.15）
        found = False
        for yml in sorted((root / "k8s").glob("*.yaml")):
            text = yml.read_text(encoding="utf-8", errors="ignore")
            for doc in re.split(r"(?m)^---\s*$", text):
                if not re.search(r"kind:\s*(Deployment|StatefulSet)\b", doc):
                    continue
                # 精确归属：仅命中 name:/image: 含本服务名的 workload 文档，避免头注/别处提及误报
                if not re.search(r"(?:name|image):\s*\S*" + svc + r"(-svc)?\b", doc):
                    continue
                found = True
                for req, hint in (("readinessProbe", "readiness 探针"), ("livenessProbe", "liveness 探针"),
                                  ("limits:", "resources.limits")):
                    if req not in doc:
                        findings.append(("新服务缺探针/limits", f"{yml}:0",
                                         f"{svc} workload 缺 {hint}（CONVENTIONS §2.14/§2.15）"))
        if not found:
            findings.append(("新服务缺探针/limits", "k8s:0",
                             f"k8s 清单缺 {svc} workload（workflow 冻结任务：20-services.yaml 增量必含 Deployment+Service+探针+metrics）"))


def check_gw_rate_env(root: Path, findings: list):
    """§6.4⑤：gw 必含 RATE_MODE（svc 默认/local 回退开关，§5.3）与 RATE_SVC（§5.2）。"""
    gw = root / "gw"
    if not gw.is_dir():
        findings.append(("gw缺RATE_MODE/RATE_SVC", "gw:0", "gw 目录缺失"))
        return
    text = _dir_text(gw)
    for envname in ("RATE_MODE", "RATE_SVC"):
        if envname not in text:
            findings.append(("gw缺RATE_MODE/RATE_SVC", "gw:0",
                             f"未含 {envname}（docs/07 §5.2/§5.3：svc 模式默认 + local 回退开关必须以代码存在为前提）"))


def check_gw_query_guard(root: Path, findings: list):
    """检查项 14（R-26/ADR-HSF-026）：gw 必含查询深度/复杂度护栏实现符号——
    深度阈值/复杂度阈值/新错误码三者任一缺失即违规（D-05-8 已推翻，护栏为常驻代码面；
    QUERY_GUARD=off 运行时开关不豁免代码存在性——与检查项 12 RATE_MODE 回退开关同纪律）。"""
    gw = root / "gw"
    if not gw.is_dir():
        findings.append(("gw缺查询护栏", "gw:0", "gw 目录缺失"))
        return
    text = _dir_text(gw)
    for sym, hint in (("QUERY_DEPTH_MAX", "深度阈值（默认 10，20 层恶意查询必拒）"),
                      ("QUERY_FIELD_COUNT_MAX", "复杂度阈值（总可选字段数）"),
                      ("QUERY_TOO_DEEP", "护栏错误码（400 + errors[0].extensions.code）"),
                      ("queryGuardViolation", "护栏判定函数（express 层 GraphQL 解析前）")):
        if sym not in text:
            findings.append(("gw缺查询护栏", "gw:0", f"未含 {sym}（{hint}，R-26/ADR-HSF-026）"))


def check_e2e_count(root: Path, findings: list):
    """§6.4⑥/X-3：E2E 用例数 ≥25（rec(name,...) 首参去重计数——try/except 同名重复合并为同一用例）。
    三期提高下限（CONVENTIONS-P3 X-1：一期 13 + 二期 6 + 三期 6 = 25）。"""
    p = root / "test" / "e2e_browser.py"
    if not p.is_file():
        findings.append(("E2E<25", "test/e2e_browser.py:0", "E2E 脚本缺失"))
        return
    names = set(re.findall(r'rec\(\s*"([^"]+)"', p.read_text(encoding="utf-8", errors="ignore")))
    if len(names) < P3_E2E_MIN:
        findings.append(("E2E<25", "test/e2e_browser.py:0",
                         f"用例数={len(names)}（要求 ≥{P3_E2E_MIN}，CONVENTIONS-P3 X-1：一期 13 + 二期 6 + 三期 6）"))


def check_p3_new_services(root: Path, findings: list):
    """X-3③：三期新服务（rs/uplink）代码必含探针三件套 + Dockerfile；
    k8s 清单 workload 必存在且含探针与 limits（沿用 P2④ 口径）。"""
    for svc in P3_NEW_SVCS:
        base = root / "services" / svc
        if not base.is_dir():
            findings.append(("三期新服务缺探针/limits", f"services/{svc}:0",
                             "三期服务目录缺失（CONVENTIONS-P3 U-1）"))
            continue
        text = _dir_text(base)
        for ep in P2_ENDPOINTS:
            if ep not in text:
                findings.append(("三期新服务缺探针/limits", f"services/{svc}:0",
                                 f"代码未含 {ep}（CONVENTIONS §2.14）"))
        if not (base / "Dockerfile").is_file():
            findings.append(("三期新服务缺探针/limits", f"services/{svc}:0",
                             "Dockerfile 缺失（U-2：3.0 镜像构建前提）"))
        found = False
        for yml in sorted((root / "k8s").glob("*.yaml")):
            text = yml.read_text(encoding="utf-8", errors="ignore")
            for doc in re.split(r"(?m)^---\s*$", text):
                if not re.search(r"kind:\s*(Deployment|StatefulSet)\b", doc):
                    continue
                if not re.search(r"(?:name|image):\s*\S*" + svc + r"(-svc)?\b", doc):
                    continue
                found = True
                for req, hint in (("readinessProbe", "readiness 探针"),
                                  ("livenessProbe", "liveness 探针"),
                                  ("limits:", "resources.limits")):
                    if req not in doc:
                        findings.append(("三期新服务缺探针/limits", f"{yml}:0",
                                         f"{svc} workload 缺 {hint}（CONVENTIONS §2.14/§2.15）"))
        if not found:
            findings.append(("三期新服务缺探针/limits", "k8s:0",
                             f"k8s 清单缺 {svc} workload（docs/08 §6：20-services.yaml 增量必含）"))


def check_rs_pure_cpu(root: Path, findings: list):
    """X-3①/V-1 红线：rs 必含 numpy 且全仓 rs 代码禁用 torch/tensorflow/模型推理依赖。"""
    base = root / "services" / "rs"
    if not base.is_dir():
        findings.append(("rs缺numpy或含DL依赖", "services/rs:0", "rs 目录缺失（U-1）"))
        return
    text = _dir_text(base)
    if "numpy" not in text:
        findings.append(("rs缺numpy或含DL依赖", "services/rs:0",
                         "未含 numpy（V-1：NDVI 数值计算唯一依赖）"))
    for p in sorted(base.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if P3_DL_RE.search(line):
                findings.append(("rs缺numpy或含DL依赖", f"{p}:{lineno}", line.strip()[:120]))
    req = base / "requirements.txt"
    if req.is_file() and P3_DL_RE.search(req.read_text(encoding="utf-8", errors="ignore")):
        findings.append(("rs缺numpy或含DL依赖", f"{req}:0", "requirements 含 torch/tensorflow（V-1 红线）"))


def check_uplink_transport(root: Path, findings: list):
    """X-3②/V-3 红线：uplink 必含 transport.py 隔离层（stub/真实平台唯一替换点）与 StubTransport 实现。"""
    base = root / "services" / "uplink"
    if not base.is_dir():
        findings.append(("uplink缺transport隔离层", "services/uplink:0", "uplink 目录缺失（U-1）"))
        return
    if not (base / "app" / "transport.py").is_file():
        findings.append(("uplink缺transport隔离层", "services/uplink:0",
                         "app/transport.py 缺失（V-3：transport 为真实平台唯一替换点）"))
    text = _dir_text(base)
    if "StubTransport" not in text:
        findings.append(("uplink缺transport隔离层", "services/uplink:0",
                         "未含 StubTransport（V-3：内网口径的确定性回执实现）"))


def check_role_scope_single_source(root: Path, findings: list):
    """ADR-HSF-035：多角色数据范围解析规则只允许定义在 hsf_common/scope.py。

    子图各自复制该算法时，一旦按令牌 user_roles 的数组顺序取第一个命中角色，
    同一主体的可见范围会随签发顺序漂移（land/project 已修复的真实缺陷）。
    规则：scope.py 必存在且含两套优先级表 + resolve_role/widest_of；services/*/app 下任何文件
    出现 `def _role_of`、本地优先级表或内联五角色优先级元组即为违规（一律改用共享来源）。"""
    base = root / "services" / "common" / "hsf_common" / "scope.py"
    if not base.is_file():
        findings.append(("角色解析单一来源", "services/common/hsf_common/scope.py:0",
                         "scope.py 缺失（ADR-HSF-035：解析规则集中于 hsf_common）"))
        return
    text = base.read_text(encoding="utf-8", errors="ignore")
    for needle in ("ROLE_PRIORITY", "FACILITY_PRIORITY", "def resolve_role", "def widest_of"):
        if needle not in text:
            findings.append(("角色解析单一来源", f"{base}:0",
                             f"scope.py 缺 {needle}（ADR-HSF-035 定义的解析来源）"))
    dup_re = re.compile(r'^\s*def _role_of\b|^\s*(ROLE|FACILITY)_PRIORITY\s*='
                        r'|\(\s*"admin",\s*"town",\s*"village",\s*"(?:keeper|coop)",\s*"(?:coop|keeper)"\s*\)',
                        re.M)
    for p in sorted((root / "services").glob("*/app/**/*.py")):
        if "__pycache__" in p.parts:
            continue
        src = p.read_text(encoding="utf-8", errors="ignore")
        m = dup_re.search(src)
        if m:
            lineno = src[:m.start()].count("\n") + 1
            findings.append(("角色解析单一来源", f"{p}:{lineno}",
                             "子图自带角色优先级表/解析定义，应改用 hsf_common.scope（ADR-HSF-035）"))


def check_alert_scope_single_source(root: Path, findings: list):
    """ADR-HSF-047：告警/通知域的「角色 → 村集谓词」只允许定义在 hsf_common/alert_scope.py。

    docs/28 AB-35 的成因就是这条规则在 iot 写了一遍、在 sim 一遍没写。iot 的 repo 只留转发属性
    （不是 def），所以 services/*/app 下出现这几个名字的函数定义，即视为又一份实现。
    规则：alert_scope.py 必存在且含 scope_where/party_of/villages_for；services/*/app 下
    `def scope_where|party_of|villages_for|_villages_for` 即违规（一律转发共享来源）。"""
    base = root / "services" / "common" / "hsf_common" / "alert_scope.py"
    if not base.is_file():
        findings.append(("告警范围谓词来源缺失", "services/common/hsf_common/alert_scope.py:0",
                         "alert_scope.py 缺失（ADR-HSF-047：告警/通知域村集谓词集中于 hsf_common）"))
    else:
        text = base.read_text(encoding="utf-8", errors="ignore")
        for needle in ("def scope_where", "def party_of", "def villages_for"):
            if needle not in text:
                findings.append(("告警范围谓词来源缺失", f"{base}:0",
                                 f"alert_scope.py 缺 {needle}（ADR-HSF-047 定义的谓词来源）"))
    # 来源缺失不提前返回：副本判定与来源判定各自独立成立（也各需一份红证明夹具）
    dup_re = re.compile(r"^\s*def (?:scope_where|party_of|villages_for|_villages_for)\b", re.M)
    for p in sorted((root / "services").glob("*/app/**/*.py")):
        if "__pycache__" in p.parts:
            continue
        src = p.read_text(encoding="utf-8", errors="ignore")
        m = dup_re.search(src)
        if m:
            lineno = src[:m.start()].count("\n") + 1
            findings.append(("子图自带告警范围谓词", f"{p}:{lineno}",
                             "子图自定义了告警范围谓词/查表函数，应转发 hsf_common.alert_scope（ADR-HSF-047）"))


def check_paging_single_source(root: Path, findings: list):
    """ADR-HSF-036：分页边界钳制只允许定义在 hsf_common/paging.py。

    修复前三类形态并存（`min(size, 100)` 只钳上界、rs/uplink 干脆不钳、`min(max(size,1),100)` 正确），
    负数 size/page 会以 `LIMIT -3 OFFSET -3` 变成 MySQL 1064，无上限则以 `LIMIT 100000000` 全表拉取。
    规则：① paging.py 必存在且含 clamp_page/MIN_SIZE/DEFAULT_MAX_SIZE；② services/*/app 出现
    `min(size`（只钳上界）或 `min(max(size`（本地副本）即违规；③ 构造 `OFFSET %s` 的服务必须
    在本服务 app 树内引用 clamp_page（钳制位置在入口层，仓储消费已钳制值）。"""
    base = root / "services" / "common" / "hsf_common" / "paging.py"
    if not base.is_file():
        findings.append(("分页钳制单一来源", "services/common/hsf_common/paging.py:0",
                         "paging.py 缺失（ADR-HSF-036：边界规则集中于 hsf_common）"))
        return
    text = base.read_text(encoding="utf-8", errors="ignore")
    for needle in ("def clamp_page", "MIN_SIZE", "DEFAULT_MAX_SIZE"):
        if needle not in text:
            findings.append(("分页钳制单一来源", f"{base}:0", f"paging.py 缺 {needle}"))
    local_re = re.compile(r"\bmin\(\s*(?:max\(\s*)?size\b")
    for svc_dir in sorted((root / "services").iterdir()):
        if not (svc_dir / "app").is_dir():
            continue
        files = [p for p in sorted((svc_dir / "app").rglob("*.py")) if "__pycache__" not in p.parts]
        srcs = {p: p.read_text(encoding="utf-8", errors="ignore") for p in files}
        for p, src in srcs.items():
            m = local_re.search(src)
            if m:
                lineno = src[:m.start()].count("\n") + 1
                findings.append(("分页钳制单一来源", f"{p}:{lineno}",
                                 "本地分页钳制副本（只钳上界或自带下界写法），应改用 "
                                 "hsf_common.paging.clamp_page（ADR-HSF-036）"))
        # 边界钳制落在服务的入口层（子图 schema / REST main），仓储层消费已钳制的值：
        # 故按服务粒度要求"至少一处 import clamp_page"，而不是要求每个建 OFFSET 的文件重复钳制。
        # 只认真实 import 语句——否则"调用点写了名字但没导入"（NameError）会骗过本规则。
        builds_offset = any("OFFSET %s" in src for src in srcs.values())
        imports_clamp = re.compile(r"^\s*from hsf_common\.paging import .*\bclamp_page\b", re.M)
        if builds_offset and not any(imports_clamp.search(src) for src in srcs.values()):
            findings.append(("分页钳制单一来源", f"{svc_dir / 'app'}:0",
                             "该服务构造 OFFSET 分页但未 import hsf_common.paging.clamp_page"
                             "（page=0 → 负 OFFSET，size 无上限 → 全表拉取；ADR-HSF-036）"))


def check_manifest_p3_tags(root: Path, findings: list):
    """X-3④/U-2：20-services.yaml 中三期重建镜像（gw/sim/iot/web/rs/uplink）必须 tag=3.0。"""
    yml = root / "k8s" / "20-services.yaml"
    if not yml.is_file():
        findings.append(("三期tag不一致", "k8s/20-services.yaml:0", "清单文件缺失"))
        return
    text = yml.read_text(encoding="utf-8", errors="ignore")
    for svc in P3_REBUILD_SVCS:
        hits = re.findall(r"hsf/%s:([\w.]+)" % svc, text)
        if not hits or any(not h.startswith("3.0") for h in hits):   # 3.0 主口径 + 修复 patch（3.0.1…）均合规
            findings.append(("三期tag不一致", "k8s/20-services.yaml:0",
                             f"hsf/{svc} 镜像 tag 非 3.0（实测 {hits or '缺失'}，U-2）"))


# SQL 写入口台账（第二十轮 ADR-HSF-047；docs/28 G-08 代码半边）：全仓 SQL 写语句只允许出现在下列文件。
# 2026-12-12 按 AST 实扫全仓 services/ 字符串常量里的 INSERT/REPLACE/UPDATE…SET/DELETE/TRUNCATE/DDL 得出：
# 8 个服务的 app/repo.py + sim 的租约表模块，共 9 个。此前 G-08 记为「AST 守卫只覆盖 app/repo.py 一个
# 写入口，写入路径清单待架构裁定」——现在清单由门禁自己维护：新文件里长出写语句即红（未登记），
# 台账里的文件消失或不再含写语句亦红（台账失效），清单不会悄悄过期。
WRITE_ENTRY_FILES = frozenset({
    "services/facility/app/repo.py", "services/iam/app/repo.py", "services/iot/app/repo.py",
    "services/land/app/repo.py", "services/project/app/repo.py", "services/rs/app/repo.py",
    "services/sim/app/repo.py", "services/sim/app/clock_lease.py", "services/uplink/app/repo.py",
})
WRITE_SQL_RE = re.compile(
    r"\b(INSERT\s+(?:IGNORE\s+)?INTO|REPLACE\s+INTO|UPDATE\s+[\w.]+\s+SET|DELETE\s+FROM"
    r"|TRUNCATE(?:\s+TABLE)?|ALTER\s+TABLE|DROP\s+(?:TABLE|INDEX|DATABASE)|CREATE\s+TABLE"
    r"|LOAD\s+DATA)\b", re.IGNORECASE)


def sql_write_files(root: Path) -> set:
    """含 SQL 写语句字符串常量的服务源文件（相对路径；测试与缓存目录不计）。"""
    found, base = set(), root / "services"
    if not base.is_dir():
        return found
    for path in sorted(base.rglob("*.py")):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        if any(isinstance(node, ast.Constant) and isinstance(node.value, str)
               and WRITE_SQL_RE.search(node.value) for node in ast.walk(tree)):
            found.add(path.relative_to(root).as_posix())
    return found


def check_write_entries(root: Path, findings: list):
    """写入路径清单与代码同源：多出的写入口、失效的台账条目各自变红（夹具箱无 services/ 时不判）。"""
    if not (root / "services").is_dir():
        return
    actual = sql_write_files(root)
    for rel in sorted(actual - WRITE_ENTRY_FILES):
        findings.append(("SQL 写入口未登记", "%s:0" % rel,
                         "服务源码出现 SQL 写语句但不在 WRITE_ENTRY_FILES 台账（ADR-HSF-047）"))
    for rel in sorted(WRITE_ENTRY_FILES - actual):
        findings.append(("写入口台账失效", "%s:0" % rel,
                         "台账登记的写入口不存在或已不含写语句，台账须同步（ADR-HSF-047）"))


def run(root: Path):
    """对给定仓库根跑完整规则面，返回 (findings, 扫描文件数)。`check` 与 `selftest` 走同一条路径——
    两条路径各自拼一遍检查函数，就成了「selftest 绿的是另一个门禁」。"""
    findings = []
    n_files = 0
    for p in iter_files(root):
        n_files += 1
        check_file(p, findings)
    check_federation(root, findings)
    check_iot_dsn(root, findings)
    check_sim_rules(root, findings)
    check_p2_new_services(root, findings)
    check_gw_rate_env(root, findings)
    check_gw_query_guard(root, findings)
    check_e2e_count(root, findings)
    check_p3_new_services(root, findings)
    check_rs_pure_cpu(root, findings)
    check_uplink_transport(root, findings)
    check_role_scope_single_source(root, findings)
    check_alert_scope_single_source(root, findings)
    check_paging_single_source(root, findings)
    check_manifest_p3_tags(root, findings)
    check_write_entries(root, findings)
    if n_files == 0:
        findings.append(("扫描面为空", "%s:0" % root,
                         "仓库根下没扫到任何文件（--root 传错？目录不存在？）——扫不到文件时的 violations=0 不是通过"))
    return findings, n_files


INFO_LINES = (
    "INFO | CI 组合校验提示（R-26/ADR-HSF-026，ADR-HSF-047 增离线门禁）: 子图 SDL 变更 → 离线超图组合 "
    "python scripts/supergraph_check.py check（gw 同版 @apollo/composition）→ gw 本地组合 "
    "(node gw/gateway.js 或 gw 容器) → supergraph SDL 快照 diff 留档",
    "INFO |   内网无 rover：以 supergraph_check 输出的 sdl_sha256/sdl_bytes 与 gw 组合输出为等价物；"
    "快照建议落 docs/adr/ 或 docs/23 附录取证；",
    "INFO |   R-12 enable_federation_2 门禁项（检查项 7 federation Schema 三查）已并入本清单。",
)


def check(root: Path) -> int:
    findings, n_files = run(root)
    for line in INFO_LINES:
        print(line)
    for rule, loc, snippet in findings:
        print("VIOLATION | %-24s | %s | %s" % (rule, loc, snippet))
    print("SUMMARY violations=%d files=%d root=%s" % (len(findings), n_files, root))
    if findings:
        print("❌ STATIC-GATE FAIL（逐条对照 hsf/CONVENTIONS.md §2 与 docs/07 §6.4 二期检查项修复后重跑）")
        return 1
    print("✅ STATIC-GATE OK")
    return 0


BLIND_RULES = {"扫描面为空"}          # 只在空面夹具里命中，不参与损坏夹具的覆盖断言


def advertised_rules() -> set:
    """规则名从**本文件源码**的 `findings.append(("名字", …))` 字面量读，不维护第二份清单——
    新增一条规则却没配红证明夹具，selftest 当场变红。口径同 ADR-HSF-038 决策 2 与第十二轮
    `doc_surface.py` 的 `scripts/*.py` 自动发现：能被漏登记的核对，迟早会漏。"""
    names = set()
    for node in ast.walk(ast.parse(Path(__file__).resolve().read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call) or getattr(node.func, "attr", "") != "append" or not node.args:
            continue
        if getattr(node.func.value, "id", "") != "findings":
            continue
        first = node.args[0]
        if isinstance(first, ast.Tuple) and first.elts and isinstance(first.elts[0], ast.Constant) \
                and isinstance(first.elts[0].value, str):
            names.add(first.elts[0].value)
    return names


# 刻意损坏的仓库夹具：每条规则至少有一个文件/目录形态能让它变红。缺哪一面，哪一条就靠人眼兜底——
# 本轮之前的现状正是如此（`violations=0` 从未被证明"规则会响"，只被证明"这次没响"）。
FIX = {
    # 单一来源的正主：必须写得**合规**，才能让"子图自带副本"那条判定真的有对象可比
    "services/common/hsf_common/scope.py": (
        'ROLE_PRIORITY = ("admin", "town", "village")\n'
        'FACILITY_PRIORITY = ("admin", "town", "keeper")\n\n'
        "def resolve_role(claims):\n    return claims.get(\"role\")\n\n"
        "def widest_of(roles, table):\n    return min(table[r] for r in roles)\n"),
    "services/common/hsf_common/paging.py": (
        "MIN_SIZE = 1\nDEFAULT_MAX_SIZE = 100\n\n"
        "def clamp_page(page, size, max_size=None):\n"
        "    return max(1, page), min(max(size, MIN_SIZE), max_size or DEFAULT_MAX_SIZE)\n"),
    # 一个文件同时踩中六条每文件规则 + 角色副本 + 分页副本 + 告警范围谓词副本
    # （缺 TIMESCALE_DSN/paho/探针三端点为隐性缺失）
    "services/iot/app/main.py": (
        "import re\n\n\n"
        "def _role_of(claims):\n    return claims.get(\"role\")\n\n\n"
        "def scope_where(role, uid):\n    return \"\", []\n\n\n"
        "def build_page(page, size):\n"
        "    return \"SELECT id FROM t LIMIT %s OFFSET %s\" % (min(size, 100), page)\n\n\n"
        "HOSTS = \"tidb-read.infra.svc\"\n"
        "DDL = \"order VARCHAR(20)\"\n"
        "CODE_COL = \"code CHAR(12)\"\n"
        "STUB_TYPE = \"PartyRef\"\n"
        "REDIS = \"const r = require('ioredis')\"\n\n\n"
        "def metrics_json():\n    return JSONResponse(generate_latest(REGISTRY))\n"),
    "services/sim/app/rules.py": 'RULE_DROUGHT = ("soil_moisture", "lt", 30)\n',
    # federation 三查：缺 types/缺 enable_federation_2 一条，误用非联邦另一条
    "services/iam/app/schema.py": (
        "import strawberry\n\nSchema = strawberry.federation.Schema(query=Query)\n"),
    "services/land/app/schema.py": (
        "import strawberry\n\n"
        "Schema = strawberry.federation.Schema(query=Query, types=[Plot, Village], "
        "enable_federation_2=True)\n"
        "LEGACY = strawberry.Schema(query=Other)\n"),
    "web/index.html": '<script src="https://unpkg.com/vue@3/dist/vue.global.js"></script>\n',
    # 写入口台账（ADR-HSF-047）：绕过 repo.py 直接拼写语句的文件 → 「SQL 写入口未登记」；
    # 夹具箱里台账登记的 9 个文件都不存在 → 「写入口台账失效」（两条判定各有一个红证明）
    "services/uplink/app/direct.py": 'SQL = "INSERT INTO hsf_biz.t(a) VALUES (%s)"\n',
}


def call_rc(argv) -> int:
    """取 main() 的退出码，**含 argparse 抛出的 SystemExit**。

    本轮第一次写这段时漏了它：argparse 的"参数不对"不是 `return 2` 而是 `raise SystemExit(2)`，
    于是 `selftest` 里那次 `main([... , "check", "DUMMY"])` 直接把整个进程以 2 结束、一行输出都没有——
    看上去像"参数被正确拒了"，实际是自证流程中途蒸发（假绿的反面：假红也同样是假证据）。
    退出码必须过这道收口，参数纪律断言才是真断言。
    """
    try:
        return main(argv)
    except SystemExit as e:                     # argparse 的 error() 走这条路
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 1)


def selftest() -> int:
    bad, cases = [], 0

    want = advertised_rules()
    cases += 1
    if not want or len(want) < 15:
        bad.append("规则名自述失效：从源码只读到 %d 条规则名（写法整体改了？）" % len(want))

    fired = set()
    with tempfile.TemporaryDirectory(prefix="hsf-staticbox-") as td:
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
        cases += 1
        unreadable = box / "services" / "sim" / "app" / "pkgdir.py"
        unreadable.mkdir(parents=True, exist_ok=True)
        probe = []
        check_file(unreadable, probe)
        if not any(r == "读文件失败" for r, _l, _s in probe):
            bad.append("「读文件失败」判定未命中：对目录调用 check_file 实得 %s" % probe)
        fired |= {r for r, _l, _s in probe}

    cases += 1
    missing = sorted(want - fired - BLIND_RULES)
    if missing:
        bad.append("规则无红证明夹具（新增规则未配自证）：%s" % missing)

    cases += 1
    with tempfile.TemporaryDirectory(prefix="hsf-staticempty-") as td2:
        empty_findings, n2 = run(Path(td2))
        if n2 != 0:
            bad.append("空面夹具读到 files=%d（临时目录本该是空的）" % n2)
        if not any(r == "扫描面为空" for r, _l, _s in empty_findings):
            bad.append("空扫描面未判红：files=0 时 violations=%d——扫不到东西的门禁不得报绿"
                       % len(empty_findings))

    cases += 1
    _real, real_files = run(SELF.parent.parent)
    if real_files < 100:
        bad.append("真实仓库扫描面异常小：files=%d（SELF 位置变了？）" % real_files)

    for mode in USAGE_MODES:
        cases += 1
        lo, hi = ARG_SPEC[mode]
        if hi != advertised_positional(mode) or lo > hi:
            bad.append("ARG_SPEC 与用法文案不同源：%s 广告位置参数 %d 个、界=%s"
                       % (mode, advertised_positional(mode), ARG_SPEC[mode]))

    cases += 1
    buf = io.StringIO()
    saved = sys.argv
    try:
        sys.argv = [saved[0]]
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc_extra = call_rc([saved[0], "selftest", "DUMMY_VALUE"])
            rc_pos = call_rc([saved[0], "check", "DUMMY_VALUE"])
            rc_bogus = call_rc([saved[0], "frobnicate-mode"])
            rc_noval = call_rc([saved[0], "check", "--root"])
            rc_badflag = call_rc([saved[0], "check", "--force"])
    finally:
        sys.argv = saved
    for label, rc in (("selftest 多带参数", rc_extra), ("check 带位置参数", rc_pos),
                      ("未广告模式", rc_bogus), ("--root 缺值", rc_noval),
                      ("未知旗标", rc_badflag)):
        cases += 1
        if rc != 2:
            bad.append("参数纪律：%s 实跑 exit=%s，应为 2" % (label, rc))

    for line in bad:
        print("  " + line)
    print("STATIC-GATE-SELFTEST %s cases=%d rules=%d fired=%d violations=%d"
          % ("FAIL" if bad else "PASS", cases, len(want), len(fired & want), len(bad)))
    return 1 if bad else 0


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    # 旗标不是模式：`static_gate.py --root X` 是历史调用形状，仍按默认 check 处理
    head = argv[1] if len(argv) > 1 else "check"
    if head in ("-h", "--help"):
        print(USAGE)
        return 0
    mode = head if not head.startswith("-") else "check"
    if mode not in USAGE_MODES:
        print(USAGE + "  ← 未广告的模式名：%s" % head, file=sys.stderr)
        return 2
    rest = argv[2:] if not head.startswith("-") else argv[1:]
    if mode == "selftest":
        # selftest 没有旗标面，多给的位置参数只会被静默忽略——所以在这里当场拒（ADR-HSF-042/045）。
        if arity_error(mode, len(rest)):
            print(USAGE + "  ← `%s` 的位置参数个数与广告不符（被忽略的参数就是假绿通道）" % mode,
                  file=sys.stderr)
            return 2
        return selftest()
    # check 的参数面交给 argparse：未知旗标、缺值、多余位置参数本来就各判 exit=2，
    # 再造一个小解析器只会多出一处需要维护的口径。
    ap = argparse.ArgumentParser(prog="static_gate.py check")
    ap.add_argument("--root", default=str(SELF.parent.parent), help="仓库根（默认脚本上级目录）")
    args = ap.parse_args(rest)
    return check(Path(args.root).resolve())


if __name__ == "__main__":
    sys.exit(main())
