"""跨语言兼容的密码学原语：确定性 JSON、Ed25519 策略签验、scrypt PIN、SHA-256 哈希链。

与 TypeScript ``@sgu-acw/contest-protocol`` 保持字节级一致。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

GENESIS_HASH = "0" * 64
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


def canonical_json(obj: Any) -> str:
    """递归按字典序排序键的紧凑 JSON 序列化。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def generate_ed25519_keypair() -> tuple[str, str]:
    """返回 ``(public_key_pem, private_key_pem)``。"""
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    pub_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    return pub_pem, priv_pem


def sign_policy_bundle(
    policy: dict[str, Any], private_key_pem: str, public_key_pem: str
) -> dict[str, Any]:
    priv = serialization.load_pem_private_key(private_key_pem.encode("ascii"), password=None)
    assert isinstance(priv, Ed25519PrivateKey)
    payload = canonical_json(policy).encode("utf-8")
    sig_b64 = base64.b64encode(priv.sign(payload)).decode("ascii")
    return {
        "schema_version": "0.2.0",
        "policy": policy,
        "public_key_pem": public_key_pem,
        "signature_b64": sig_b64,
    }


def verify_policy_envelope(
    envelope: dict[str, Any],
    expected_public_key_pem: str | None = None,
) -> tuple[bool, str | None]:
    if not isinstance(envelope, dict) or envelope.get("schema_version") != "0.2.0":
        return False, "不支持的策略包版本号"
    policy = envelope.get("policy")
    pub_pem = envelope.get("public_key_pem")
    sig_b64 = envelope.get("signature_b64")
    if not isinstance(policy, dict) or not isinstance(pub_pem, str) or not isinstance(sig_b64, str):
        return False, "策略包缺少必要签名字段"
    if expected_public_key_pem and pub_pem.strip() != expected_public_key_pem.strip():
        return False, "策略包公钥与赛事签发公钥不一致"
    try:
        pub = serialization.load_pem_public_key(pub_pem.encode("ascii"))
        if not isinstance(pub, Ed25519PublicKey):
            return False, "公钥算法非 Ed25519"
        sig = base64.b64decode(sig_b64, validate=True)
        pub.verify(sig, canonical_json(policy).encode("utf-8"))
        return True, None
    except (InvalidSignature, ValueError, TypeError) as exc:
        return False, f"Ed25519 签名校验失败：{exc}"


def hash_unlock_pin(pin: str) -> str:
    cleaned = pin.strip()
    if not cleaned:
        raise ValueError("应急 PIN 不能为空")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        cleaned.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${dk.hex()}"


def verify_unlock_pin(pin: str, encoded_hash: str | None) -> bool:
    if not encoded_hash or not pin:
        return False
    parts = encoded_hash.strip().split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        derived = hashlib.scrypt(
            pin.strip().encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except (ValueError, TypeError):
        return False


def compute_entry_hash(prev_hash: str, seq: int, payload: dict[str, Any]) -> str:
    preimage = f"{prev_hash}|{seq}|{canonical_json(payload)}"
    return sha256_hex(preimage)


def verify_audit_chain(
    entries: list[dict[str, Any]],
    expected_head_hash: str | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    prev_hash = GENESIS_HASH
    prev_mono = -1

    for idx, entry in enumerate(entries):
        expected_seq = idx + 1
        seq = entry.get("seq")
        if seq != expected_seq:
            errors.append(f"第 {expected_seq} 条序号不连续：期望 {expected_seq}，实际 {seq}")
        if entry.get("prev_hash") != prev_hash:
            errors.append(f"seq={seq} 的 prev_hash 与前一条 entry_hash 不一致")
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            errors.append(f"seq={seq} 缺少 payload 对象")
            continue
        recomputed = compute_entry_hash(str(entry.get("prev_hash", "")), int(seq or 0), payload)
        if entry.get("entry_hash") != recomputed:
            errors.append(f"seq={seq} 的 entry_hash 校验失败，内容可能被篡改")
        mono = payload.get("mono_ms")
        if isinstance(mono, (int, float)):
            if mono < prev_mono:
                errors.append(f"seq={seq} 单调时钟倒退（{mono} < {prev_mono}）")
            prev_mono = mono
        prev_hash = str(entry.get("entry_hash", ""))

    head_hash = str(entries[-1].get("entry_hash", GENESIS_HASH)) if entries else GENESIS_HASH
    if expected_head_hash is not None and head_hash != expected_head_hash:
        errors.append(f"报告 head_hash 不匹配：期望 {expected_head_hash}，实际 {head_hash}")

    return {
        "valid": len(errors) == 0,
        "entry_count": len(entries),
        "head_hash": head_hash,
        "errors": errors,
    }
