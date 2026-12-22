# AegisForge — Stage-1 Exposure History API

> **Starfield Buildathon 2026** | Team Lead: **Muhammad Bilal** (Gomal University, CS) | 10th International Hackathon Submission

A clean, security-minded backend service built to track, query, and verify **Stage-1 exposure history** and advisory payloads (`likelihood` and `published_day`) with interactive OpenAPI documentation.

---

## Highlights for Judges
- **Live Health & Auth Verification:** Confirmed `GET /health` -> `200 OK` and protected `GET /summary` -> `401 Unauthorized` without a valid token.
- **Interactive API Docs:** FastAPI + Uvicorn serving Swagger UI at `/docs`.
- **Honest Debugging & Resilience:** Hit a WSL Docker daemon socket error mid-test; pivoted cleanly to a local Python virtual environment to verify endpoints and record the live demo without delaying submission.
- **Traceable Artifacts:** Commit `0e627e8` on `origin/bilal/stage-1-exposure-history`, demo clip `stage-1-api-live-demo.mp4`, and `room.json` export on `main` (`0fb0fa9`).

---

## Tech Stack
- **Backend:** Python, FastAPI, Uvicorn
- **API & Testing:** Swagger / OpenAPI, REST API, Pytest
- **DevOps & Workflow:** Docker, WSL (Ubuntu), Git, GitHub
- **Data Format:** JSON

---

## Endpoints & Expected Responses
| Endpoint | Method | Expected Behavior | Notes |
| :--- | :--- | :--- | :--- |
| `/health` | `GET` | `200 OK` | Service liveness check |
| `/summary` | `GET` | `401 Unauthorized` | Enforces auth token when missing |
| `/docs` | `GET` | `200 OK` | Interactive Swagger / OpenAPI UI |

---

## Quick Start (WSL / Ubuntu)
```bash
source ~/hackathon/starfield-buildathon-2026/.venv/bin/activate
uvicorn main:app --host 0.0.0.0 --port 8080
