# -*- coding: utf-8 -*-
"""红-绿注入取证：证明 `conformance.py` 的 selftest / verify 会在契约或工具漂移时变红，而不是"0 违规即通过"。

对 `partner_event.py` 做 4 处最小变异（发布死码 / 漏发布活码 / 取消截断 / 放宽深度）跑 `selftest`，
对 `scripts/conformance.py` 自身做 4 处变异（REJECTED 丢错误码 / 负样本共用 eventId / 广告清单漏模式 /
广告过的退出码与广告不符）跑 `verify` 或 `clitest`——后者是对"门禁自己坏掉"的证明，前者是对"契约被改动"的证明。
每处记录退出码与关键行；finally 逐个文件还原原文并按字节比对，任一还原失败即 exit 2。

刻意**不接入 `ci.sh`**：本工具会临时改写受版本控制的源文件，属"取证时人工执行一次"的元测试，
放进流水线会让回归门禁自身具备破坏性。留痕写到 logs/（该目录被 gitignore，出证存储属 R-34/R-35）。
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOD = ROOT / "services" / "common" / "hsf_common" / "partner_event.py"
TOOL = ROOT / "scripts" / "conformance.py"
EVIDENCE = ROOT / "logs" / "conformance_red_inject.txt"
ANCHOR = '"E_SEVERITY", "E_TYPE_severity", "E_LEN_severity", "E_CONFIDENCE_TYPE",'
INJECTIONS = [
    ("RED-A 发布一个源码不可达的错误码", MOD, ANCHOR,
     ANCHOR.replace('"E_SEVERITY",', '"E_SEVERITY", "E_FAKE_UNREACHABLE",'), "selftest"),
    ("RED-B 漏发布一个源码可达的错误码", MOD, ANCHOR,
     ANCHOR.replace('"E_SEVERITY", ', ''), "selftest"),
    ("RED-C 取消 sensor_code 截断（碰撞限制不再成立）", MOD,
     'f"{SENSOR_CODE_PREFIX}{spec.source_system}"[:COLUMN_LIMITS["sensor_code"]]',
     'f"{SENSOR_CODE_PREFIX}{spec.source_system}"', "selftest"),
    ("RED-D 放宽 payload 深度上限（脚本必须跟着契约走）", MOD,
     "MAX_PAYLOAD_DEPTH = 4", "MAX_PAYLOAD_DEPTH = 99", "selftest"),
    ("RED-E 错误码不再随 REJECTED 落进证据（伙伴拿不到码）", TOOL,
     '"status": "REJECTED", "code": exc.code, "detail": exc.detail[:200]',
     '"status": "REJECTED", "code": "E_MUTATED", "detail": exc.detail[:200]', "verify"),
    ("RED-F 负样本共用同一条 eventId（幂等键吞掉后续判定）", TOOL,
     'body["eventId"] = unique_event_id(idx)',
     'pass  # 注入：保留 golden 的 eventId', "verify"),
    ("RED-G 广告清单漏掉一个已实现的模式（伙伴看不到入口）", TOOL,
     'USAGE_MODES = ("manifest", "fingerprint", "selftest", "clitest", "samples", "verify", "check")',
     'USAGE_MODES = ("manifest", "fingerprint", "selftest", "samples", "verify", "check")', "clitest"),
    ("RED-H 广告过的模式退出码与广告不符（成功变失败）", TOOL,
     'print(json.dumps(pe.contract_manifest(), ensure_ascii=False, indent=2))\n        return 0',
     'print(json.dumps(pe.contract_manifest(), ensure_ascii=False, indent=2))\n        return 1',
     "clitest"),
]

# (target path, 原文) —— 每个被改写的文件都要独立还原并字节比对
originals = {}


def main() -> int:
    report = []
    env = {"PYTHONIOENCODING": "utf-8", "PATH": os.environ["PATH"],
           "SYSTEMROOT": os.environ.get("SYSTEMROOT", "C:\\Windows")}
    restored_all = True
    try:
        for name, target, needle, replacement, probe in INJECTIONS:
            original = originals.setdefault(target, target.read_text(encoding="utf-8"))
            if original.count(needle) != 1:
                print("%s SKIPPED 锚点不唯一/未命中，工具或契约已改动需先同步本脚本" % name)
                report.append("=== %s ===\nSKIPPED: anchor count=%d\n" % (name, original.count(needle)))
                continue
            mode = probe
            target.write_text(original.replace(needle, replacement, 1), encoding="utf-8")
            argv = [sys.executable, str(ROOT / "scripts" / "conformance.py")]
            if mode == "verify":
                # 语料必须由被注入的工具自己重新生成，否则 verify 读到的还是干净样本，注入不会体现。
                subprocess.run(argv + ["samples", str(ROOT / "logs" / "conformance" / "samples_inject")],
                               capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT))
                argv += ["verify", str(ROOT / "logs" / "conformance" / "samples_inject")]
            else:
                argv += [mode]
            proc = subprocess.run(argv, capture_output=True, text=True,
                                  encoding="utf-8", env=env, cwd=str(ROOT))
            lines = [l for l in proc.stdout.splitlines()
                     if l.startswith(("FINDING", "CONFORMANCE", "KNOWN"))]
            if not lines:
                tail = (proc.stderr or "").strip().splitlines()
                lines = ["CRASH stderr 尾行: " + (tail[-1] if tail else "<empty>")]
            report.append("=== %s ===\nmode=%s exit=%d\n%s\n"
                          % (name, mode, proc.returncode, "\n".join(lines[-3:])))
            print("%s mode=%s exit=%d %s" % (name, mode, proc.returncode, lines[-1]))
    finally:
        for target, original in originals.items():
            target.write_text(original, encoding="utf-8")
            ok = target.read_text(encoding="utf-8") == original
            restored_all = restored_all and ok
            print("restored=%s file=%s" % (ok, target.name))
            report.append("=== 还原校验 %s ===\nrestored=%s\n" % (target.name, ok))
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text("\n".join(report), encoding="utf-8")
        print("evidence=%s" % EVIDENCE)
    return 0 if restored_all else 2


if __name__ == "__main__":
    sys.exit(main())
