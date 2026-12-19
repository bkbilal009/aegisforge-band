# AegisForge BAND · Three-seat factory

Before Builder receives the task, Judge predicts what should change when one input changes and what should stay the same. The room records that prediction. Judge then runs both cases against the exact commit Builder delivers. This order makes it possible to tell whether a check was designed independently of the implementation.

## Who does what

| BAND identity | Instructions | Responsibility |
| --- | --- | --- |
| Lead · `@lead` | [lead.md](mandates/lead.md) | Opens one specification at a time, delegates the complete task and freezes accepted revisions. |
| Builder · `@builder` | [builder.md](mandates/builder.md) | Owns source, tests and packaging. Commits each repair separately. |
| Judge · `@judge` | [judge.md](mandates/judge.md) | Predicts outcomes, builds and tests a clean revision, and alone can accept it. |

Three seats keep the number of full-specification transfers small. The trade-off is that Judge owns both prediction and runtime checks. A slow build can hold up review. Judge can read the diff during a build, but only one resource-intensive check runs at a time.

## Reproduce the setup

1. Install [BAND Desktop](https://docs.band.ai/band-desktop/install), Git, Docker and Python 3.12+. Sign in to the coding runtime outside the repository. Prepare the [official kit](https://github.com/band-ai/starfield-buildathon-2026/blob/main/docs/participant-guide.md#prepare) and its virtual environment. Keep the kit, result repository, private notes and check outputs separate.
2. In a **fresh** workspace, run these commands from the kit root in a Unix shell. Use an empty result repository for the judged run. Practice uses a separate room, repository and check directory.

   ```sh
   set -e
   KIT="$(pwd -P)"
   WORK="$(dirname "$KIT")/band-work"
   RESULT="$WORK/result"
   mkdir -p "$WORK/checks"
   mkdir "$RESULT"
   git -C "$RESULT" init -b main
   . .venv/bin/activate
   python -m harness --help
   docker info
   printf '%s\n' "$KIT" "$RESULT" "$WORK/checks"
   ```

3. In [Agents → New agent](https://docs.band.ai/band-desktop/agents), create each identity above. Under **Add instructions**, link its matching Markdown file. Leave extra instructions and saved memory empty. Set **OpenCode**, **`google/gemini-3.5-flash-lite`**, **low** effort for each seat. Match the headers to the actual runtime before launch if it changes. Configure a distinct Git identity for each seat and use the same absolute result path. Give seats access to the kit, scratch space and required tools. Keep private notes and human QA scripts out of their workspace.
4. In a practice room, verify a direct reply in both directions with real BAND mentions. Check that all seats see the same files and revision, and that the verifier can run Git, Docker, the harness and browser checks without prompting. Keep unattended permissions scoped to the run environment. For Windows seats on WSL, `wslpath -w "$RESULT"` prints the Windows path. Run Linux commands inside the same WSL distribution using the corresponding Linux paths. Test both views before dispatch.
5. Start clean for the judged run. Add the roster to a fresh room. Give Lead a single task with the track, absolute kit, result and checks paths, and ordered spec filenames. Use the [organizers’ dispatch pattern](https://github.com/band-ai/starfield-buildathon-2026/blob/main/docs/participant-guide.md#example-prompt-for-your-lead-seat). Once dispatched, observe only. No hints, approvals, manual fixes or human reruns.

## From prediction to verdict

1. **Predict.** Lead sends Judge the whole current task and specification. Judge posts the clause, baseline, single change, expected difference and invariants. Lead waits for that timestamped message before assigning Builder. Every delegation includes the complete applicable text and paths. Long messages use numbered parts and a direct acknowledgment.
2. **Build.** Builder extends a copy of the previous frozen folder, excluding nested Git metadata. Each folder contains its own source, `Dockerfile` and `RUN.md`. Builder sends Judge the full commit hash, reproduction commands, prediction and requirements. Builder makes no changes during review.
3. **Verify.** Judge checks a clean copy of that hash, follows `RUN.md`, replays both cases from equal starting states and probes a requirement outside the samples. From the activated kit, run the following with `REV` set to the full candidate hash and `N` to the current stage. Use a new scratch directory for every attempt.

   ```sh
   set -e
   SCRATCH="$(mktemp -d "$WORK/checks/review.XXXXXXXX")"
   git clone --quiet --no-local "$RESULT" "$SCRATCH/repo"
   git -C "$SCRATCH/repo" checkout --quiet --detach "$REV"
   test "$(git -C "$SCRATCH/repo" rev-parse HEAD)" = "$REV"
   python -m harness run --track exposure --repo "$SCRATCH/repo" \
     --stage "$N" --mode isolated --out "$SCRATCH/report"
   ```

   For toy practice use `--track toy`. Check the claimed stage and current and earlier suite results. The harness may probe whether the current build already implements the next stage. That probe can fail by design. Preserve logs outside the repository. A stage claim alone cannot establish compliance with untested clauses.
4. **Repair or freeze.** Judge returns a failure to Builder with the hash, clause, input, command, expected and actual results. Builder commits the root fix and regression test. Judge repeats the original replay and full checks on the new hash. A verdict for an older candidate cannot release the new one. Lead records a matching acceptance before opening the next specification. A persistent blocker ends the stage with evidence and the last verified hash.

## Evidence, time and cost

**Rehearsal status.** Before this revision, the three-seat host confirmed reciprocal Lead–Builder and Lead–Judge messages and a write from Windows into the WSL checkout. The first toy handoff hit a provider input limit of 250,000 tokens per minute. That figure is a rate ceiling. Builder's result was still unverified at that point. To limit duplicate input, these mandates ask seats to acknowledge complete handoffs, resend only missing parts and avoid concurrent retries. A quota error cannot count as a passing check.

**Judged run.** No final room export or provider accounting is available for this configuration yet. Delivery time, spend and accepted stages remain unmeasured. After the final report, choose **Open in Band → Download → Download full session** and save the unfiltered export as `room.json`. Measure elapsed time between the first and last seat messages, including waits. Record the verified stage and full hash, the prediction and replay timestamps, and any rejected hash, observed defect and verified repair. If review found no defect, report that outcome.

From the activated kit, run `python -m harness usage "$(dirname "$KIT")" --out "$RESULT/usage.json"` on the run host. Review counted sessions and exclude unrelated ones with `--exclude`. The collector reads Claude Code and Codex logs. For OpenCode, preserve the genuine output even if it lists no sessions. For every model, record seat time or token counts from the room or provider, and the actual spend shown by the provider. Keep rehearsal usage separate. An empty collector result cannot establish zero cost.

After the run, add the exact mandates used, README.md, FACTORY.md, usage.json and the full room export. Preserve the original agent commits. Inspect all files and the export for private data before publication. From the kit, run `python -m harness check "$RESULT" --track exposure`. Repeat on a fresh clone and run `python -m harness run --track exposure --repo "$CLONE" --all --mode isolated` with `CLONE` set to that clone's absolute path. Inspect the reciprocal mentions and compare the accepted hashes with Git history.
