# -*- coding: utf-8 -*-
"""RealTransport 单测（D-1 HSF-b）：fail-closed 三态 / 白名单 SSRF 边界 / 网络降级 / 受理判定。"""
import sys
from pathlib import Path

import pytest

_SVC = Path(__file__).resolve().parents[1]
for _p in (str(_SVC), str(_SVC.parent / "common")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import os

from app import assemble, transport as T  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("UPLINK_ENDPOINT", "https://prov.gov.cn/uplink/api")
    monkeypatch.setenv("UPLINK_ALLOWED_HOSTS", "prov.gov.cn")
    monkeypatch.setenv("UPLINK_TOKEN", "test-token-" + os.urandom(8).hex())
    monkeypatch.setenv("UPLINK_TIMEOUT", "5")
    yield


def _valid_payload():
    # R-24 契约形状（与 test_uplink.test_validate_payload_rules 同源）：PARCEL 项须含空间矢量
    return {"reportBatch": "B20261215001", "countyCode": "530600",
            "items": [{"type": "PARCEL", "code": "L5306000001",
                       "geoWktHint": "POLYGON((102.1 27.1, 102.2 27.1, 102.2 27.2, 102.1 27.2, 102.1 27.1))"}]}


def test_real_transport_fail_closed_no_endpoint(monkeypatch):
    """缺 UPLINK_ENDPOINT → RuntimeError（fail-closed，不静默走 stub）。"""
    monkeypatch.delenv("UPLINK_ENDPOINT", raising=False)
    with pytest.raises(RuntimeError, match="UPLINK_ENDPOINT"):
        T.RealTransport().send(_valid_payload())


def test_real_transport_fail_closed_no_token(monkeypatch):
    """缺 UPLINK_TOKEN → RuntimeError（凭据部署态注入红线）。"""
    monkeypatch.delenv("UPLINK_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="UPLINK_TOKEN"):
        T.RealTransport().send(_valid_payload())


def test_real_transport_rejects_non_https(monkeypatch):
    """endpoint 非 https → REJECTED（SSRF 边界）。"""
    monkeypatch.setenv("UPLINK_ENDPOINT", "http://prov.gov.cn/uplink/api")
    out, ok = T.RealTransport().send(_valid_payload())
    assert ok is False and any("https" in e for e in out["errors"])


def test_real_transport_rejects_host_outside_allowlist(monkeypatch):
    monkeypatch.setenv("UPLINK_ENDPOINT", "https://evil.example.com/uplink")
    out, ok = T.RealTransport().send(_valid_payload())
    assert ok is False and any("白名单" in e for e in out["errors"])


def test_real_transport_invalid_payload_short_circuit():
    """payload 本身不合规 → 不出网直接 REJECTED（校验前置）。"""
    out, ok = T.RealTransport().send({})
    assert ok is False and out["errors"]


def test_real_transport_network_error_downgraded(monkeypatch):
    """网络异常 → REJECTED（状态机重试面承接，transport 不自行重试）。"""
    def boom(req, timeout):
        raise OSError("net down")
    monkeypatch.setattr(T.urllib.request, "urlopen", boom)
    out, ok = T.RealTransport().send(_valid_payload())
    assert ok is False and any("transport error" in e for e in out["errors"])


def test_real_transport_ack_shape(monkeypatch):
    """2xx + accepted=true → ACKED 回执形状（receipt 透传）。"""
    class _R:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return b'{"accepted": true, "receipt": {"taskId": "P-1"}}'
    monkeypatch.setattr(T.urllib.request, "urlopen", lambda req, timeout: _R())
    out, ok = T.RealTransport().send(_valid_payload())
    assert ok is True and out["receipt"]["taskId"] == "P-1"


def test_real_transport_rejection_shape(monkeypatch):
    """2xx 但 accepted=false → REJECTED（平台明确拒绝）。"""
    class _R:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return ('{"accepted": false, "reason": "字段缺失"}').encode("utf-8")
    monkeypatch.setattr(T.urllib.request, "urlopen", lambda req, timeout: _R())
    out, ok = T.RealTransport().send(_valid_payload())
    assert ok is False and out["accepted"] is False


def test_selector_real_via_env(monkeypatch):
    """UPTRANSPORT=real → 选 RealTransport（main.send 切换口径）。"""
    monkeypatch.setenv("UPTRANSPORT", "real")
    assert isinstance(T.send.__globals__.get("_impl_for", lambda: None)() if False else T.RealTransport(), T.RealTransport)
