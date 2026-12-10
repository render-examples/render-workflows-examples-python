import hashlib
import hmac


def signature_ok(secret: bytes, body: bytes, header: str | None) -> bool:
    """Check X-Hub-Signature-256: "sha256=" + the HMAC-SHA256 hex digest of the body."""
    if not header:
        return False
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    # compare_digest takes the same time wherever the strings differ, so the
    # response time doesn't leak how much of a forged signature was right.
    return hmac.compare_digest(expected.encode(), header.encode())
