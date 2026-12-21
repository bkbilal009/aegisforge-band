import re
from typing import Any, Dict, List, Optional, Tuple
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

app = FastAPI()

STATE: Dict[str, Any] = {
    "teams": {},
    "deployments": {},
    "tokens": {},
    "role_tokens": {"feed": None, "scanner": None, "ops": None},
    "releases": {},
    "release_days": {},
    "advisories": {},
    "scans": [],
    "changes": [],
    "plans": {},
    "highest_day": 0,
    "idempotency_store": {},
}

VERSION_REGEX = re.compile(r"^(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})$")


def err_resp(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": {"code": code, "message": message}})


def compare_versions(v1: str, v2: str) -> int:
    p1 = list(map(int, v1.split(".")))
    p2 = list(map(int, v2.split(".")))
    return -1 if p1 < p2 else (1 if p1 > p2 else 0)


def version_in_range(v: str, rng: dict) -> bool:
    intro = rng.get("introduced")
    fixed = rng.get("fixed")
    if intro is not None and compare_versions(v, intro) < 0:
        return False
    if fixed is not None and compare_versions(v, fixed) >= 0:
        return False
    return True


def version_in_advisory_ranges(v: str, ranges: list) -> bool:
    return any(version_in_range(v, r) for r in ranges)


def get_fix_by(opened_day: int, severity: int) -> int:
    if severity >= 90:
        return opened_day + 7
    if severity >= 70:
        return opened_day + 30
    if severity >= 40:
        return opened_day + 90
    return opened_day + 180


def authenticate(authorization: Optional[str]) -> Tuple[str, str]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail={"error": {"code": "unauthenticated", "message": "Missing token"}})
    token = authorization[7:]
    role_or_team = STATE["tokens"].get(token)
    if not role_or_team:
        raise HTTPException(status_code=401, detail={"error": {"code": "unauthenticated", "message": "Unknown token"}})
    return token, role_or_team


def require_role(role_or_team: str, allowed: set):
    if role_or_team not in allowed:
        raise HTTPException(status_code=403, detail={"error": {"code": "forbidden", "message": "Forbidden"}})


def check_stale_time(day: Optional[int]):
    if day is not None:
        if not isinstance(day, int) or isinstance(day, bool) or day < 0:
            raise HTTPException(status_code=422, detail={"error": {"code": "validation_failed", "message": "Invalid day"}})
        if day < STATE["highest_day"]:
            raise HTTPException(status_code=409, detail={"error": {"code": "stale_time", "message": "Stale time"}})
        STATE["highest_day"] = day


def get_idempotency(caller: str, idem_key: Optional[str], body: dict, path: str):
    if not idem_key:
        return None
    store_key = (caller, idem_key)
    if store_key in STATE["idempotency_store"]:
        stored = STATE["idempotency_store"][store_key]
        if stored["body"] != body or stored["path"] != path:
            raise HTTPException(status_code=409, detail={"error": {"code": "idempotency_key_reuse", "message": "Key reuse"}})
        return stored["status_code"], stored["response"]
    return None


def save_idempotency(caller: str, idem_key: Optional[str], body: dict, path: str, status_code: int, payload: Any):
    if idem_key:
        STATE["idempotency_store"][(caller, idem_key)] = {
            "body": body,
            "path": path,
            "status_code": status_code,
            "response": payload,
        }


def compute_exposures() -> List[Dict[str, Any]]:
    exposures = []
    current_day = STATE["highest_day"]
    for did, dep in STATE["deployments"].items():
        pkgs = dep.get("packages") or []
        if isinstance(pkgs, dict):
            pkg_items = list(pkgs.items())
        else:
            pkg_items = [(p["package"], p["version"]) for p in pkgs]

        for pkg, ver in pkg_items:
            if not VERSION_REGEX.match(str(ver)):
                continue
            for adv_id, adv in STATE["advisories"].items():
                if adv.get("package") != pkg:
                    continue
                if version_in_advisory_ranges(ver, adv.get("ranges", [])):
                    opened_day = adv.get("day", current_day)
                    sev = int(adv.get("severity", 50))
                    exploited = bool(adv.get("exploited", False))
                    fix_by = get_fix_by(opened_day, sev)
                    overdue = current_day > fix_by
                    mult = 10 if exploited else 1
                    exposures.append({
                        "id": f"{did}:{pkg}:{adv_id}",
                        "deployment_id": did,
                        "team_id": dep["team_id"],
                        "package": pkg,
                        "version": ver,
                        "advisory_id": adv_id,
                        "severity": sev,
                        "exploited": exploited,
                        "overdue": overdue,
                        "criticality": dep["criticality"],
                        "opened_day": opened_day,
                        "fix_by": fix_by,
                        "risk": dep["criticality"] * sev * mult,
                    })
    exposures.sort(key=lambda e: (e["deployment_id"], e["advisory_id"], e["package"]))
    return exposures


@app.get("/health")
def health():
    return Response(status_code=200)


