import base64
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ROOT = Path(__file__).resolve().parent.parent


def encrypt_payload(data: dict, passphrase: str) -> dict:
    salt = os.urandom(16)
    iv = os.urandom(12)
    iterations = 150_000
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    key = kdf.derive(passphrase.encode("utf-8"))
    ct = AESGCM(key).encrypt(iv, json.dumps(data, ensure_ascii=False).encode("utf-8"), None)
    return {
        "v": 1,
        "iter": iterations,
        "salt": base64.b64encode(salt).decode("ascii"),
        "iv": base64.b64encode(iv).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
    }


def build_encrypted_dashboard_data(passphrase: str) -> Path:
    latest = json.loads((ROOT / "data/latest.json").read_text(encoding="utf-8"))
    history_path = ROOT / "data/history.json"
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    bundle = {"latest": latest, "history": history}
    enc = encrypt_payload(bundle, passphrase)
    out = ROOT / "dashboard/data.enc.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(enc), encoding="utf-8")
    return out


if __name__ == "__main__":
    pw = os.environ.get("DASHBOARD_PASSPHRASE", "").strip()
    if not pw:
        raise SystemExit("Set DASHBOARD_PASSPHRASE to build encrypted dashboard data.")
    path = build_encrypted_dashboard_data(pw)
    print("Encrypted dashboard data written to:", path)
