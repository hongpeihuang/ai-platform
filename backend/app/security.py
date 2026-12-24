"""密码哈希与登录令牌（不依赖第三方 JWT 库，便于离线部署）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Optional

from .config import ACCESS_TOKEN_EXPIRE_DAYS, PLATFORM_SECRET

_PBKDF2_ITERATIONS = 200_000


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256 加盐哈希，格式 pbkdf2_sha256$迭代次数$盐$摘要。"""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${_b64encode(salt)}${_b64encode(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    """恒定时间校验密码哈希，任何格式异常均视为不匹配。"""
    try:
        scheme, iterations, salt_text, digest_text = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt = _b64decode(salt_text)
        expected = _b64decode(digest_text)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except Exception:  # noqa: BLE001 - 脏数据直接判失败
        return False


def create_access_token(user_id: int) -> str:
    """签发 HMAC 签名的访问令牌：base64(payload).base64(signature)。"""
    now = int(time.time())
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + ACCESS_TOKEN_EXPIRE_DAYS * 86400,
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signature = hmac.new(PLATFORM_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def decode_access_token(token: str) -> Optional[int]:
    """验证令牌签名与有效期，成功返回用户 id，失败返回 None。"""
    try:
        body, signature_text = token.split(".", 1)
        expected = hmac.new(
            PLATFORM_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected, _b64decode(signature_text)):
            return None
        payload = json.loads(_b64decode(body).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return int(payload["sub"])
    except Exception:  # noqa: BLE001 - 任何异常都按无效令牌处理
        return None
