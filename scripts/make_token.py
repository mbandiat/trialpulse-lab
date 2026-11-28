"""Make a test access token (JWT) for the lab API.

LAB ONLY. A real identity provider signs tokens with a private key (RS256)
and you never see its secret. HS256 with a shared secret keeps the lab simple.

Usage:
  python scripts/make_token.py                       # valid for 1 hour, scope enrollment:read
  python scripts/make_token.py 5                     # DRILL 4: expires in 5 seconds
  python scripts/make_token.py 3600 "other:read"     # DRILL 5: wrong scope -> 403
"""
import os
import sys
import time

import jwt

SECRET = os.environ.get("JWT_SECRET", "lab-only-signing-secret-at-least-32-bytes-long")

ttl = int(sys.argv[1]) if len(sys.argv) > 1 else 3600
scope = sys.argv[2] if len(sys.argv) > 2 else "enrollment:read"

print(jwt.encode(
    {"sub": "user-8812", "aud": "trialpulse-api", "iss": "trialpulse-lab-idp",
     "scope": scope, "iat": int(time.time()), "exp": int(time.time()) + ttl},
    SECRET, algorithm="HS256"))
