"""出站请求守卫单测（hsf_common/outbound.py，ADR-HSF-047）：四条规则各自承重。

解析类用例替换 `socket.getaddrinfo`（单测不出网）；取数类用例替换连接工厂；最后一条用真实
的本地环回 HTTP 服务证明「守卫在真实调用路径上生效」——对 127.0.0.1 的请求在任何连接发生
之前就被拒绝，服务端的处理器一次都不会被调用。
"""
import http.client
import http.server
import ipaddress
import json
import socket
import threading

import pytest

from hsf_common import outbound

PUBLIC = "93.184.216.34"          # 全球可路由（example.com 历史地址）
PRIVATE = "10.1.2.3"


def _family(text):
    return socket.AF_INET6 if ipaddress.ip_address(text).version == 6 else socket.AF_INET


def _resolver(*addresses, raises=None):
    """假的 getaddrinfo：记录调用并返回给定地址。"""
    def fake(host, port, **kw):
        fake.calls.append((host, port))
        if raises is not None:
            raise raises
        return [(_family(a), 1, 6, "", (a, port)) for a in addresses]
    fake.calls = []
    return fake


# ── 规则 2：地址判定 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    (PUBLIC, True), ("1.1.1.1", True), ("2606:4700::1111", True),
    ("127.0.0.1", False), ("0.0.0.0", False), ("10.0.0.1", False), ("172.16.5.6", False),
    ("192.168.1.1", False), ("169.254.169.254", False),          # 云元数据地址
    ("100.64.0.1", False), ("224.0.0.1", False), ("240.0.0.1", False),
    ("255.255.255.255", False), ("192.0.2.1", False), ("198.51.100.1", False),
    ("::", False), ("::1", False), ("fc00::1", False), ("fe80::1", False), ("ff02::1", False),
    ("::ffff:10.0.0.1", False), ("::ffff:93.184.216.34", True),  # IPv4 映射：按内嵌地址判定
    ("2002:0a00:0001::1", False), ("2002:5db8:d822::1", True),   # 6to4
    ("64:ff9b::a00:1", False), ("64:ff9b::5db8:d822", True),      # NAT64 众所周知前缀
])
def test_routable_truth_table(text, expected):
    assert outbound.routable(ipaddress.ip_address(text)) is expected


# ── 规则 1/2：URL 校验与解析 ─────────────────────────────────────────────

def test_resolve_accepts_routable_host(monkeypatch):
    fake = _resolver(PUBLIC)
    monkeypatch.setattr(outbound.socket, "getaddrinfo", fake)
    assert outbound.resolve_public("https://weather.example.test/daily?a=1") == (
        "weather.example.test", 443, PUBLIC)
    assert fake.calls == [("weather.example.test", 443)]


def test_resolve_honours_port_and_normalises_host(monkeypatch):
    monkeypatch.setattr(outbound.socket, "getaddrinfo", _resolver(PUBLIC))
    assert outbound.resolve_public("HTTP://Weather.Example.Test.:8080/x") == (
        "weather.example.test", 8080, PUBLIC)


@pytest.mark.parametrize("url", [
    "ftp://weather.example.test/daily", "file:///etc/passwd", "gopher://x.example/",
    "weather.example.test/daily", "https://user:secret@weather.example.test/daily",
    "https://@weather.example.test/", "https:///daily", "https://weather.example.test:notaport/",
    "https://weather.example.test:99999/",
])
def test_resolve_rejects_scheme_credentials_and_malformed_before_dns(monkeypatch, url):
    fake = _resolver(PUBLIC)
    monkeypatch.setattr(outbound.socket, "getaddrinfo", fake)
    with pytest.raises(outbound.OutboundError):
        outbound.resolve_public(url)
    assert fake.calls == []                 # 规则 1 在任何解析之前生效


