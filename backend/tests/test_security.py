import hashlib
import hmac

from app.core.security import verify_github_signature

SECRET = "test-webhook-secret"


def _sign(payload: bytes, secret: str = SECRET) -> str:
    digest = hmac.new(key=secret.encode("utf-8"), msg=payload, digestmod=hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_accepts_correctly_signed_payload():
    payload = b'{"action": "completed"}'
    signature = _sign(payload)
    assert verify_github_signature(payload, signature, SECRET) is True


def test_rejects_tampered_payload():
    payload = b'{"action": "completed"}'
    signature = _sign(payload)
    tampered = b'{"action": "cancelled"}'
    assert verify_github_signature(tampered, signature, SECRET) is False


def test_rejects_signature_from_wrong_secret():
    payload = b'{"action": "completed"}'
    signature = _sign(payload, secret="wrong-secret")
    assert verify_github_signature(payload, signature, SECRET) is False


def test_rejects_missing_signature_header():
    payload = b'{"action": "completed"}'
    assert verify_github_signature(payload, None, SECRET) is False


def test_rejects_malformed_signature_header():
    payload = b'{"action": "completed"}'
    assert verify_github_signature(payload, "not-a-real-signature", SECRET) is False


def test_rejects_signature_missing_algorithm_prefix():
    payload = b'{"action": "completed"}'
    digest = hmac.new(key=SECRET.encode("utf-8"), msg=payload, digestmod=hashlib.sha256).hexdigest()
    # Correct digest, but without the "sha256=" prefix GitHub always sends - must not pass.
    assert verify_github_signature(payload, digest, SECRET) is False
