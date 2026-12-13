"""gh-iam 安全原语：盐/口令派生（SM3-HMAC 迭代，形态对齐 HSF sm3_pbkdf2）。"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from gh_common.crypto import sm3


def new_salt() -> str:
    """CSPRNG 随机盐（R-18 口径：32 hex 字符）。"""
    return secrets.token_hex(16)


def hash_password(password: str, salt_hex: str) -> str:
    """SM3-HMAC 迭代派生（10000 轮 XOR 链，结构同 HSF sm3_pbkdf2）。"""
    salt = bytes.fromhex(salt_hex)
    if not password:
        password = ""
    out = b""
    block = 0
    pw = password.encode()
    while len(out) < 32:
        msg = salt + block.to_bytes(4, "big")
        u = hmac.new(salt, pw + msg, "sm3" if _sm3_available() else "sha256").digest()
        t = u
        for _ in range(9999):
            u = hmac.new(salt, u, "sm3" if _sm3_available() else "sha256").digest()
            t = bytes(a ^ b for a, b in zip(t, u))
        out += t
        block += 1
    return out.hex()


def _sm3_available() -> bool:
    """OpenSSL ≥3.0 通常带 SM3；不可用时回退 SHA-256（结构不变，如实降级）。"""
    try:
        hmac.new(b"k", b"m", "sm3").digest()
        return True
    except Exception:
        return False
