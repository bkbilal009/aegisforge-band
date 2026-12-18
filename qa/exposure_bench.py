#!/usr/bin/env python3
"""Exposure benchmark for the QA seat-free side of the factory (human evaluation only).

Plays sample quarters from the kit's own simulators (`world_N.py`) and turns losses into
scores with the kit's `held.quarter_score`, the way the judges do. Three commands:

  baseline        the starting policy's loss on each quarter, played in-process: no service,
                  no Docker. This is the `start_loss` a score is measured from.
  score           play the same quarters against a running service, audit it, and score it
                  against the in-process starting policy.
  counterfactual  play a quarter and a twin with one fact shifted against a running service,
                  and check what must stay the same (every plan before the shift, and every
                  plan of an identical replay) and what changed after it.

The starting policy here is implemented from the specs' "A starting policy" sections on top of
the simulator's own rule predicates (windows, freezes, yanks, slot cost, requirements,
acceptances), so it never has a rule of its own to get wrong. It is a measuring stick only:
it is NOT shown to the seats and must never be copied into a stage folder.

Usage (from anywhere; --kit points at the kickoff checkout):

  python qa/exposure_bench.py baseline --stage 1 --seeds 1-3
  python qa/exposure_bench.py score --stage 2 --url http://127.0.0.1:8080 --seeds 1-3 \
      --out qa/results/s2-score.json
  python qa/exposure_bench.py counterfactual --stage 1 --url http://127.0.0.1:8080 \
      --seed 7 --shift slots:20:0
"""
from __future__ import annotations

import argparse
import functools
import importlib
import json
import os
import pathlib
import statistics
import sys
import time

def _default_kit() -> pathlib.Path:
    """$STARFIELD_KIT, else a `starfield-buildathon-2026` beside this folder or its parent, or
    under ~/Desktop/hackathon."""
    if os.environ.get("STARFIELD_KIT"):
        return pathlib.Path(os.environ["STARFIELD_KIT"])
    here = pathlib.Path(__file__).resolve().parent
    for base in (here.parent, here.parent.parent, pathlib.Path.home() / "Desktop" / "hackathon"):
        if (base / "starfield-buildathon-2026").is_dir():
            return base / "starfield-buildathon-2026"
    return here.parent / "starfield-buildathon-2026"


DEFAULT_KIT = _default_kit()
CREATED = {"/releases", "/advisories", "/freezes", "/acceptances"}   # answered 201, not 200


# --- loading the kit --------------------------------------------------------------------

def kit_modules(kit: pathlib.Path, stage: int):
    """The kit's simulator for `stage` and its `held` scoring module."""
    tests = kit / "challenges" / "exposure" / "test"
    if not (tests / f"world_{stage}.py").is_file():
        sys.exit(f"no world_{stage}.py under {tests}: pass --kit <kickoff checkout>")
    if str(tests) not in sys.path:
        sys.path.insert(0, str(tests))
    return importlib.import_module(f"world_{stage}"), importlib.import_module("held")


def make_quarter(sim, stage: int, seed: int, profile: str | None, days: int | None) -> dict:
    """A sample quarter of `stage`; stage 3 and 4 take a profile."""
    kwargs = {"days": days} if days else {}
    if stage >= 3:
        kwargs["profile"] = profile or "standard"
    return sim.make_quarter(seed, **kwargs)


def quarters(sim, stage: int, seeds: list[int], profile: str | None):
    """(seed, profile) pairs: with no profile given, stage 3+ cycles through every profile,
    since held quarters are drawn from several."""
    if stage < 3:
        return [(s, None) for s in seeds]
    profiles = [profile] if profile else list(sim.PROFILES)
    return [(s, profiles[i % len(profiles)]) for i, s in enumerate(seeds)]


# --- the starting policy, on the simulator's own predicates ------------------------------

def oldest_first(world, key: str, versions: list[str]) -> list[str]:
    def cmp(a, b):
        return -1 if world.older(key, a, b) else 1 if world.older(key, b, a) else 0
    return sorted(set(versions), key=functools.cmp_to_key(cmp))


def ranked(world) -> list[tuple]:
    """The starting policy's list: open exposures, owed today, on a deployment in its windows,
    that some released newer version would close; by weight today, highest first, then
    deployment, then advisory. Rows are (deployment, advisory, package key, closers)."""
    rows = []
    for row in world.shown():
        deployment_id, advisory_id = row["deployment_id"], row["advisory_id"]
        if not world.windowed(deployment_id) or not world.owed(deployment_id, advisory_id):
            continue
        key = world.key_of(row)
        running = (world.reported[deployment_id] or {}).get(key)
        if running is None:
            continue
        closers = world.closers(advisory_id, {"package": key, "version": running})
        if not closers:
            continue
        weight = world.risk(world.day, [(deployment_id, advisory_id, row["fix_by"])],
                            flags={advisory_id: row["exploited"]})
        rows.append((-weight, deployment_id, advisory_id, key,
                     oldest_first(world, key, closers)))
    rows.sort(key=lambda r: r[:3])
    return [r[1:] for r in rows]