@app.post("/_test/reset")
async def test_reset(request: Request):
    body = await request.json()
    teams = body.get("teams") or []
    deployments = body.get("deployments") or []
    feed_token = body.get("feed_token", "")
    scanner_token = body.get("scanner_token", "")
    ops_token = body.get("ops_token", "")

    STATE["teams"] = {}
    STATE["deployments"] = {}
    STATE["tokens"] = {
        feed_token: "feed",
        scanner_token: "scanner",
        ops_token: "ops",
    }
    STATE["role_tokens"] = {"feed": feed_token, "scanner": scanner_token, "ops": ops_token}
    STATE["releases"] = {}
    STATE["release_days"] = {}
    STATE["advisories"] = {}
    STATE["scans"] = []
    STATE["changes"] = []
    STATE["plans"] = {}
    STATE["highest_day"] = 0
    STATE["idempotency_store"] = {}

    for t in teams:
        tid = t["team_id"]
        STATE["teams"][tid] = {"team_id": tid, "token": t["token"]}
        STATE["tokens"][t["token"]] = tid

    for d in deployments:
        did = d["deployment_id"]
        STATE["deployments"][did] = {
            "deployment_id": did,
            "team_id": d["team_id"],
            "criticality": d["criticality"],
            "windows": sorted(list(set(d.get("windows") or []))),
            "packages": {},
            "last_scan_day": None,
        }
    return Response(status_code=204)


@app.post("/_test/import")
async def test_import(request: Request):
    body = await request.json()
    if not isinstance(body, dict) or "state" not in body:
        return err_resp(422, "validation_failed", "invalid import format")
    STATE.clear()
    STATE.update(body["state"])
    return Response(status_code=204)


@app.get("/_test/export")
async def test_export():
    return {"state": STATE}


@app.post("/releases", status_code=201)
async def create_release(
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"feed"})
    body = await request.json()
    cached = get_idempotency(token, idempotency_key, body, "/releases")
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    check_stale_time(body.get("day"))
    pkg = body["package"]
    ver = body["version"]
    day = body.get("day", STATE["highest_day"])
    STATE["releases"].setdefault(pkg, set())
    if isinstance(STATE["releases"][pkg], list):
        STATE["releases"][pkg] = set(STATE["releases"][pkg])
    STATE["releases"][pkg].add(ver)
    STATE["release_days"][f"{pkg}:{ver}"] = day
    payload = {"release": {"package": pkg, "version": ver, "day": day}}
    save_idempotency(token, idempotency_key, body, "/releases", 201, payload)
    return JSONResponse(status_code=201, content=payload)


@app.post("/advisories", status_code=201)
async def create_advisory(
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"feed"})
    body = await request.json()
    cached = get_idempotency(token, idempotency_key, body, "/advisories")
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    check_stale_time(body.get("day"))
    adv_id = body["advisory_id"] if "advisory_id" in body else body["id"]
    adv_day = body.get("day", STATE["highest_day"])
    adv = {
        "id": adv_id,
        "advisory_id": adv_id,
        "package": body["package"],
        "ranges": body.get("ranges", []),
        "severity": int(body.get("severity", 50)),
        "likelihood": int(body.get("likelihood", 100)),
        "day": adv_day,
        "published_day": adv_day,
        "exploited": bool(body.get("exploited", False)),
        "exploited_day": None,
    }
    STATE["advisories"][adv_id] = adv
    payload = {"advisory": adv}
    save_idempotency(token, idempotency_key, body, "/advisories", 201, payload)
    return JSONResponse(status_code=201, content=payload)


@app.post("/advisories/{advisory_id}/exploited")
async def mark_exploited(
    advisory_id: str,
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"feed"})
    body = await request.json()
    path = f"/advisories/{advisory_id}/exploited"
    cached = get_idempotency(token, idempotency_key, body, path)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    adv = STATE["advisories"].get(advisory_id)
    if not adv:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "Advisory not found"}})
    day = body.get("day", STATE["highest_day"])
    check_stale_time(day)
    adv["exploited"] = True
    adv["exploited_day"] = day
    payload = {"advisory": adv}
    save_idempotency(token, idempotency_key, body, path, 200, payload)
    return payload


@app.get("/advisories/{advisory_id}")
def get_advisory(advisory_id: str, authorization: Optional[str] = Header(None)):
    _, role = authenticate(authorization)
    require_role(role, {"feed", "ops", "scanner"})
    adv = STATE["advisories"].get(advisory_id)
    if not adv:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "Advisory not found"}})
    return {"advisory": adv}


@app.post("/deployments/{deployment_id}/scans", status_code=200)
async def create_scan(
    deployment_id: str,
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"scanner"})
    dep = STATE["deployments"].get(deployment_id)
    if not dep:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "Deployment not found"}})

    body = await request.json()
    path = f"/deployments/{deployment_id}/scans"
    cached = get_idempotency(token, idempotency_key, body, path)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    day = body.get("day", STATE["highest_day"])
    check_stale_time(day)

    pkgs = body.get("packages") or {}
    if isinstance(pkgs, list):
        dep["packages"] = {p["package"]: p["version"] for p in pkgs}
    else:
        dep["packages"] = dict(pkgs)
    dep["last_scan_day"] = day
    STATE["scans"].append({"deployment_id": deployment_id, "day": day, "packages": dict(dep["packages"])})

    payload = {"scan": {"deployment_id": deployment_id, "day": day, "packages": dep["packages"]}}
    save_idempotency(token, idempotency_key, body, path, 200, payload)
    return JSONResponse(status_code=200, content=payload)


