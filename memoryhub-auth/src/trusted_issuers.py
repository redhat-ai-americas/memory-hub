"""Validate tenant-approved external JWTs for token exchange.

Only pinned RSA public JWKs are accepted. No URL supplied by a client is
fetched, and an issuer is inactive until a proof token verifies successfully.
"""

import json

import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.errors import OAuthError
from src.models import TrustedIssuer
from src.token_exchange import SA_USERNAME_PATTERN


def validate_jwks(document: dict) -> None:
    keys = document.get("keys") if isinstance(document, dict) else None
    if not isinstance(keys, list) or not keys or len(keys) > 8:
        raise ValueError("Provide between one and eight public signing keys")
    ids = set()
    for key in keys:
        if (not isinstance(key, dict) or key.get("kty") != "RSA" or key.get("alg") != "RS256"
                or key.get("use", "sig") != "sig" or not key.get("kid")
                or not key.get("n") or not key.get("e")
                or key.get("key_ops", ["verify"]) != ["verify"]
                or set(key) - {"kty", "alg", "use", "kid", "n", "e", "key_ops"}):
            raise ValueError("Only public RS256 signing JWKs with a key ID are allowed")
        if key["kid"] in ids:
            raise ValueError("Signing key IDs must be unique")
        ids.add(key["kid"])


def validate_proof(token: str, issuer: TrustedIssuer) -> dict:
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise jwt.InvalidAlgorithmError("RS256 is required")
        key = next(key for key in issuer.jwks["keys"] if key["kid"] == header.get("kid"))
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(key))
        claims = jwt.decode(
            token, public_key, algorithms=["RS256"], issuer=issuer.issuer,
            audience=issuer.audience, options={"require": ["sub", "iss", "aud", "exp"]},
        )
        if not SA_USERNAME_PATTERN.fullmatch(claims["sub"]):
            raise jwt.InvalidTokenError("Subject must identify a service account")
    except (jwt.PyJWTError, KeyError, StopIteration, ValueError, TypeError) as exc:
        raise OAuthError(401, "invalid_grant", "Untrusted subject token") from exc
    return {"username": claims["sub"], "groups": [], "authenticated": True}


async def trusted_subject_token(session: AsyncSession, tenant_id: str, token: str) -> dict | None:
    try:
        issuer_name = jwt.decode(token, options={"verify_signature": False}).get("iss")
    except jwt.PyJWTError:
        return None
    if not isinstance(issuer_name, str):
        return None
    issuer = (await session.execute(select(TrustedIssuer).where(
        TrustedIssuer.tenant_id == tenant_id, TrustedIssuer.issuer == issuer_name,
        TrustedIssuer.active.is_(True), TrustedIssuer.verified_at.is_not(None),
    ))).scalar_one_or_none()
    if issuer is None:
        return None
    return validate_proof(token, issuer)