class Costing:
    """`world.cost(upgrades + extra)` for a fixed plan `upgrades`, without recounting the plan
    each time: an extra upgrade that the simulator's own cost puts in a slot an upgrade of the
    plan already takes costs nothing more."""

    def __init__(self, world, upgrades: list):
        self.world, self.base = world, world.cost(upgrades)
        self.by_package: dict = {}
        for u in upgrades:
            if u.get("ecosystem", "plain") != "plain":
                self.by_package.setdefault((u["ecosystem"], u["package"]), []).append(u)

    def __call__(self, extra: list) -> int:
        kept = [e for e in extra if not any(
            self.world.cost([u, e]) == 1
            for u in self.by_package.get((e.get("ecosystem", "plain"), e["package"]), ()))]
        return self.base + self.world.cost(kept)


def fewest_set(world, holds, upgrades: list, slots: int, done: set, deployment_id: str,
               targets: list, key: str) -> list | None:
    """Stage 3's set step: the fewest upgrades of one deployment that rule 3 lets join the
    plan together and that move `key` to one of `targets`. The simulator's own rule-4 search
    (`World.closing`) bounded by size, deepening one upgrade at a time."""
    running = world.reported[deployment_id] or {}
    cost = Costing(world, upgrades)

    def newer(package: str) -> list:
        return oldest_first(world, package, [
            v for v in world.targets(package) if (deployment_id, package) not in done
            and package in running and world.older(package, running[package], v)])

    for limit in range(1, len(running) + 1):
        seen: set = set()

        def search(chosen: dict, limit=limit, seen=seen) -> list | None:
            state = frozenset(chosen.items())
            if state in seen:
                return None
            seen.add(state)
            extra = [{"deployment_id": deployment_id, **world.named(k), "version": v}
                     for k, v in chosen.items()]
            if cost(extra) > slots:
                return None
            problem = world.broken(deployment_id, upgrades + extra)
            if problem is None:
                return extra
            if len(chosen) >= limit:
                return None
            holder, _, dep, wanted, _ = problem
            options = [(dep, v) for v in newer(dep) if dep not in chosen
                       and holds(dep.split("/")[0], v, wanted)]
            options += [(holder, v) for v in newer(holder) if holder not in chosen]
            for package, v in options:
                found = search({**chosen, package: v})
                if found:
                    return found
            return None

        for v in targets:
            found = search({key: v})
            if found:
                return found
    return None


def starting_plan(world, slots: int, holds=None) -> list[dict]:
    """The plan the spec's starting policy makes for the world's current day."""
    stage, upgrades, done = world.stage, [], set()
    listed = ranked(world)

    costing: list = [0, Costing(world, upgrades)]     # [plan size it was built for, cost]

    def allowed(extra: list) -> bool:
        if costing[0] != len(upgrades):
            costing[:] = [len(upgrades), Costing(world, upgrades)]
        return costing[1](extra) <= slots and \
            (stage < 3 or world.conflict(upgrades + extra) is None)

    def walk() -> bool:
        added = False
        for deployment_id, _, key, closers in listed:
            if (deployment_id, key) in done:
                continue
            for v in closers:
                upgrade = {"deployment_id": deployment_id, **world.named(key), "version": v}
                if allowed([upgrade]):
                    upgrades.append(upgrade)
                    done.add((deployment_id, key))
                    added = True
                    break
            if stage == 1 and len(upgrades) >= slots:
                break
        return added

    if stage < 3:
        walk()
        return upgrades
    while True:
        if walk():
            continue
        for deployment_id, _, key, closers in listed:
            if (deployment_id, key) in done:
                continue
            found = fewest_set(world, holds, upgrades, slots, done, deployment_id, closers, key)
            if found:
                upgrades += found
                done.update((deployment_id, world.key_of(u)) for u in found)
                break
        else:
            return upgrades


class StartingPolicy:
    """An in-process stand-in for a service: acknowledges what it is told and answers each
    plan with the starting policy, worked out from what the world has told it."""

    def __init__(self, holds=None):
        self.world, self.holds, self.calls, self.slowest = None, holds, 0, 0.0

    def reset(self, body: dict) -> None:  # pylint: disable=unused-argument
        """Nothing to clear."""

    def post(self, path: str, token: str, body: dict, key: str):  # pylint: disable=unused-argument
        self.calls += 1
        if path == "/plans":
            return 201, {"plan": {"day": body["day"], "slots": body["slots"],
                                  "upgrades": starting_plan(self.world, body["slots"],
                                                            self.holds)}}
        return (201 if path in CREATED else 200), {}

    def close(self) -> None:
        """Nothing to close."""