@pytest.mark.parametrize("addresses", [
    ["127.0.0.1"], ["10.0.0.5"], ["169.254.169.254"], ["::1"], ["fd00::1"],
    ["::ffff:192.168.1.1"], ["2002:7f00:0001::"], ["64:ff9b::c0a8:0101"],
    [PUBLIC, "10.0.0.5"],                   # 一条公网 + 一条私网：全部地址都必须可路由
    ["10.0.0.5", PUBLIC],
])
def test_resolve_rejects_non_routable_answers(monkeypatch, addresses):
    monkeypatch.setattr(outbound.socket, "getaddrinfo", _resolver(*addresses))
    with pytest.raises(outbound.OutboundError, match="non-routable"):
        outbound.resolve_public("https://weather.example.test/daily")


def test_resolve_rejects_unresolvable_and_empty_answers(monkeypatch):
    monkeypatch.setattr(outbound.socket, "getaddrinfo", _resolver(raises=OSError("nx")))
    with pytest.raises(outbound.OutboundError, match="could not be resolved"):
        outbound.resolve_public("https://weather.example.test/daily")
    monkeypatch.setattr(outbound.socket, "getaddrinfo", _resolver())
    with pytest.raises(outbound.OutboundError, match="no addresses"):
        outbound.resolve_public("https://weather.example.test/daily")


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "[::1]",
                                  "[::ffff:10.0.0.1]", "[fe80::1%25eth0]"])
def test_resolve_rejects_private_literals_without_dns(monkeypatch, host):
    fake = _resolver(PUBLIC)
    monkeypatch.setattr(outbound.socket, "getaddrinfo", fake)
    with pytest.raises(outbound.OutboundError):
        outbound.resolve_public(f"https://{host}/latest/meta")
    assert fake.calls == []                 # IP 字面量不经过 DNS


def test_resolve_rejects_decimal_loopback_via_resolver(monkeypatch):
    """2130706433 是 127.0.0.1 的十进制写法：解析器还原成环回地址后仍被拒。"""
    monkeypatch.setattr(outbound.socket, "getaddrinfo", _resolver("127.0.0.1"))
    with pytest.raises(outbound.OutboundError, match="non-routable"):
        outbound.resolve_public("https://2130706433/latest/meta")


def test_resolve_accepts_global_literal_without_dns(monkeypatch):
    fake = _resolver(PRIVATE)               # 若误走 DNS，这里会解析成私网而失败
    monkeypatch.setattr(outbound.socket, "getaddrinfo", fake)
    assert outbound.resolve_public("http://93.184.216.34:8080/x") == (PUBLIC, 8080, PUBLIC)
    assert fake.calls == []


# ── 规则 3/4：取数 ───────────────────────────────────────────────────────

class _FakeResponse:
    def __init__(self, spec):
        self.status, self._body, self._declared = spec["status"], spec["body"], spec["declared"]

    def getheader(self, name):
        return self._declared

    def read(self, n=-1):
        return self._body if n < 0 else self._body[:n]


class _FakeConnection:
    spec = {}
    made = []
    error = None

    def __init__(self, host, port, pinned, timeout):
        self.args, self.sent, self.closed = (host, port, pinned, timeout), None, False
        type(self).made.append(self)

    def request(self, method, target, headers=None):
        if type(self).error is not None:
            raise type(self).error
        self.sent = (method, target, dict(headers or {}))

    def getresponse(self):
        return _FakeResponse(type(self).spec)

    def close(self):
        self.closed = True


def _ok(body=b'{"ok": 1}', status=200, declared=None):
    return {"status": status, "body": body, "declared": declared}


@pytest.fixture()
def wire(monkeypatch):
    """把取数路径接到假连接上：DNS 解析为公网地址，连接类换成可编程的假连接。"""
    _FakeConnection.made, _FakeConnection.error = [], None
    _FakeConnection.spec = _ok()
    monkeypatch.setattr(outbound, "_connection", _FakeConnection)
    monkeypatch.setattr(outbound, "_secure_connection", _FakeConnection)
    monkeypatch.setattr(outbound.socket, "getaddrinfo", _resolver(PUBLIC))
    return _FakeConnection


URL = "https://weather.example.test/daily?lat=25.04&date=2026-12-12"


