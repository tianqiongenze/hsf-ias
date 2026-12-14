"""出站请求守卫——服务端向外取数的唯一入口（docs/28 G-02 代码半边，ADR-HSF-047）。

修复前的状况：全仓唯一的服务端出站取数是 `iot/app/et0.py` 的气象适配器，只校验了
`https://` 前缀——主机指向 localhost、环回、私网或保留地址时照样发请求；且 urllib 默认
跟随重定向，公网对端一个 302 就能把请求带回内网。`WEATHER_URL` 虽是部署期注入的已授权
配置而非用户输入，但「配置写错」与「对端被攻破」同样能造成服务端请求伪造，出站边界必须
在代码里成立，而不是寄托在配置正确上。

规则（四条，缺一不可）：

1. 仅允许 http/https；URL 里不得内嵌凭据（`user:pass@host`）。
2. 发请求前校验主机：**先解析出全部地址，再逐个判定**——localhost、环回、私有、链路本地、
   组播、保留及其他非全球可路由地址一律拒绝（IPv4 映射 / 6to4 / Teredo / NAT64 内嵌地址按
   其内嵌的 IPv4 判定）。只看字符串前缀的黑名单挡不住「公网域名解析到 10.x」与
   「私网 IP 的十进制/八进制写法」，正向解析才挡得住。
3. 校验与连接之间**不做第二次解析**：连接固定到已校验的地址（防 DNS 重绑定），
   TLS 的 SNI 与证书校验仍用主机名。
4. 不跟随重定向——3xx 一律按失败处理；响应体设上限，超限即失败。

只用标准库，不改任何调用方的数据契约。守卫拒绝抛 `OutboundError`（`ValueError` 子类）；
传输层与对端错误（`OSError` / `http.client.HTTPException` / JSON 解码失败）原样抛出，
由调用方按各自的 fail-closed 口径处置。
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import urllib.parse

MAX_BODY_BYTES = 1 << 20          # 1 MiB：FAO 日值 JSON 远小于此，超限即视为异常对端
ALLOWED_SCHEMES = ("http", "https")

# NAT64 众所周知前缀：Python 的 is_global 不拆它，内嵌私网 IPv4 需单独判定
_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")


class OutboundError(ValueError):
    """出站 URL 未通过校验，或对端返回了不允许的响应（重定向 / 非 200 / 超限）。"""


def routable(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """一个已解析地址是否全球可路由；映射/隧道地址按其内嵌的 IPv4 判定。"""
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped if ip.ipv4_mapped is not None else ip.sixtofour
        if embedded is None and ip.teredo is not None:
            embedded = ip.teredo[1]          # (服务器, 客户端)：客户端地址才是对端真实位置
        if embedded is None and ip in _NAT64_WELL_KNOWN:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            ip = embedded
    # is_global 单独不够：组播地址（224/4、ff00::/8）在 CPython 里仍判 True，须逐类显式排除
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified
                                 or ip.is_loopback or ip.is_link_local)


def _check_literal(host: str) -> str | None:
    """主机是 IP 字面量时直接判定（不经过 DNS）；不是字面量返回 None。"""
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])    # 去 IPv6 zone id
    except ValueError:
        return None
    if not routable(ip):
        raise OutboundError(f"outbound host {host} is not a globally routable address")
    return str(ip)


def resolve_public(url: str) -> tuple[str, int, str]:
    """校验出站 URL 并解析主机，返回 (主机名, 端口, 已校验的连接地址)。

    主机名解析出的地址**全部**必须全球可路由——只看第一个地址会让「一条公网 + 一条私网」
    的应答漏过去；连接地址取列表首条，调用方不得再按主机名重新解析。
    """
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
        host = (parts.hostname or "").strip(".").lower()
    except ValueError:
        raise OutboundError("outbound URL is malformed") from None
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise OutboundError("only http/https outbound URLs are allowed")
    if "@" in parts.netloc:                # 只要带 userinfo 段就拒（空口令同样不接受）
        raise OutboundError("credentials in outbound URLs are not allowed")
    if not host:
        raise OutboundError("outbound URL has no host")
    port = port or (443 if parts.scheme.lower() == "https" else 80)
    literal = _check_literal(host)
    if literal is not None:
        return host, port, literal
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise OutboundError(f"outbound host {host} could not be resolved") from None
    addresses = [info[4][0] for info in infos]
    if not addresses:
        raise OutboundError(f"outbound host {host} resolved to no addresses")
    checked: list[str] = []
    for text in addresses:
        try:
            ip = ipaddress.ip_address(text.split("%", 1)[0])
        except ValueError:
            raise OutboundError(f"outbound host {host} resolved to an unparsable address") from None
        if not routable(ip):
            raise OutboundError(
                f"outbound host {host} resolves to non-routable address {text}")
        checked.append(str(ip))
    return host, port, checked[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """连接固定到已校验地址；`self.host` 保留主机名（含非默认端口）供 Host 头使用。"""

    def __init__(self, host: str, port: int, pinned: str, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._pinned = pinned

    def connect(self):
        self.sock = socket.create_connection((self._pinned, self.port), self.timeout,
                                             self.source_address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """同上；TLS 仍按主机名做 SNI 与证书校验（默认上下文 = 系统 CA + 主机名校验）。"""

    def __init__(self, host: str, port: int, pinned: str, timeout: float):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._hostname, self._pinned = host.strip("[]"), pinned

    def connect(self):
        sock = socket.create_connection((self._pinned, self.port), self.timeout,
                                        self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self._hostname)


# 连接工厂单列成模块级名字：单测据此替换，不必真的出网
_connection = _PinnedHTTPConnection
_secure_connection = _PinnedHTTPSConnection


def get_json(url: str, *, headers: dict | None = None, timeout: float = 5.0,
             max_bytes: int = MAX_BODY_BYTES) -> dict:
    """GET 一个外部 URL 并把响应体解析为 JSON 对象；四条守卫规则在此生效。"""
    host, port, pinned = resolve_public(url)
    parts = urllib.parse.urlsplit(url)
    target = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
    secure = parts.scheme.lower() == "https"
    factory = _secure_connection if secure else _connection
    # IPv6 字面量主机要带方括号才是合法的 Host 头（urlsplit 的 hostname 去掉了括号）
    connection = factory(f"[{host}]" if ":" in host else host, port, pinned, timeout)
    try:
        connection.request("GET", target, headers=dict(headers or {}))
        response = connection.getresponse()
        if response.status != 200:
            # 301/302/307 在这里与 500 同样是失败：跟随重定向等于放弃第 2、3 条规则
            raise OutboundError(f"outbound response status {response.status} is not accepted")
        declared = response.getheader("Content-Length")
        if declared and declared.isdigit() and int(declared) > max_bytes:
            raise OutboundError("outbound response body exceeds the size limit")
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise OutboundError("outbound response body exceeds the size limit")
        payload = json.loads(body.decode("utf-8"))
    finally:
        connection.close()
    if not isinstance(payload, dict):
        raise OutboundError("outbound response is not a JSON object")
    return payload
