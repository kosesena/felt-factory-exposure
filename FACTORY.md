# The Felt Factory

Sena Köse · Exposure R5 · Factory design

The factory turns a specification into a service with two independent reviews. The builders own implementation decisions. The reviewers can stop a release even after all sample checks pass.

## Reproduce the setup

Use BAND Desktop, Git, Docker, Python 3.12 or later and the [event kit](https://github.com/band-ai/starfield-buildathon-2026). Install Claude Code and Codex on the machine hosting the seats. Start in a new workspace containing a checkout named `starfield-buildathon-2026`. From that checkout, follow the [participant guide](https://github.com/band-ai/starfield-buildathon-2026/blob/main/docs/participant-guide.md).

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r harness/requirements.txt
python -m playwright install chromium
python -m harness --help
docker info
mkdir -p ../band-work/result/stage-1 ../band-work/checks
git -C ../band-work/result init -b main
```

Give each BAND seat its own identity, Git author and clean session. Share the absolute result path with each seat. Keep the kit read-only and captures outside the result tree. Grant access to the build, browser and container tools required for each role. Keep credentials in the host's sign-in facilities and outside the repository.

| Seat and source instructions | Harness | Exact model ID | Access | Effort |
|---|---|---|---|---|
| [sf-lead](mandates/sf-lead.md) | Claude Code | `claude-sonnet-5-5` | Claude Max | high |
| [sf-core](mandates/sf-core.md) | Claude Code | `claude-sonnet-5-5` | Claude Max | high |
| [sf-product](mandates/sf-product.md) | Codex | `gpt-6.3-astra` | ChatGPT | high |
| [sf-verify](mandates/sf-verify.md) | Claude Code | `claude-sonnet-5-5` | Claude Max | high |
| [sf-audit](mandates/sf-audit.md) | Codex | `gpt-6.3-astra` | ChatGPT | high |

Load the linked text into each seat. Check the runtime's effective model, effort and authentication. Test reciprocal mentions and tools in a disposable room. Then start a fresh judged room with empty memory. Check for inherited instructions and skills. Preserve the text actually used under the names shown in the room, for example `mandates/sf-core.md`.

## How a stage works

1. **Lead** receives the stage brief from the participant with the workspace path filled in. It opens only the current specification, assigns numbered work and sends the applicable requirements in full. The task is the only human input. If progress becomes impossible, Lead reports the blocker and evidence.
2. **Verify** records acceptance expectations before implementation. **Audit** independently selects counterexamples and unseen workloads before viewing the other review. Each sends Lead a SHA-256 digest of its plan. Keep the underlying checks private until both plans are fixed.
3. **Core and Product** agree on interfaces and work in parallel. Core retains a valid baseline, evaluates marginal improvements and bounded swaps, and stops before the deadline. Product exercises the actual user journey, including keyboard, narrow-screen and failure states. Lead commits each frozen contribution with the implementing seat as author. Product confirms the artwork before implementation. Verify checks the workshop and Galaxy on desktop and mobile. Core investigates ties using small exhaustive controls and reports search truncation.
4. **Verify and Audit** evaluate the same pinned commit. Verify runs its own clean copy. Audit defines blind cases independently. Audit releases inputs only after Verify seals its findings. Verify executes those inputs on a separate clean copy and returns unmodified raw evidence. Audit retains its expected results and judges the comparison. This shares execution infrastructure, so record who ran each test. Verify records full outputs and checks that three deliberately faulty copies trigger the intended failures. Audit exercises public interfaces and compares the candidate with the baseline on its own matched workloads. Serialize heavy checks to reduce timing interference.
5. **Lead** compares both reports after they arrive. Record each defect, who found it, who fixed it, attempts, elapsed time and retest evidence. A reproduced violation blocks release. Missing evidence leaves the decision inconclusive. After a fix, both reviewers reassess the new revision. Only two passes on that revision allow Lead to freeze it and advance.

For the next stage the team copies the previous complete service into a new folder. Earlier stage folders stay frozen. Preserve the room messages and the original commits that explain each handoff and repair.

## Why split the work?

A rehearsal on the Stage 2 samples gave Sonnet 12 passes in 191 seconds at $0.3708. GLM passed 11 after a retry in 398 seconds at $0.0511. The faster complete result justified the extra cost for Core. Product and Audit use a second model family so that design and independent review bring different assumptions to the work. The [design instructions](mandates/felt-factory-design/SKILL.md) and [workshop](mandates/felt-factory-design/references/workshop.md) accompany the five mandates. Lead reported that three other referenced design guides were outside the disclosed instructions and unused.

## What the reviewers caught

On 20 December at 23:04, a plan took 8.33 seconds. Even a summary request waited about eight seconds. Product narrowed the search and Core let reads continue during planning. On the repaired build, the 10-into-9 case took 4 ms. In a separate 19.653-second run, all 2,000 other requests succeeded and the slowest took 220.4 ms. Exact search still has no guaranteed time bound. See the [measurements](docs/exposure-r5.md).

Stage 4 tested the difference between when something happened and when the service learned about it. The reviewers compared historical answers across restarts and imports, then tested concurrent reads. All 5,488 blind HTTP requests passed and loss fell in 27 of 27 paired scenarios. Under a 3 GiB limit, only 13 of 50 concurrent reads on the heavy history succeeded before memory ran out. Both reviewers blocked the sixth repair. Lead closed the run. Additional screen captures filled an evidence gap without changing that decision. See the [repair log](docs/exposure-r5-stage-4.md).

## Time and cost

The full room spans 17:07:17 on 20 December to 06:50:33 on 21 December 2026 in Istanbul, about 13 hours 43 minutes. Band displayed an estimated **$238** for this room. Actual subscription billing may differ. The [usage report](usage.json) counts the five agent sessions only. The separate packaging conversation was excluded.

| Model | Sessions | Input | Cache writes | Cache reads | Output |
|---|---:|---:|---:|---:|---:|
| Claude Sonnet 5.5 | 3 | 3,774 | 9,650,029 | 661,995,565 | 1,831,828 |
| GPT-6.3 Astra | 2 | 1,583,646 | 0 | 128,749,069 | 263,957 |

## Record of deviations

Lead copied the artwork and prior snapshots forward and relayed file text when Product lacked read access. Core once edited frozen files without approval and reverted those edits before commit. Lead committed the builders' work with their authorship. The harness automatically added a Claude co-author trailer, including on Product commits. Verify appended evidence after sealing its original findings. The [room log](room.json) preserves the sequence.

## Workspace details for another run

Use a fresh room and an empty result repository. Keep the kit, result, inputs and checks under one workspace. Put the design instructions under band-work/inputs/felt-factory-design and supply the relevant artwork in its assets folder. The shipped artwork is available under [stage-4/app/static/art](stage-4/app/static/art/). Use the actual seat handles for mentions. Give Lead the workspace, paths to the ordered briefs and the stage acceptance rule in one dispatch. The first participant message in the export contains the original paths for reference. Replace those paths for a new host.

Verify should store its evidence under band-work/checks/verify and Audit under band-work/checks/audit, outside the result tree. If an agent lacks a permission, record that limitation and route the action to a seat with access. Keep the working revision fixed during review. Preserve any blocked snapshot and its decision alongside the most recent approved tag.

## Design inputs and implementation boundary

Sena chose a consistent visual identity for different applications built by the factory. The [design instructions](mandates/felt-factory-design/SKILL.md), [workshop notes](mandates/felt-factory-design/references/workshop.md) and [31 source PNGs](mandates/felt-factory-design/assets/) were available before implementation. The workshop notes refer to [16 pose studies](mandates/felt-factory-design/references/poses/) from the team's general-purpose animation. They are included for disclosure. They are not runtime frames. Lead reported that the separate art direction, typography and animation guides were not used.

The judged room produced the service and interface code. Lead integrated supplied artwork unchanged. Stage 1 contains no PNGs. Stages 2, 3 and 4 each use the same 17 original images. The [file inventory](docs/design-inputs.md) records which assets shipped. The separate offline preview was adapted after closure and is excluded from this repository. Presentation illustrations and simulated Factory Chat are distinct from the Band transcript.

The export records one human text dispatch in one room. The packaging commits preserve the application trees at `60d788e`. Operations, sample data for the presentation and post-run checks did not change these trees.
