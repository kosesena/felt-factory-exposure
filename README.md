# The Felt Factory

> The section “In my own words” is mine, translated from Turkish. The tables, commands and captions below it were compiled for me from the Band record. See the note in [FACTORY](FACTORY.md).

Sena Köse · Dark Factory Hackathon · Exposure · R5

## In my own words

I built this factory to find security risks, in line with the task we were given. What I want from a factory is not only that it is technically solid. It matters just as much to me that its interface is equally solid. Every problem should feel as if it came out of the same story, and it should feel like the solutions all come from the same factory.

## Reference

| Fact | Value |
|---|---|
| Submitted run | R5, the fifth Exposure run |
| Highest stage both reviewers approved | [Stage 3](stage-3/RUN.md), tag `stage-3` |
| Stage 4 | Blocked on revision `60d788e` after six repairs (latency and memory limits) |
| Crew chat in the app | Simulation. The agents' real messages are in [room.json](room.json) |
| Views named in advance by the design instructions | Control Room, Star Factory, Galaxy ([disclosure](FACTORY.md#design-inputs-and-implementation-boundary)) |
| Later run, R7 (not in this repository) | Both reviewers approved all four stages. On the same three simulated Stage 4 quarters it lost 2.1 to 2.6 times as much as R5 |

| Review question | Evidence |
|---|---|
| How can I run the approved product? | Follow [Stage 3 startup instructions](stage-3/RUN.md) and check `/health`. The dashboard uses the ops token from a fleet reset. |
| How did the agents catch a problem? | In the [room export](room.json), search for `8.33` and compare the [Stage 3 timeline](docs/exposure-r5.md). Audit requested an HTTP retest. Verify reproduced the delay. Core and Product repaired it. |
| Why did the team block Stage 4? | [Loss fell 63.61% across 27 paired scenarios](docs/exposure-r5-stage-4.md#how-much-loss-did-the-planner-avoid), but the [heavy load test](docs/exposure-r5-stage-4.md#where-the-service-hit-its-limit) completed only 13 of 50 reads before the service ran out of memory. Search the export for `CLOSED BLOCK` to see Lead’s decision. |
| What was supplied before the run? | Review the [seat instructions](mandates/), [visual inputs](docs/design-inputs.md), [factory setup and cost](FACTORY.md) and [five-session usage](usage.json). |

## Screens, with sample data

| Entry | Galaxy |
|---|---|
| ![Entry screen with the five felt workers](docs/images/entrance.png) | ![Galaxy, where each star is an open exposure](docs/images/galaxy.png) |
| **Control Room** | **Star Factory** |
| ![Control Room with the simulated crew chat](docs/images/control.png) | ![Star Factory with the five workers at one belt](docs/images/factory.png) |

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

The shipped checks passed on all four snapshots in an isolated packaging run. My agents' additional tests exposed the Stage 4 failure. These are local results. The organizers determine the official score.

## Inspect the evidence

- [Factory setup and cost](FACTORY.md) and [seat instructions](mandates/)
- [Stage 3 investigation and 26 paired scenarios](docs/exposure-r5.md)
- [Stage 4 repair timeline, 27 paired scenarios and load limits](docs/exposure-r5-stage-4.md)
- [Full Band export](room.json) and [five-session usage report](usage.json)

The packaging commits add documentation and records after the room closed. All four application directories retain their original contents.
