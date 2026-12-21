# The Felt Factory

Sena Köse · Dark Factory Hackathon · Exposure · R5

The service tracks software exposures, prioritizes upgrades and lets operators inspect what the system knew on a given day. Five Band agents built four snapshots. **Stage 3 is the highest stage both reviewers approved.** They blocked Stage 4 on revision `60d788e` after six repairs. Concurrent historical queries exceeded the latency and memory limits.

## For the Judges

Five agents worked in one Band room from a single human brief. Start with the `stage-3` tag, the last release both reviewers approved. The four application directories preserve the room’s final revision, `60d788e`.

| Review question | Evidence |
|---|---|
| How can I run the approved product? | Follow [Stage 3 startup instructions](stage-3/RUN.md) and check `/health`. The dashboard uses the ops token from a fleet reset. |
| How did the agents catch a problem? | In the [room export](room.json), search for `8.33` and compare the [Stage 3 timeline](docs/exposure-r5.md). Audit requested an HTTP retest. Verify reproduced the delay. Core and Product repaired it. |
| Why did the team block Stage 4? | [Loss fell 63.61% across 27 paired scenarios](docs/exposure-r5-stage-4.md#how-much-loss-did-the-planner-avoid), but the [heavy load test](docs/exposure-r5-stage-4.md#where-the-service-hit-its-limit) exhausted memory after 13 of 50 reads completed. Search the export for `CLOSED BLOCK` to see Lead’s decision. |
| What was supplied before the run? | Review the [seat instructions](mandates/), [visual inputs](docs/design-inputs.md), [factory setup and cost](FACTORY.md) and [five-session usage](usage.json). |

## Run a snapshot

Each folder is self-contained. Follow its RUN.md for the Docker build and startup instructions. Times below are local to Istanbul on 20–21 December 2026.

| Snapshot | Room decision | Time |
|---|---|---|
| [Stage 1](stage-1/RUN.md) | Approved | 20 Dec 18:43 |
| [Stage 2](stage-2/RUN.md) | Approved | 20 Dec 19:47 |
| [Stage 3](stage-3/RUN.md) | Approved | 21 Dec 01:24 |
| [Stage 4](stage-4/RUN.md) | Closed with BLOCK | 21 Dec 06:49 |

With Docker running, use the [event kit](https://github.com/band-ai/starfield-buildathon-2026) from its checkout with the harness dependencies installed. Set RESULT to the absolute path of this repository.

```sh
python -m harness check "$RESULT" --track exposure
python -m harness run --repo "$RESULT" --track exposure --all --mode isolated --out ../isolated-review
```

The shipped checks passed on all four snapshots in an isolated packaging run. The team's additional tests exposed the Stage 4 failure. These are local results. The organizers determine the official score.

## Inspect the evidence

- [Factory setup and cost](FACTORY.md) and [seat instructions](mandates/)
- [Stage 3 investigation and 26 paired scenarios](docs/exposure-r5.md)
- [Stage 4 repair timeline, 27 paired scenarios and load limits](docs/exposure-r5-stage-4.md)
- [Full Band export](room.json) and [five-session usage report](usage.json)

The packaging commits add documentation and records after the room closed. All four application directories retain their original contents.
