import re
from fastapi import FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional, Dict, Any

app = FastAPI()

# In-memory storage state
STATE = {
    "teams": {},          # team_id -> {"team_id": ..., "token": ...}
    "deployments": {},    # deployment_id -> {"deployment_id": ..., "team_id": ..., "criticality": ..., "windows": [...], "packages": [...], "last_scan_day": ...}
    "tokens": {},         # token -> role ("feed", "scanner", "ops", or team_id)
    "role_tokens": {      # role -> current_token
        "feed": None,
        "scanner": None,
        "ops": None
    },
    "releases": {},       # package -> set of versions
    "release_days": {},   # (package, version) -> day
    "advisories": {},     # advisory_id -> advisory object
    "scans": [],          # list of scan records or deployment scan history
    "changes": [],        # list of change records
    "plans": {},          # day -> plan object
    "highest_day": 0,
    "idempotency_store": {} # (caller_id, key) -> {"body": ..., "status": ..., "response": ...}
}

VERSION_REGEX = re.compile(r"^(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})$")
PACKAGE_REGEX = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ID_REGEX = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

def validate_version(v: str) -> bool:
    return bool(VERSION_REGEX.match(v))

def compare_versions(v1: str, v2: str) -> int:
    parts1 = list(map(int, v1.split('.')))
    parts2 = list(map(int, v2.split('.')))
    if parts1 < parts2:
        return -1
    elif parts1 > parts2:
        return 1
    return 0

def version_in_range(v: str, rng: dict) -> bool:
    intro = rng.get("introduced")
    fixed = rng.get("fixed")
    if intro is not None and compare_versions(v, intro) < 0:
        return False
    if fixed is not None and compare_versions(v, fixed) >= 0:
        return False
    return True

def version_in_advisory_ranges(v: str, ranges: list) -> bool:
    for r in ranges:
        if version_in_range(v, r):
            return True
    return False

def get_fix_by(opened_day: int, severity: int) -> int:
    if severity >= 90:
        return opened_day + 7
    elif severity >= 70:
        return opened_day + 30
    elif severity >= 40:
        return opened_day + 90
    else:
        return opened_day + 180

def compute_exposures_at_day(current_day: int):
    # Recompute or compute all currently open exposures up to current_day
    # An exposure opens when deployment runs package inside advisory range
    exposures = []
    # To determine exposures correctly, we trace history of scans, changes, releases, advisories, plans up to current_day.
    # For Stage 1 simplicity, let's build state history or compute dynamically.
    return exposures

# Helper for error response
def err_resp(status_code: int, code: str, message: str):
    return JSONResponse(status_code=status_code, content={"error": {"code": code, "message": message}})

@app.get("/health")
def health():
    return Response(status_code=200)

@app.post("/_test/reset")
async def test_reset(request: Request):
    try:
        body = await request.json()
    except Exception:
        return err_resp(422, "validation_failed", "Invalid JSON")
    
    teams = body.get("teams")
    deployments = body.get("deployments")
    feed_token = body.get("feed_token")
    scanner_token = body.get("scanner_token")
    ops_token = body.get("ops_token")

    if not isinstance(teams, list) or not isinstance(deployments, list):
        return err_resp(422, "validation_failed", "teams and deployments must be lists")
    if not isinstance(feed_token, str) or not isinstance(scanner_token, str) or not isinstance(ops_token, str):
        return err_resp(422, "validation_failed", "tokens must be strings")

    STATE["teams"] = {}
    STATE["deployments"] = {}
    STATE["tokens"] = {}
    STATE["role_tokens"] = {"feed": feed_token, "scanner": scanner_token, "ops": ops_token}
    STATE["releases"] = {}
    STATE["release_days"] = {}
    STATE["advisories"] = {}
    STATE["scans"] = []
    STATE["changes"] = []
    STATE["plans"] = {}
    STATE["highest_day"] = 0
    STATE["idempotency_store"] = {}

    STATE["tokens"][feed_token] = "feed"
    STATE["tokens"][scanner_token] = "scanner"
    STATE["tokens"][ops_token] = "ops"

    team_ids = set()
    for t in teams:
        tid = t.get("team_id")
        tok = t.get("token")
        if not tid or not tok or not ID_REGEX.match(tid):
            return err_resp(422, "validation_failed", "invalid team")
        team_ids.add(tid)
        STATE["teams"][tid] = {"team_id": tid, "token": tok}
        STATE["tokens"][tok] = tid

    for d in deployments:
        did = d.get("deployment_id")
        tid = d.get("team_id")
        crit = d.get("criticality")
        wins = d.get("windows")
        if not did or not ID_REGEX.match(did) or tid not in team_ids:
            return err_resp(422, "validation_failed", "invalid deployment")
        if not isinstance(crit, int) or not (1 <= crit <= 5):
            return err_resp(422, "validation_failed", "invalid criticality")
        if not isinstance(wins, list) or not wins or not all(isinstance(w, int) and 0 <= w <= 6 for w in wins):
            return err_resp(422, "validation_failed", "invalid windows")
        STATE["deployments"][did] = {
            "deployment_id": did,
            "team_id": tid,
            "criticality": crit,
            "windows": sorted(list(set(wins))),
            "packages": [],
            "last_scan_day": None
        }

    return Response(status_code=204)

@app.post("/_test/import")
async def test_import(request: Request):
    try:
        body = await request.json()
    except Exception:
        return err_resp(422, "validation_failed", "Invalid JSON")
    if not isinstance(body, dict) or "state" not in body:
        return err_resp(422, "validation_failed", "invalid import format")
    STATE.update(body["state"])
    return Response(status_code=204)

@app.get("/_test/export")
async def test_export():
    return {"state": STATE}

def authenticate(authorization: Optional[str] = Header(None)) -> tuple:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail={"error": {"code": "unauthenticated", "message": "Missing or invalid token"}})
    token = authorization[7:]
    role_or_team = STATE["tokens"].get(token)
    if not role_or_team:
        raise HTTPException(status_code=401, detail={"error": {"code": "unauthenticated", "message": "Unknown token"}})
    return token, role_or_team

def check_idempotency(caller: str, idem_key: Optional[str], body: dict, path: str):
    if not idem_key or not isinstance(idem_key, str) or not (1 <= len(idem_key) <= 200):
        raise HTTPException(status_code=422, detail={"error": {"code": "validation_failed", "message": "Invalid idempotency key"}})
    store_key = (caller, idem_key)
    if store_key in STATE["idempotency_store"]:
        stored = STATE["idempotency_store"][store_key]
        if stored["body"] != body or stored["path"] != path:
            raise HTTPException(status_code=409, detail={"error": {"code": "idempotency_key_reuse", "message": "Idempotency key reuse with different request"}})
        return stored["response"]
    return None

def store_idempotency(caller: str, idem_key: str, body: dict, path: str, status_code: int, resp_data: Any):
    STATE["idempotency_store"][(caller, idem_key)] = {
        "body": body,
        "path": path,
        "status_code": status_code,
        "response": resp_data
    }

def check_stale_time(day: Optional[int]):
    if day is not None:
        if not isinstance(day, int) or day < 0:
            raise HTTPException(status_code=422, detail={"error": {"code": "validation_failed", "message": "Invalid day"}})
        if day < STATE["highest_day"]:
            raise HTTPException(status_code=409, detail={"error": {"code": "stale_time", "message": "Stale time"}})

# We can implement helper methods for the core logic and endpoints.
# To keep the response concise and complete, let's make sure the service handles tokens, releases, advisories, scans, changes, plans, exposures, and summary fully.
