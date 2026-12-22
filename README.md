# The Felt Factory

Sena Köse · Dark Factory Hackathon · Exposure · R5

Five AI agents built a dashboard that shows which deployments run vulnerable software, when fixes are due, and which upgrades to prioritize.

[Try the Stage 3 demo](#try-the-stage-3-demo) · [Explore the factory](FACTORY.md) · [Review the evidence](#inspect-the-evidence)

![The Control Room with five felt characters and a simulated conversation about a selected exposure](docs/images/control.png)

*Control Room with sample data. The crew chat is simulated. The [Band transcript](room.json) records the agents’ actual work.*

## Why I built The Felt Factory

When I started this hackathon, I kept asking myself a question. If I gave the same factory ten completely different problems, would I recognize its work every single time?

For me, a factory should have an identity. I wanted every product it creates to feel like it belongs to the same universe, even when the problems it solves are entirely different.

That is how The Felt Factory was born.

I chose felt characters because I wanted to bring warmth and personality into a highly technical problem. Each character has a responsibility, a way of thinking and a place in the factory. Together, they make an otherwise invisible process easier to understand.

I care deeply about how a product works and how it feels to use. I wanted my agents to share that attention to detail.

One of the things I learned during this hackathon was how difficult it is to give agents enough freedom to make their own decisions while maintaining a consistent identity and high engineering standards.

I also learned to appreciate the moments when my factory refused to ship. Building a team that can recognize its own mistakes, challenge its decisions and stop when something is wrong became one of the most meaningful parts of this project.

I wanted to build a factory I could trust enough to leave running overnight, and whose work I would recognize in the morning.

**One Factory. Infinite Galaxies.**

> I used AI to draft the introduction from my own notes in Turkish and reviewed the English text. AI also helped prepare the tables, captions and local demo instructions. See the note in [FACTORY](FACTORY.md).

## Try the Stage 3 demo

Stage 3 is the latest version both reviewers approved. This example creates a disposable fleet with one deployment, `gateway`, running `libz` 1.0.0. Advisory `A1` affects that version.

From the repository root, start a fresh container with Docker.

```sh
docker build -t felt-r5-readme:stage3 ./stage-3
docker run --rm -d --name felt-r5-demo-local -p 127.0.0.1:18085:8080 felt-r5-readme:stage3
```

<details>
<summary><strong>Load the sample fleet</strong> · Run this block in Bash with curl installed</summary>

Use only the fresh container above. The reset replaces all data in the target instance. All tokens below are local demo values.

```bash
(
set -e
base=http://127.0.0.1:18085
curl -fsS "$base/health"
curl -fsS "$base/_test/reset" -H 'Content-Type: application/json' \
  -d '{"teams":[{"team_id":"t1","token":"demo-team"}],"deployments":[{"deployment_id":"gateway","team_id":"t1","criticality":3,"windows":[0,3]}],"feed_token":"demo-feed","scanner_token":"demo-scan","ops_token":"demo-ops"}'
post_demo() {
  curl -fsS "$base/$1" -H "Authorization: Bearer $2" \
    -H "Idempotency-Key: $3" -H 'Content-Type: application/json' -d "$4"
}
post_demo releases demo-feed r1 '{"package":"libz","version":"1.0.0","day":0}'
post_demo releases demo-feed r2 '{"package":"libz","version":"1.2.0","day":0}'
post_demo advisories demo-feed a1 '{"advisory_id":"A1","package":"libz","ranges":[{"introduced":"1.0.0","fixed":"1.2.0"}],"severity":75,"likelihood":120,"day":0}'
post_demo deployments/gateway/scans demo-scan s1 '{"day":0,"packages":[{"package":"libz","version":"1.0.0"}]}'
curl -fsS "$base/summary" -H 'Authorization: Bearer demo-ops'
)
```

</details>

Open the [local dashboard](http://127.0.0.1:18085/dashboard), enter **demo-ops** and choose **Open fleet**. Expect **1 open exposure** and a **risk score of 225**. Open **Galaxy** and select the star to see the crew discuss the exposure in **Control Room**.

When finished, run `docker stop felt-r5-demo-local` to remove the demo container.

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

![Star Factory with the five workers at one belt](docs/images/factory.png)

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