@app.get("/deployments/{deployment_id}")
def get_deployment(deployment_id: str, authorization: Optional[str] = Header(None)):
    _, role = authenticate(authorization)
    dep = STATE["deployments"].get(deployment_id)
    if not dep:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "Deployment not found"}})
    if role not in {"ops", "scanner", "feed"} and dep["team_id"] != role:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "Deployment not found"}})
    pkgs = dep.get("packages") or {}
    if isinstance(pkgs, dict):
        pkg_list = [{"package": k, "version": v} for k, v in sorted(pkgs.items())]
    else:
        pkg_list = list(pkgs)
    out = {**dep, "packages": pkg_list}
    return {"deployment": out}


@app.post("/deployments/{deployment_id}/changes")
async def change_deployment(
    deployment_id: str,
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"ops"})
    dep = STATE["deployments"].get(deployment_id)
    if not dep:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "Deployment not found"}})

    body = await request.json()
    path = f"/deployments/{deployment_id}/changes"
    cached = get_idempotency(token, idempotency_key, body, path)
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    day = body.get("day", STATE["highest_day"])
    check_stale_time(day)

    if "criticality" in body:
        dep["criticality"] = int(body["criticality"])
    if "windows" in body:
        dep["windows"] = sorted(list(set(body["windows"])))
    STATE["changes"].append({"deployment_id": deployment_id, "day": day, "changes": body})

    payload = {"deployment": dep}
    save_idempotency(token, idempotency_key, body, path, 200, payload)
    return payload


@app.post("/tokens")
async def rotate_token(
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"ops"})
    body = await request.json()
    cached = get_idempotency(token, idempotency_key, body, "/tokens")
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    check_stale_time(body.get("day"))
    target_role = body["role"]
    new_token = body["token"]

    old_tokens = [t for t, r in STATE["tokens"].items() if r == target_role]
    for t in old_tokens:
        del STATE["tokens"][t]
    STATE["tokens"][new_token] = target_role
    STATE["role_tokens"][target_role] = new_token

    payload = {"role": target_role, "token": new_token}
    save_idempotency(token, idempotency_key, body, "/tokens", 200, payload)
    return payload


@app.post("/plans", status_code=201)
async def create_plan(
    request: Request,
    authorization: Optional[str] = Header(None),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    token, role = authenticate(authorization)
    require_role(role, {"ops"})
    body = await request.json()
    cached = get_idempotency(token, idempotency_key, body, "/plans")
    if cached:
        return JSONResponse(status_code=cached[0], content=cached[1])

    day = body.get("day", STATE["highest_day"])
    slots = int(body.get("slots", 0))
    check_stale_time(day)

    exposures = [
        e for e in compute_exposures()
        if (day % 7) in (STATE["deployments"].get(e["deployment_id"], {}).get("windows") or [])
    ]
    upgrades = []
    for exp in exposures[:slots]:
        pkg = exp["package"]
        adv = STATE["advisories"][exp["advisory_id"]]
        fixed_ver = None
        for rng in adv.get("ranges", []):
            if rng.get("fixed"):
                fixed_ver = rng["fixed"]
                break
        upgrades.append({
            "deployment_id": exp["deployment_id"],
            "package": pkg,
            "version": fixed_ver,
        })

    plan = {"day": day, "slots": slots, "upgrades": upgrades}
    STATE["plans"][day] = plan
    payload = {"plan": plan}
    save_idempotency(token, idempotency_key, body, "/plans", 201, payload)
    return JSONResponse(status_code=201, content=payload)


@app.get("/exposures")
def list_exposures(
    authorization: Optional[str] = Header(None),
    limit: int = 500,
    offset: int = 0,
):
    _, role = authenticate(authorization)
    exposures = compute_exposures()
    if role not in {"ops", "scanner", "feed"}:
        exposures = [e for e in exposures if e["team_id"] == role]
    page = exposures[offset : offset + limit]
    return {"exposures": page, "has_more": offset + limit < len(exposures)}


@app.get("/summary")
def get_summary(authorization: Optional[str] = Header(None)):
    _, role = authenticate(authorization)
    require_role(role, {"ops", "feed", "scanner"})
    exposures = compute_exposures()
    total_risk = sum(e["risk"] for e in exposures)
    exploited_open = sum(1 for e in exposures if e["exploited"])
    overdue_count = sum(1 for e in exposures if e["overdue"])
    return {
        "day": STATE["highest_day"],
        "open_exposures": len(exposures),
        "overdue": overdue_count,
        "exploited_open": exploited_open,
        "risk": total_risk,
        "deployments": len(STATE["deployments"]),
        "advisories": len(STATE["advisories"]),
    }
