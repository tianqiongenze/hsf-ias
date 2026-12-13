"""gh_common.sso——与 HSF 的 SSO 令牌交换（契约 docs/30 §4-3：不共享密钥，验签后按 claims 重签）。

HSF 侧签发：HS256（GH 联盟域内）/RS256（R-31 演进）——本模块按 HSF 公开 JWKS/公钥验签。
"""
from __future__ import annotations

import os

import jwt as pyjwt


def verify_hsf_token(token: str) -> dict:
    """验签 HSF 令牌：HS256 用 HSF_JWT_SECRET（联调态共享）或 RS256 用 HSF_JWT_PUBLIC_KEY。

    返回 claims；失败抛 PyJWT 异常（调用方转 UNAUTHENTICATED）。aud/iss 不校验（内网联盟域）。
    """
    alg = os.environ.get("HSF_JWT_ALG", "HS256").upper()
    if alg == "RS256":
        key = os.environ.get("HSF_JWT_PUBLIC_KEY", "")
        if not key:
            raise RuntimeError("HSF_JWT_ALG=RS256 但 HSF_JWT_PUBLIC_KEY 未注入（fail-closed）")
        kwargs = {"key": key}
    else:
        key = os.environ.get("HSF_JWT_SECRET", "")
        if not key:
            raise RuntimeError("HSF_JWT_SECRET 未注入（SSO 交换 fail-closed：与 HSF 联调需双方约定）")
        kwargs = {"key": key}
    kwargs["algorithms"] = [alg]
    return pyjwt.decode(token, **kwargs)