def baseline_loss(sim, quarter: dict, stage: int) -> int:
    """The starting policy's loss on `quarter`. The simulator still enforces every rule of
    the plan (rules 3 and 4), so a WorldError here is a bug in this policy, not a service's."""

    class Played(sim.World):  # pylint: disable=too-few-public-methods
        def compare(self) -> None:
            """Nothing to compare: the stand-in shows exactly what it was told."""

    holds = importlib.import_module("world_3").holds if stage >= 3 else None
    service = StartingPolicy(holds)
    world = Played(quarter, service, stage)
    service.world = world
    return world.play().loss


# --- a real service ---------------------------------------------------------------------

class Recording:
    """Wraps the kit's Http and keeps every plan the service answered, by day."""

    def __init__(self, inner):
        self.inner, self.plans = inner, {}

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def post(self, path, token, body, key):
        status, answer = self.inner.post(path, token, body, key)
        if path == "/plans" and isinstance(answer, dict) and isinstance(answer.get("plan"), dict):
            self.plans[body["day"]] = sorted(
                json.dumps(u, sort_keys=True) for u in answer["plan"].get("upgrades") or [])
        return status, answer


def play_service(sim, quarter: dict, url: str, stage: int) -> dict:
    """Play `quarter` against the service at `url` and audit it, as held.py does."""
    service = Recording(sim.Http(url))
    entry: dict = {}
    started = time.monotonic()
    try:
        world = sim.World(quarter, service, stage)
        world.play()
        sim.audit(world)
        entry["loss"] = world.result.loss
    except Exception as error:  # pylint: disable=broad-exception-caught
        entry.update(loss=None, broke=f"{type(error).__name__}: {error}"[:400])
    entry.update(calls=service.inner.calls, slowest_seconds=round(service.inner.slowest, 3),
                 seconds=round(time.monotonic() - started, 1), plans=service.plans)
    service.inner.close()
    return entry


# --- commands -----------------------------------------------------------------------------

def seeds_of(text: str) -> list[int]:
    out = []
    for part in text.split(","):
        low, _, high = part.partition("-")
        out += list(range(int(low), int(high or low) + 1))
    return out


def cmd_baseline(args) -> dict:
    sim, _ = kit_modules(args.kit, args.stage)
    rows = []
    for seed, profile in quarters(sim, args.stage, seeds_of(args.seeds), args.profile):
        started = time.monotonic()
        quarter = make_quarter(sim, args.stage, seed, profile, args.days)
        loss = baseline_loss(sim, quarter, args.stage)
        rows.append({"seed": seed, "profile": profile, "start_loss": loss,
                     "seconds": round(time.monotonic() - started, 1)})
        print(f"stage {args.stage} seed {seed} {profile or '':<11} start_loss {loss:>12,}"
              f"  ({rows[-1]['seconds']} s)", flush=True)
    return {"command": "baseline", "stage": args.stage, "quarters": rows}


def cmd_score(args) -> dict:
    sim, held = kit_modules(args.kit, args.stage)
    rows = []
    for seed, profile in quarters(sim, args.stage, seeds_of(args.seeds), args.profile):
        quarter = make_quarter(sim, args.stage, seed, profile, args.days)
        start = baseline_loss(sim, quarter, args.stage)
        entry = play_service(sim, quarter, args.url, args.stage)
        entry.pop("plans")
        entry.update(seed=seed, profile=profile, start_loss=start,
                     score=0.0 if entry["loss"] is None else
                     held.quarter_score(entry["loss"], start))
        rows.append(entry)
        shown = "BROKE " + entry["broke"] if entry["loss"] is None else \
            f"loss {entry['loss']:>12,}  score {entry['score']:5.1f}"
        print(f"stage {args.stage} seed {seed} {profile or '':<11} start {start:>12,}  "
              f"{shown}  slowest {entry['slowest_seconds']} s", flush=True)
    mean = round(statistics.mean(r["score"] for r in rows), 1) if rows else 0.0
    print(f"stage {args.stage} sample exposure score (mean of {len(rows)}): {mean}")
    if any(r["slowest_seconds"] > 0.5 for r in rows):
        print("WARNING: a response took over 0.5 s; the limit is 1 s and isolated mode has 2 vCPU")
    return {"command": "score", "stage": args.stage, "url": args.url, "quarters": rows,
            "sample_exposure_score": mean}