def test_get_json_pins_address_and_forwards_request(wire):
    assert outbound.get_json(URL, headers={"Authorization": "Bearer t"}, timeout=3.0) == {"ok": 1}
    conn = wire.made[0]
    assert conn.args == ("weather.example.test", 443, PUBLIC, 3.0)    # 连接地址 = 已校验地址
    method, target, headers = conn.sent
    assert (method, target) == ("GET", "/daily?lat=25.04&date=2026-12-12")
    assert headers == {"Authorization": "Bearer t"}
    assert conn.closed


def test_get_json_defaults_path_and_port(wire):
    outbound.get_json("http://weather.example.test")
    assert wire.made[0].args[1] == 80 and wire.made[0].sent[1] == "/"


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308, 400, 401, 404, 500])
def test_get_json_never_follows_redirects_or_accepts_error_status(wire, status):
    _FakeConnection.spec = _ok(body=b"", status=status)
    with pytest.raises(outbound.OutboundError, match="status"):
        outbound.get_json(URL)
    assert len(wire.made) == 1 and wire.made[0].closed     # 对重定向目标没有第二次连接


def test_get_json_enforces_body_limit(wire):
    _FakeConnection.spec = _ok(body=json.dumps({"pad": "x" * 500}).encode())
    with pytest.raises(outbound.OutboundError, match="size limit"):
        outbound.get_json(URL, max_bytes=64)
    assert wire.made[0].closed
    assert outbound.get_json(URL, max_bytes=4096) == {"pad": "x" * 500}     # 限内照常返回


def test_get_json_rejects_declared_oversize(wire):
    _FakeConnection.spec = _ok(declared=str(outbound.MAX_BODY_BYTES + 1))
    with pytest.raises(outbound.OutboundError, match="size limit"):
        outbound.get_json(URL)
    assert wire.made[0].closed


def test_get_json_rejects_non_object_payload(wire):
    _FakeConnection.spec = _ok(body=b"[1, 2, 3]")
    with pytest.raises(outbound.OutboundError, match="not a JSON object"):
        outbound.get_json(URL)
    assert wire.made[0].closed


def test_get_json_propagates_transport_and_decode_errors(wire):
    _FakeConnection.error = http.client.RemoteDisconnected("peer closed")
    with pytest.raises(http.client.HTTPException):
        outbound.get_json(URL)
    assert wire.made[0].closed
    _FakeConnection.error, _FakeConnection.spec = None, _ok(body=b"not-json")
    with pytest.raises(ValueError):
        outbound.get_json(URL)
    assert wire.made[1].closed


def test_pinned_connections_use_validated_address_and_hostname_sni(monkeypatch):
    seen = {}

    class _Sock:
        pass

    def fake_create(address, timeout, source_address=None):
        seen["address"] = address
        return _Sock()

    monkeypatch.setattr(outbound.socket, "create_connection", fake_create)
    outbound._PinnedHTTPConnection("weather.example.test", 443, PUBLIC, 2.0).connect()
    assert seen["address"] == (PUBLIC, 443)                 # 不按主机名做第二次解析
    wrapped = {}

    class _Ctx:
        def wrap_socket(self, sock, server_hostname=None):
            wrapped["sni"] = server_hostname
            return sock

    secure = outbound._PinnedHTTPSConnection("[2606:4700::1111]", 443, "2606:4700::1111", 2.0)
    secure._context = _Ctx()
    secure.connect()
    assert seen["address"] == ("2606:4700::1111", 443)
    assert wrapped["sni"] == "2606:4700::1111"               # SNI/证书校验仍用主机名（无方括号）


# ── 真实调用路径：环回服务一次都不该被碰到 ───────────────────────────────

def test_real_loopback_request_is_refused_before_connecting():
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"secret": 1}')

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        for url in (f"http://127.0.0.1:{port}/latest", f"http://localhost:{port}/latest",
                    f"http://[::1]:{port}/latest"):
            with pytest.raises(outbound.OutboundError):
                outbound.get_json(url)
        assert hits == []                  # 没有任何连接到达环回服务
    finally:
        server.shutdown()
        server.server_close()
