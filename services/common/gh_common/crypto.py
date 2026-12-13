"""gh_common.crypto——SM3 摘要 / 口令派生 / AESGCM 字段加密（**如实命名**：AES-256-GCM，
不称 SM4——DV-IAS S1 教训）。密钥 env `GH_FIELD_KEY`（32 字节 hex），缺失 fail-closed。"""
from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_FIELD_KEY_ENV = "GH_FIELD_KEY"     # 32 字节 hex；缺失/短即抛异常，禁止源码内置回退


def _field_key() -> bytes:
    raw = os.environ.get(_FIELD_KEY_ENV, "")
    if not raw:
        raise RuntimeError(f"env {_FIELD_KEY_ENV} 未设置（fail-closed：值由 gh-secrets 注入）")
    key = bytes.fromhex(raw)
    if len(key) != 32:
        raise RuntimeError(f"env {_FIELD_KEY_ENV} 必须为 32 字节 hex（实得 {len(key)} 字节）")
    return key


def sm3(data: bytes) -> str:
    h = hashes.Hash(hashes.SM3())
    h.update(data)
    return h.finalize().hex()


def field_encrypt(plaintext: str) -> str:
    """AES-256-GCM 加密 → base64(nonce||ciphertext)。nonce 12 字节随机。"""
    key = _field_key()
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode("ascii")


def field_decrypt(token: str) -> str:
    key = _field_key()
    blob = base64.b64decode(token)
    nonce, ct = blob[:12], blob[12:]
    return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
