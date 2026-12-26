"""Multi-user authentication, session tokens, and secure device pairing for Nova AI."""
import base64
from datetime import datetime, timedelta
import hashlib
import hmac
import json
import os
import secrets
import uuid
from nova.memory import _execute, _ph

_AUTH_SECRET = os.getenv("NOVA_AUTH_SECRET", "").strip() or os.getenv("GROQ_API_KEY", "").strip() or "nova-dev-secret-change-in-prod"


def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, expected_hex = stored.split("$", 1)
        actual = _hash_password(password, salt=salt)
        return hmac.compare_digest(actual, f"{salt}${expected_hex}")
    except Exception:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session_token(user_id: str, username: str, ttl_hours: int = 24 * 7) -> str:
    exp = int((datetime.utcnow() + timedelta(hours=ttl_hours)).timestamp())
    payload = json.dumps({"uid": user_id, "usr": username, "exp": exp}, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(_AUTH_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(_AUTH_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("exp", 0)) < int(datetime.utcnow().timestamp()):
            return None
        return {"user_id": data["uid"], "username": data["usr"]}
    except Exception:
        return None


def register_user(username: str, password: str) -> tuple[bool, dict | str]:
    uname = (username or "").strip().lower()
    if len(uname) < 3 or len(password or "") < 6:
        return False, "Username min 3 chars aur password min 6 chars hona chahiye."
    p = _ph()
    existing = _execute(f"SELECT id FROM users WHERE username = {p}", (uname,), fetch="one")
    if existing:
        return False, "Yeh username already registered hai."
    uid = f"usr_{uuid.uuid4().hex[:12]}"
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    _execute(
        f"INSERT INTO users (id, username, password_hash, created_at) VALUES ({p}, {p}, {p}, {p})",
        (uid, uname, _hash_password(password), now),
    )
    token = create_session_token(uid, uname)
    return True, {"user_id": uid, "username": uname, "token": token}


def authenticate_user(username: str, password: str) -> tuple[bool, dict | str]:
    uname = (username or "").strip().lower()
    p = _ph()
    row = _execute(f"SELECT id, username, password_hash FROM users WHERE username = {p}", (uname,), fetch="one")
    if not row or not _verify_password(password or "", row["password_hash"]):
        return False, "Invalid username ya password."
    token = create_session_token(row["id"], row["username"])
    return True, {"user_id": row["id"], "username": row["username"], "token": token}


def create_pairing_code(user_id: str, ttl_minutes: int = 10) -> dict:
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    expires_at = (datetime.utcnow() + timedelta(minutes=ttl_minutes)).strftime("%Y-%m-%d %H:%M:%S")
    p = _ph()
    _execute(
        f"INSERT INTO pairing_codes (code, user_id, expires_at, claimed) VALUES ({p}, {p}, {p}, 0)",
        (code, user_id, expires_at),
    )
    return {"code": code, "expires_in_minutes": ttl_minutes}


def claim_pairing_code(code: str, device_name: str, os_name: str = "") -> tuple[bool, dict | str]:
    clean_code = (code or "").strip().upper()
    if not clean_code:
        return False, "Pairing code required."
    p = _ph()
    row = _execute(
        f"SELECT code, user_id, expires_at, claimed FROM pairing_codes WHERE code = {p}",
        (clean_code,),
        fetch="one",
    )
    if not row or int(row["claimed"]) != 0:
        return False, "Invalid ya already used pairing code."
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    if row["expires_at"] < now_str:
        return False, "Pairing code expire ho gaya hai. Naya code generate karein."

    _execute(f"UPDATE pairing_codes SET claimed = 1 WHERE code = {p}", (clean_code,))
    device_id = f"dev_{uuid.uuid4().hex[:12]}"
    raw_token = secrets.token_urlsafe(32)
    _execute(
        f"INSERT INTO devices (id, user_id, name, os_name, token_hash, last_seen, created_at) VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p})",
        (device_id, row["user_id"], (device_name or "My Laptop")[:60], os_name[:40], _hash_token(raw_token), now_str, now_str),
    )
    return True, {
        "device_id": device_id,
        "device_token": raw_token,
        "user_id": row["user_id"],
        "device_name": (device_name or "My Laptop")[:60],
    }


def verify_device_token(device_id: str, device_token: str) -> dict | None:
    if not device_id or not device_token:
        return None
    p = _ph()
    row = _execute(
        f"SELECT id, user_id, name, os_name, token_hash FROM devices WHERE id = {p}",
        (device_id,),
        fetch="one",
    )
    if not row or not hmac.compare_digest(_hash_token(device_token), row["token_hash"]):
        return None
    return {"device_id": row["id"], "user_id": row["user_id"], "name": row["name"], "os_name": row["os_name"]}


def touch_device(device_id: str) -> None:
    p = _ph()
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    _execute(f"UPDATE devices SET last_seen = {p} WHERE id = {p}", (now_str, device_id))


def list_user_devices(user_id: str) -> list[dict]:
    p = _ph()
    rows = _execute(
        f"SELECT id, name, os_name, last_seen FROM devices WHERE user_id = {p} ORDER BY created_at DESC",
        (user_id,),
        fetch="all",
    )
    return [{"device_id": r["id"], "name": r["name"], "os_name": r["os_name"], "last_seen": r["last_seen"]} for r in rows]