def shift(quarter: dict, spec: str) -> int:
    """Apply one counterfactual fact to `quarter` in place; returns the day it takes effect.
    slots:DAY:N          that day's plan gets N slots instead
    exploit:ADVISORY:DAY the advisory's exploit flag arrives on DAY instead (or first)"""
    kind, *rest = spec.split(":")
    days = quarter["days"]
    if kind == "slots":
        day, slots = int(rest[0]), int(rest[1])
        days[day]["slots"] = slots
        return day
    if kind == "exploit":
        advisory_id, day = rest[0], int(rest[1])
        for events in days:
            events["exploited"] = [f for f in events["exploited"] if
                                   (f if isinstance(f, str) else f.get("advisory_id"))
                                   != advisory_id]
        published = next((d for d, e in enumerate(days)
                          for a in e["advisories"] if a["advisory_id"] == advisory_id), None)
        if published is None or day <= published:
            sys.exit(f"{advisory_id} is not published before day {day}")
        days[day]["exploited"].append(advisory_id)
        return day
    sys.exit(f"unknown shift {spec!r}: use slots:DAY:N or exploit:ADVISORY:DAY")


def cmd_counterfactual(args) -> dict:
    sim, _ = kit_modules(args.kit, args.stage)
    profile = args.profile if args.stage >= 3 else None
    original = make_quarter(sim, args.stage, args.seed, profile, args.days)
    twin = make_quarter(sim, args.stage, args.seed, profile, args.days)
    day = shift(twin, args.shift)
    first = play_service(sim, original, args.url, args.stage)
    again = play_service(sim, make_quarter(sim, args.stage, args.seed, profile, args.days),
                         args.url, args.stage)
    shifted = play_service(sim, twin, args.url, args.stage)
    base_first = baseline_loss(sim, make_quarter(sim, args.stage, args.seed, profile, args.days),
                               args.stage)
    base_twin = baseline_loss(sim, twin, args.stage)

    def differ(a: dict, b: dict) -> list[int]:
        return sorted(d for d in set(a) | set(b) if a.get(d) != b.get(d))

    replay = differ(first["plans"], again["plans"])
    moved = differ(first["plans"], shifted["plans"])
    early = [d for d in moved if d < day]
    verdict = {
        "deterministic": not replay,
        "causal": not early,
        "first_changed_day": moved[0] if moved else None,
        "reacted": bool(moved),
    }
    for name, entry in (("original", first), ("replay", again), ("shifted", shifted)):
        print(f"{name:<9} loss {entry['loss']}" + (f"  BROKE {entry['broke']}"
                                                   if entry.get("broke") else ""))
    print(f"starting policy: original {base_first:,}  shifted {base_twin:,}")
    print(f"shift {args.shift} takes effect on day {day}")
    print(f"MUST STAY THE SAME  replay plans identical: {verdict['deterministic']}"
          + ("" if not replay else f" (first differs on day {replay[0]})"))
    print(f"MUST STAY THE SAME  plans before day {day} identical: {verdict['causal']}"
          + ("" if not early else f" (day {early[0]} changed)"))
    print(f"MAY CHANGE          first changed plan: day {verdict['first_changed_day']}")
    for entry in (first, again, shifted):
        entry.pop("plans")
    return {"command": "counterfactual", "stage": args.stage, "seed": args.seed,
            "shift": args.shift, "shift_day": day, "verdict": verdict,
            "service": {"original": first, "replay": again, "shifted": shifted},
            "starting_policy": {"original": base_first, "shifted": base_twin}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kit", type=pathlib.Path, default=DEFAULT_KIT,
                        help="kickoff checkout (default: $STARFIELD_KIT or a sibling folder)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("baseline", "score", "counterfactual"):
        p = sub.add_parser(name)
        p.add_argument("--stage", type=int, required=True, choices=(1, 2, 3, 4))
        p.add_argument("--profile", help="stage 3+ quarter profile (default: cycle all)")
        p.add_argument("--days", type=int, help="shorter quarters for a quick run")
        p.add_argument("--out", type=pathlib.Path, help="also write the result as JSON")
        if name == "counterfactual":
            p.add_argument("--seed", type=int, default=7)
            p.add_argument("--shift", required=True, help="slots:DAY:N or exploit:ADVISORY:DAY")
        else:
            p.add_argument("--seeds", default="1-3", help="e.g. 1-3 or 4,9,11")
        if name != "baseline":
            p.add_argument("--url", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    args.kit = args.kit.resolve()
    result = {"baseline": cmd_baseline, "score": cmd_score,
              "counterfactual": cmd_counterfactual}[args.command](args)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n")
        print(f"wrote {args.out}")
    if args.command == "counterfactual":
        return 0 if result["verdict"]["deterministic"] and result["verdict"]["causal"] else 1
    if args.command == "score":
        return 0 if all(r["loss"] is not None for r in result["quarters"]) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
