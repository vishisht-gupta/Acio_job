"""Small crypto helpers: hashing, encrypting TMS keys at rest, signed tokens."""
import base64
import hashlib
import hmac
import time

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tenant_ref(api_key: str) -> str:
    """Stable, non-reversible id for a TMS api key (safe to log and store)."""
    return sha("tenant:" + api_key)[:16]


def phone_hash(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = "".join(ch for ch in phone if ch.isdigit())[-10:]
    return sha("phone:" + settings.secret_key + ":" + digits)


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(("fernet:" + settings.secret_key).encode()).digest())
    return Fernet(key)


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def _sign(value: str) -> str:
    return hmac.new(settings.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()[:20]


def chat_token(conversation_id: str) -> str:
    """Unguessable link token for the customer web chat."""
    return f"{conversation_id}.{_sign('chat:' + conversation_id)}"


def verify_chat_token(token: str) -> str | None:
    if "." not in token:
        return None
    cid, sig = token.rsplit(".", 1)
    return cid if hmac.compare_digest(sig, _sign("chat:" + cid)) else None


def ops_session(username: str, ttl: int = 12 * 3600) -> str:
    exp = str(int(time.time()) + ttl)
    payload = f"{username}|{exp}"
    return f"{payload}|{_sign('ops:' + payload)}"


def verify_ops_session(token: str | None) -> str | None:
    if not token or token.count("|") != 2:
        return None
    username, exp, sig = token.split("|")
    if not hmac.compare_digest(sig, _sign(f"ops:{username}|{exp}")):
        return None
    if int(exp) < time.time():
        return None
    return username
