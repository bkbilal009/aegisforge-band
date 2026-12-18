# AegisForge BAND: Evaluation & Counterfactual QA runbook (Maximus)

Human-written QA tooling, used to evaluate the factory. It is not agent output and not
part of any stage. Agents must never read or copy anything from `qa/`, and nothing here may
end up in `stage-N/`: the starting-policy code in `exposure_bench.py` is only a measuring stick.
Its only output that goes into the submission is `usage.json`.

## Files

| File | What it does |
|---|---|
| `env.sh` | Shared paths: WORKSPACE, KIT, RESULT, TOY_RESULT, CHECKS, PY. Override any of them per run |
| `setup.sh` | Creates the Python 3.12+ venv, installs the harness and Chromium, and checks that Docker works |
| `rehearse-toy.sh [label]` | Creates a fresh toy practice repo, e.g. `3seat` and `5seat` side by side |
| `check.sh <track> <stage\|all> [isolated\|host]` | Runs `harness run`, writes to the next free `--out` folder, and adds a row to `ledger.tsv` |
| `exposure_bench.py` | Uses `world_N.py` and `held.py` to measure the starting-policy baseline, score a service, and run counterfactual twins |
| `preflight.sh <repo url>` | Runs the pre-submission checks on a fresh clone: nested `.git`, `harness check`, isolated `--all` |
| `usage.sh [exclude ids...]` | Runs `harness usage` and writes `usage.json`. Use it after the final run only |
| `results/` | Baseline losses of the sample quarters |

## 1. Rehearsals on the toy track (unscored): 3 seats vs 5 seats

1. `./rehearse-toy.sh 3seat` (already created) and `./rehearse-toy.sh 5seat`. Run each one in its
   own fresh Band room with the matching mandates from @benji.
2. After each stage lands: `TOY_RESULT=.../toy-result-3seat ./check.sh toy N host`. Use
   `isolated` for the last check of each stage.
3. Fill in one scorecard row per rehearsal and pick the setup with better evidence. Don't pick on gut feel:

| Setup | Stages claimed | Wall-clock min (first to last seat message) | Tokens/spend | Rejections that changed the work | Reviewer ran checks (not implementer)? | Revision posted in room? | Human interventions |
|---|---|---|---|---|---|---|---|
| 3-seat | | | | | | | |
| 5-seat | | | | | | | |

4. Also run `harness check <toy repo> --track toy` after downloading that room's `room.json`.
   This rehearses gates 1 and 2.

## 2. Exposure rehearsals (practice runs, not the judged run)

For each stage folder the band produces:

1. Run `./check.sh exposure N host` while iterating, then `./check.sh exposure N isolated`. Isolated
   is how judges grade: no network, 2 vCPU, 3 GiB. You want `claimed stage: N`. Stages 1 and 3
   also print an intended `fail` line for the next stage's suite.
2. Start the folder's container by following its `RUN.md`, publish it on 8080, then run:

       python exposure_bench.py score --stage N --url http://127.0.0.1:8080 --seeds 1-3 \
           --out results/sN-<rev>.json

   Each quarter shows the service's loss, the starting policy's loss and the quarter score
   (0 = starting policy, 100 = no loss), exactly as `held.quarter_score` computes them. A `BROKE`
   line means the quarter scores 0 because of a rule break, a late answer (over 1 s) or a
   misreported record. Fixing these is worth more than any planner tuning. For stages 3 and 4,
   seeds cycle through every profile, because judges draw held quarters from several.
3. Remember that the shipped tests are only 3–9% of each suite. A green run is not proof that a
   stage is done. Check the counterfactuals below.

## 3. Counterfactual verification

The factory's method is to predict, before reading code, what must change and what must stay
the same when one fact shifts, then replay both cases on the exact commit. On the service side:

    python exposure_bench.py counterfactual --stage N --url http://127.0.0.1:8080 --seed 7 \
        --shift slots:20:0          # or exploit:<advisory_id>:<day>

It plays the quarter, replays it identically, and plays the twin with one fact shifted, then
reports:

- **MUST STAY THE SAME**: replay plans are identical (a deterministic service), and every plan
  before the shift day is identical. A service can't react to a fact it hasn't been told.
  Either check failing is a defect: exit code 1, and the defect goes back to the builder.
- **MAY CHANGE**: the first day whose plan changed, plus the starting policy's loss on both
  twins for reference.

For every counterfactual a seat predicts in the room, record whether the replay confirmed
it (commit SHA, command, verdict). That evidence goes into FACTORY.md's "how the factory
catches bad work" section, which @benji owns.

## 4. Final judged run (silent observation)

Once the final dispatch goes out, do not steer, hint, approve or rerun anything, and do not
touch `stage-N/`. Only record evidence. After the coordinator's final report:

1. `./check.sh exposure all isolated`, for the record only.
2. `./usage.sh <session ids to exclude>`. Exclude any session that touched the workspace
   but wasn't a seat. That includes the Claude Code session that built this tooling
   (`bd5f6217-cfb0-46ba-8bcd-9b408ca79165`), because it worked in `~/Desktop/hackathon`. Read the
   session list the command prints before committing `usage.json`.
3. After push: `./preflight.sh https://github.com/bkbilal009/aegisforge-band.git`. Then
   check by hand: open `room.json` and confirm the reciprocal `@handle` exchange between two
   seats, and confirm no history was rewritten.

## The starting-policy baseline

The policy follows "A starting policy" in each spec (§14 of stage 1, plus stage 2's slot and
yank rules, stage 3's rule-3 walks and fewest-upgrade sets, and stage 4's acceptances). It is
built on the simulator's own predicates. Each stage's World enforces plan rules 3 and 4, so a
policy that broke either rule would raise `WorldError`. It never did on any sample quarter.
Against itself it scores exactly 0.0, and twins replay deterministically and causally.
Losses on sample quarters are in `results/`.

## Blockers on this Mac (as of 2026-12-19)

- **Docker is not installed**, so `harness run` can't build anything here (the first ledger row
  shows that failure). Install Docker Desktop, start it, then run `./setup.sh` again.
- **Band Desktop is not installed.** The rehearsals need Band seats.
