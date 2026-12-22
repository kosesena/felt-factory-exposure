# The Felt Factory

> “In my own words” is mine, translated from Turkish. The rest was drafted for me from my notes and the Band record. See the note in [FACTORY](FACTORY.md).

Sena Köse · Dark Factory Hackathon · Exposure · R5

## In my own words

I built this factory to find security risks, in line with the task we were given. What I want from a factory is not only that it is technically solid. It matters just as much to me that its interface is equally solid. Every problem should feel as if it came out of the same story, and it should feel like the solutions all come from the same factory.

## The run I am submitting

I care as much about the interface as I do about the reliability of the factory behind it. When the problem changes, I want people to recognize the same workshop and crew, and to understand how the story continues. In Exposure, that means being able to follow one risk from a star in Galaxy to a decision in the Control Room.

**R5 means Run 5**, the fifth Exposure run. I selected this run for judging. Each stage is a milestone within that run.

My factory built a service that tracks software exposures, prioritizes upgrades and lets operators inspect what the system knew on a given day. Five Band agents built it in four snapshots. **Stage 3 is the highest stage both reviewers approved.** They blocked Stage 4 on revision `60d788e` after six repairs. Concurrent historical queries exceeded the latency and memory limits.

## For the Judges

I’d start with [Stage 3](stage-3/RUN.md). Open Galaxy, choose a star and follow the selected exposure into the Control Room. Compare what the crew says with the underlying record. The crew chat is a simulation. The five agents’ actual decisions are in the [Band export](room.json).

I gave the five agents one brief in one Band room, and that was the only human message. The `stage-3` tag marks the last release both reviewers approved. The four application directories preserve the room’s final revision, `60d788e`.

| Review question | Evidence |
|---|---|
| How can I run the approved product? | Follow [Stage 3 startup instructions](stage-3/RUN.md) and check `/health`. The dashboard uses the ops token from a fleet reset. |
| How did the agents catch a problem? | In the [room export](room.json), search for `8.33` and compare the [Stage 3 timeline](docs/exposure-r5.md). Audit requested an HTTP retest. Verify reproduced the delay. Core and Product repaired it. |
| Why did the team block Stage 4? | [Loss fell 63.61% across 27 paired scenarios](docs/exposure-r5-stage-4.md#how-much-loss-did-the-planner-avoid), but the [heavy load test](docs/exposure-r5-stage-4.md#where-the-service-hit-its-limit) completed only 13 of 50 reads before the service ran out of memory. Search the export for `CLOSED BLOCK` to see Lead’s decision. |
| What was supplied before the run? | Review the [seat instructions](mandates/), [visual inputs](docs/design-inputs.md), [factory setup and cost](FACTORY.md) and [five-session usage](usage.json). |

## The interface the agents built

I supplied the artwork and the design instructions. Product wrote the interface in the judged room. The screens below show the application with sample data.

| Entry | Galaxy |
|---|---|
| ![Entry screen with the five felt workers](docs/images/entrance.png) | ![Galaxy, where each star is an open exposure](docs/images/galaxy.png) |
| **Control Room** | **Star Factory** |
| ![Control Room with the simulated crew chat](docs/images/control.png) | ![Star Factory with the five workers at one belt](docs/images/factory.png) |

**What I fixed in advance through the design instructions:** the visual identity and three named views, Control Room, Star Factory and Galaxy. The [design disclosure](FACTORY.md#design-inputs-and-implementation-boundary) explains what an organizer confirmed about design skills and what I did not ask.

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

## A later run: R7

I ran the factory again on 21–22 December. R7 has its own room and code, and none of it is in this repository. Both reviewers approved all four R7 stages, and its Stage 4 stayed within the 3 GiB memory limit where R5 ran out. Its planner was much weaker. On the same three simulated Stage 4 quarters, R7 lost between 2.1 and 2.6 times as much as R5.

**Why I am submitting R5.** The planner decides which risks get fixed first, and R5's planner avoids far more loss. I also prefer its interface, where I can follow one risk from a star in Galaxy to the Control Room. The trade-off is reliability: R5's Stage 4 was blocked because it ran out of memory under heavy load, while R7 passed that stage.

## Inspect the evidence

- [Factory setup and cost](FACTORY.md) and [seat instructions](mandates/)
- [Stage 3 investigation and 26 paired scenarios](docs/exposure-r5.md)
- [Stage 4 repair timeline, 27 paired scenarios and load limits](docs/exposure-r5-stage-4.md)
- [Full Band export](room.json) and [five-session usage report](usage.json)

The packaging commits add documentation and records after the room closed. All four application directories retain their original contents.
