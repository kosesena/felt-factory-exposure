# Exposure R5 · What happened during a slow plan?

On 20 December, a plan took more than eight seconds. The part that prompted a repair was what happened to everyone else. People asking for a summary had to wait almost as long. Lead coordinated two changes. Product reduced the search space and Core let the service handle other requests while a plan was running.

This checkpoint covers the first 26 paired scenarios in Stage 3. Times are local (UTC+3), from Git, BAND messages and test records.

[Continue to Stage 4 · Historical reports, load tests and repairs](exposure-r5-stage-4.md)

## Sunday, 20 December 2026

| Time | Event |
| --- | --- |
| ~17:09 | Lead, Core, Product, Verify and Audit started the Exposure run in one BAND room. |
| 18:43:27 | The team tagged Stage 1. |
| 19:47:20 | The team tagged Stage 2. |
| 21:09:14 | Revision `b66120a` cached dependency calculations. It became the reference for the paired comparisons below. |
| 22:59:43 | Audit asked Verify to measure other HTTP requests during the difficult 10-into-9 case. |
| 23:04 | Verify measured 8.33 and 8.31 seconds for plan creation. Other requests waited about eight seconds. Lead requested a repair. |
| 23:07:33 | Product’s `a53d1c1` skipped branches where the required moves exceeded available capacity. |
| 23:09:23 | Core’s `098aac4` released the service lock during plan search. |
| 23:11:53 | Product’s `7133161` used available capacity to calculate a tighter minimum number of slots. |
| 23:27 | On `098aac4`, the 10-into-9 case took 4 ms. During a separate 19.653-second plan, all 2,000 other requests succeeded with up to 50 in flight. The slowest took 220.4 ms. |
| 23:39 | Verify reported that 9-into-9 still took 10.775 seconds on `098aac4`. Reads during that test took at most 16 ms. |
| 23:41 | Audit checked 20 threshold records on `7133161`. Responses took 8–17 ms. The extra reads began after those plans finished, so these records measure plan speed alone. |

## Monday, 21 December 2026

| Time | Event |
| --- | --- |
| 00:02 | The supplied checks passed in both host and isolated modes. |
| 00:22 | Three corrected rounds of concurrent planning checks passed, 780 out of 780. |
| 00:33 | Verify reported 19,612 API checks with zero failures and started comparing the two revisions. |
| 00:34 | Verify explained the original 20 flags in 260 checks. A new key for an earlier day correctly returned `409 stale_time`. Replaying the original key returned `201`. The test had expected the wrong error for the new key. |
| 00:36 | Audit preserved the original results and requested a separate comparison of dropped connections through Docker’s forwarded port and through loopback. |
| 01:05:53 | The final paired trace was saved. All 26 loss totals matched the earlier implementation. |
| 01:20:38 | Verify sealed the findings and cleared the previous blocker. |
| 01:22:08 | Audit found that the 300-deployment summaries reported one deployment and two plan records were truncated. |
| 01:22:40 | Audit confirmed all 3,932 blind requests, two hard restarts and 104 chat and Escape checks passed. |
| 01:22:41 | Verify supplied full replay responses with corrected deployment counts, preserving the original records. |
| 01:22:52 | Verify approved `7133161`. |
| 01:23:58 | Audit approved the same revision after checking all 2,023 upgrades in four replays. Audit also reported improvement in all 26 scored quarters against the competition baseline. |
| 01:24:06 | Lead recorded **Stage 3 PASS** and froze the first three stages. Stage 4 was on hold at the handoff. |

### Limits recorded at sign-off

Exact search has no proven time bound. The slowest chain plan with 50 requests in flight took 950.4 ms. Simultaneous difficult searches slowed an earlier revision. A crash after acceptance leaves that day marked as planned. Docker port forwarding showed intermittent errors in 94 of 300 burst rounds, including synchronization failures. All 300 loopback rounds passed.

## Paired scenarios · 21 December

All 26 pairs returned the same total loss on both revisions across 2,880 simulated days per version. Matching totals do not establish that every daily decision matched. This comparison measures regression against an earlier implementation. It does not measure improvement over the competition baseline or confer Stage 3 approval.

Each time is the last write to the candidate trace, rounded down to the second. The final column gives the slowest recorded call on the candidate in seconds. The table records the comparison completed before independent sign-off.

| # | Saved (UTC+3) | Profile and size | Seed | Days | Loss · b66120a | Loss · 7133161 | Max call (s) |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 00:34:26 | standard-default | 1 | 90 | 101,025,644 | 101,025,644 | 0.042 |
| 2 | 00:35:21 | standard-default | 2 | 90 | 88,224,823 | 88,224,823 | 0.046 |
| 3 | 00:36:09 | standard-default | 3 | 90 | 62,240,193 | 62,240,193 | 0.046 |
| 4 | 00:36:55 | standard-default | 4 | 90 | 39,462,117 | 39,462,117 | 0.026 |
| 5 | 00:37:45 | standard-default | 5 | 90 | 79,231,840 | 79,231,840 | 0.040 |
| 6 | 00:38:36 | standard-default | 6 | 90 | 54,565,381 | 54,565,381 | 0.034 |
| 7 | 00:39:29 | standard-default | 7 | 90 | 80,130,153 | 80,130,153 | 0.054 |
| 8 | 00:40:23 | standard-default | 8 | 90 | 93,486,487 | 93,486,487 | 0.032 |
| 9 | 00:41:14 | standard-default | 9 | 90 | 70,277,657 | 70,277,657 | 0.032 |
| 10 | 00:42:04 | standard-default | 10 | 90 | 60,567,241 | 60,567,241 | 0.039 |
| 11 | 00:44:23 | standard-largest | 1 | 180 | 358,232,128 | 358,232,128 | 0.063 |
| 12 | 00:46:53 | standard-largest | 2 | 180 | 460,472,749 | 460,472,749 | 0.065 |
| 13 | 00:47:43 | shared-default | 1 | 90 | 103,654,481 | 103,654,481 | 0.037 |
| 14 | 00:48:38 | shared-default | 2 | 90 | 95,338,438 | 95,338,438 | 0.048 |
| 15 | 00:49:27 | shared-default | 3 | 90 | 51,006,354 | 51,006,354 | 0.030 |
| 16 | 00:50:18 | shared-default | 4 | 90 | 40,518,270 | 40,518,270 | 0.042 |
| 17 | 00:51:09 | shared-default | 5 | 90 | 76,848,602 | 76,848,602 | 0.101 |
| 18 | 00:53:39 | shared-largest | 1 | 180 | 211,871,763 | 211,871,763 | 0.169 |
| 19 | 00:56:20 | shared-largest | 2 | 180 | 400,135,367 | 400,135,367 | 0.086 |
| 20 | 00:57:12 | staggered-default | 1 | 90 | 91,143,733 | 91,143,733 | 0.042 |
| 21 | 00:58:07 | staggered-default | 2 | 90 | 80,114,523 | 80,114,523 | 0.038 |
| 22 | 00:58:58 | staggered-default | 3 | 90 | 50,351,728 | 50,351,728 | 0.034 |
| 23 | 00:59:49 | staggered-default | 4 | 90 | 41,078,523 | 41,078,523 | 0.049 |
| 24 | 01:00:42 | staggered-default | 5 | 90 | 69,047,263 | 69,047,263 | 0.054 |
| 25 | 01:03:13 | staggered-largest | 1 | 180 | 214,050,892 | 214,050,892 | 0.057 |
| 26 | 01:05:53 | staggered-largest | 2 | 180 | 371,030,386 | 371,030,386 | 0.094 |
