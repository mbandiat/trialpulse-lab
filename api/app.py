"""TrialPulse lab API: the customer-facing end of the pipeline.

GET /health                              no auth, for load balancer checks
GET /v1/trials/{trial_id}/enrollment     needs a Bearer token with scope enrollment:read

Run:
  uvicorn api.app:app --port 8000
"""
import json
import logging
import os
import time
import uuid

import jwt
import psycopg
from fastapi import FastAPI, Header, HTTPException, Request

SECRET = os.environ.get("JWT_SECRET", "lab-only-signing-secret-at-least-32-bytes-long")
AUDIENCE = "trialpulse-api"
DB = os.environ.get("DATABASE_URL", "postgresql://postgres:lab@localhost:5432/postgres")

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("trialpulse.api")
app = FastAPI(title="TrialPulse lab API")


@app.middleware("http")
async def access_log(request: Request, call_next):
    """One JSON log line per request with a request_id, like a real gateway.
    Logs describe the request, never the patient data."""
    request_id = request.headers.get("x-request-id", uuid.uuid4().hex[:8])
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["x-request-id"] = request_id
        return response
    finally:
        logger.info(json.dumps({
            "request_id": request_id, "method": request.method, "path": request.url.path,
            "status": status, "duration_ms": round((time.perf_counter() - start) * 1000, 1)}))


def check_token(authorization):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing_token")
    try:
        claims = jwt.decode(authorization[7:], SECRET, algorithms=["HS256"], audience=AUDIENCE)
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "token_expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "invalid_token")
    if "enrollment:read" not in claims.get("scope", "").split():
        raise HTTPException(403, "missing_scope")
    return claims


def fetch_enrollment(trial_id: str):
    """Customer isolation: the WHERE trial_id filter is what keeps one customer's data from another."""
    with psycopg.connect(DB, connect_timeout=3) as conn:
        rows = conn.execute(
            "SELECT site_id, patients_enrolled, last_enrollment FROM enrollment_by_site "
            "WHERE trial_id = %s ORDER BY patients_enrolled DESC", (trial_id,)).fetchall()
        refreshed = conn.execute(
            "SELECT last_refreshed FROM refresh_log WHERE table_name = 'enrollment_by_site'").fetchone()
    return rows, (refreshed[0].isoformat() if refreshed else None)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/v1/trials/{trial_id}/enrollment")
def enrollment(trial_id: str, authorization: str | None = Header(None)):
    check_token(authorization)
    try:
        rows, last_refreshed = fetch_enrollment(trial_id)
    except psycopg.OperationalError:
        raise HTTPException(503, "database_unavailable")
    return {
        "trial_id": trial_id,
        "last_refreshed": last_refreshed,
        "sites": [{"site_id": r[0], "patients_enrolled": r[1], "last_enrollment": str(r[2])} for r in rows],
    }
