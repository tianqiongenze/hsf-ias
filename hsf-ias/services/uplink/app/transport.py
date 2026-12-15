"""transport 隔离层（V-3 红线：真实平台联调仅替换本文件，状态机/幂等/重试不变）。

StubTransport：内网无真实监管平台——按确定性规则生成回执（payload 完整性校验通过→
accepted=true + checksum；失败→accepted=false + 原因清单），docs/08 §3.2 D-08-3。
真实 Transport 实现 HTTP 客户端对接"全国农田建设综合监测监管平台"后，main.py 按
`UPTRANSPORT=real` 环境变量切换（默认 stub）。
"""
import hashlib
import json
import os
import urllib.parse
import urllib.request

from . import assemble


class StubTransport:
    """契约化回执 stub（内网口径）：校验 payload 完整性→确定性回执。"""

    name = "stub"

    def send(self, payload: dict) -> tuple[dict, bool]:
        errors = assemble.validate_payload(payload)
        if errors:
            return {"accepted": False, "errors": errors[:10], "transport": self.name}, False
        checksum = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
        return {"accepted": True, "receipt": {"taskId": f"MOCK-{checksum}",
                                              "checksum": checksum,
                                              "items": len(payload.get("items") or [])},
                "transport": self.name}, True


class RealTransport:
    """真实平台 HTTP 客户端（D-1 批复后实施：省级平台通用规范——HTTPS + token 鉴权）。

    接入形状（通用规范；指定平台后仅改 env 与适配参数，代码不变）：
    - UPLINK_ENDPOINT：上报接口完整 URL（https://…），缺失即 RuntimeError（fail-closed）
    - UPLINK_TOKEN：Bearer 鉴权 token（部署态凭据服务注入，不入仓库——CONVENTIONS §2）
    - UPLINK_TIMEOUT：请求超时秒（默认 30）
    响应契约：2xx 且 body JSON 含 accepted=true → 平台受理（ACKED）；否则 REJECTED + 原因。
    网络异常/非 2xx/超时 → REJECTED（状态机重试面承接，transport 不自行重试）。
    仅允许 http/https；host 必须在 UPLINK_ALLOWED_HOSTS 白名单（SSRF 边界，同 gh notify）。
    """

    name = "real"

    def send(self, payload: dict) -> tuple[dict, bool]:
        errors = assemble.validate_payload(payload)
        if errors:
            return {"accepted": False, "errors": errors[:10], "transport": self.name}, False
        endpoint = os.environ.get("UPLINK_ENDPOINT", "")
        if not endpoint:
            raise RuntimeError("env UPLINK_ENDPOINT 未设置（fail-closed：真实通道必须显式配置）")
        parsed = urllib.parse.urlparse(endpoint)
        allowed = [h.strip().lower() for h in
                   os.environ.get("UPLINK_ALLOWED_HOSTS", "").split(",") if h.strip()]
        if parsed.scheme not in ("https",) or not parsed.hostname:
            return {"accepted": False, "errors": ["endpoint 须为 https URL"], "transport": self.name}, False
        if parsed.hostname.lower() not in allowed:
            return {"accepted": False,
                    "errors": [f"endpoint host 不在 UPLINK_ALLOWED_HOSTS 白名单：{parsed.hostname}"],
                    "transport": self.name}, False
        token = os.environ.get("UPLINK_TOKEN", "")
        if not token:
            raise RuntimeError("env UPLINK_TOKEN 未设置（fail-closed：凭据由部署态注入）")
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            endpoint, data=body,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
        try:
            with urllib.request.urlopen(req, timeout=int(os.environ.get("UPLINK_TIMEOUT", "30"))) as resp:
                resp_body = json.loads(resp.read().decode("utf-8") or "{}")
        except Exception as e:                            # noqa: BLE001 —— 状态机重试面承接
            return {"accepted": False, "errors": [f"transport error: {type(e).__name__}"],
                    "transport": self.name}, False
        accepted = bool(resp_body.get("accepted"))
        return {"accepted": accepted, "receipt": resp_body.get("receipt") or resp_body,
                "transport": self.name}, accepted


def send(payload: dict) -> tuple[dict, bool]:
    impl = RealTransport() if os.environ.get("UPTRANSPORT") == "real" else StubTransport()
    return impl.send(payload)
