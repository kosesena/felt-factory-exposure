# Exposure R5 · Stage 4 results

**The team closed the run at 06:49:26 on 21 December 2026 (UTC+3) with CLOSED BLOCK.** Both reviewers approved Stages 1–3 and Lead tagged them. Stage 3 remains the highest approved stage. This is the factory’s internal verdict.

Stage 4 reduced loss in all 27 paired scenarios and passed all 5,488 blind HTTP requests. Verify and Audit blocked revision `60d788e` because the service exceeded the one-second limit and ran out of memory during separate load tests. Lead stopped after six repairs.

[Earlier stages and the 26 paired scenarios](exposure-r5.md)

Times come from BAND messages and local test records. Each measurement applies to the revision in its row.

## What should a report about day 8 say?

An exposure opens on day 0. On day 10, a report arrives that exploitation began on day 3. On day 11, a late scan from day 5 shows that the package was already gone. The question is always about day 8. Only the information available to the person asking changes.

| Information available through | Expected day 8 risk in Audit’s example | Reason |
| --- | ---: | --- |
| Day 9 | 900 | The team knows about the exposure. |
| Day 10 | 9,000 | The team now knows that exploitation began on day 3. |
| Day 11 | 0 | The late scan shows that the package had already been removed. |

Audit proposed this case to distinguish the date of an event from the date the service learned about it. Verify also checked whether the same answers survived a restart or data transfer.

## Build and tests

| Time | Revision | Event |
| --- | --- | --- |
| 01:24:28 | Stage 4 preparation | Lead distributed the requirements and held code changes until the test plan was fixed. |
| 01:25:21 | Design | Product retained the five agents, Control Room, Galaxy and Star Factory. The dashboard would display the last day of risk acceptance separately from exposure status. |
| 01:27:19–01:27:41 | Release | Audit sealed the blind cases. Verify sealed the checklist. Lead released Stage 4 from the Stage 3 tag. |
| 01:30:24 | `8a1074d` | Product delivered the first planner and dashboard changes. |
| 01:41 | `8fda586` | Core delivered the service. Lead combined the two sets of changes. |
| 01:42:05 | `8fda586` | Verify reproduced a server error for past summaries after a late exploitation report. The calculation received a pair of values where it needed one number. |
| 01:43 | `d4daf6f` | Repair 1 corrected the summary calculation and preserved pending Stage 3 plans during import. Product also preserved exact risk acceptance dates above the browser’s safe integer range. |
| 01:44–01:53 | `d4daf6f` | All 285 directed checks passed. Across 120 histories, Verify recorded 230,431 requests and 102,951 comparisons with no failures. All 18 pending-plan migration checks passed. |
| 01:58 | `d4daf6f` | One of 19,607 earlier-stage checks expected stale_time and received unknown_release. Both responses used HTTP 409. The cause was unresolved at this point. |
| 02:22 | `d4daf6f` | The planner had no recorded violations across 960,000 generated cases. On the 480,000 cases paired with Stage 3, all ten batch digests matched. |
| 02:27 | `d4daf6f` | Seven load tests recorded 177 plan requests with 50 requests in flight. The slowest plan took 814.1 ms. |
| 02:30 | `d4daf6f` | A separate workload exposed a bottleneck. The first summary for a past day took up to 2.28 seconds. Other requests waited up to about seven seconds. |
| 02:32 | `6c68cbe` | Repair 2 moved calculations to the point where the service accepted incoming data. |
| 02:38–02:43 | `6c68cbe` | All 305 directed checks passed. Two history suites, including days with no events, recorded 51,475 and 35,963 comparisons without failures. |
| 02:56 | `6c68cbe` | Restart took 109.0 and 112.4 seconds against a 60-second limit. Import took 126.5 seconds against a 10-second limit. The load driver stopped waiting after 90 seconds. |
| 02:59 | `476cad1` | Repair 3 reduced repeated work during replay and import. |
| 03:10 | `6c68cbe` | Verify reported that first reads still took up to 2.02 seconds on the earlier revision. |
| 03:12 | `f01eae7` | Repair 4 narrowed history calculations to affected deployments and prepared past results in the background. |
| 03:25 | `f01eae7` | On a fleet with 28,804 open exposures, restart took 7.03–7.26 seconds and import took 1.59 seconds. All 40 past and four current responses matched their pre-restart values. Immediately after restart, 88 of 100 historical requests exceeded one second with 50 in flight. |
| 03:26 | `7efb258` | Repair 5 moved the preparation work into startup and import. Verify must measure both operations and the first reads together. |
| 03:48–03:49 | `7efb258` | On the 5.84 MB export, all 100 first reads after restart took under a second with 50 requests in flight. Import took 7.535 seconds. |
| 04:16–04:44 | `7efb258` | The heavier history included 53,700 late scans and 99,612 accepted amendments. Importing the 34.44 MB export exhausted the container’s 3 GiB memory allowance. Audit counted repeated changes to existing records as in scope. |
| 04:47 | `60d788e` | Lead selected repair 6 for the verdict. Core limited cached data and preparation work. |
| 05:08–05:09 | `60d788e` | Verify and Audit confirmed that heavy import and restart now passed. A first historical summary still took 19.9 seconds. With 50 distinct historical requests, the container ran out of memory after answering 13. |
| 05:24–05:32 | `60d788e` | Three reference suites recorded 92,352 comparisons without failures. The earlier error-code difference came from a nine-day-old scan. Stage 4 accepts scans up to 14 days late, so the service reached the unknown-release check. |
| 05:40 | `60d788e` | The supplied harness passed 6/6 in both host and isolated modes. |
| 06:19:55 | `60d788e` | All 27 loss comparisons finished. The candidate improved on the Stage 4 reference in every pair. |
| 06:23 | `60d788e` | Verify recorded 664 passing dashboard checks and 82 passing checks for risk acceptance. |
| 06:38:25 | `60d788e` | Verify issued **BLOCK**. With 50 concurrent historical reads, only 14 requests on the middle dataset and 13 on the heavy dataset succeeded before the container ran out of memory. |
| 06:39:46 | `60d788e` | Audit released the blind inputs after checking the findings and revision. |
| 06:43 | `60d788e` | Audit independently reconstructed all 31 distinct historical summaries returned on the two large histories. Every field matched. |
| 06:45 | `60d788e` | Audit reconciled all 5,220 daily loss records using regenerated exploitation dates. Hidden events contributed 27,063 to each policy’s total. Removing this amount from both sides preserved all 27 wins. |
| 06:48:51 | `60d788e` | Audit issued **BLOCK**. The blind suite passed 5,488 requests, two recoveries, 104 chats, 100 Activity views and 204 focus returns. The load failures remained. |
| 06:49:26 | `60d788e` | Lead closed the run with **CLOSED BLOCK**. Stages 1–3 retained their tags and approvals. |

## Where the service hit its limit

Both large histories covered 300 deployments, 600 advisories, 3,000 releases and 59,670 scans, including 53,700 late scans. The heavy history included 99,612 accepted amendments. One client process opened 50 connections for the concurrent read test.

| Test on the final revision | Middle history | Heavy history |
| --- | ---: | ---: |
| First day-14 summary after import | 10.266 s | 19.922 s |
| First day-14 summary after restart | 9.032 s | 20.667 s |
| Current summary waiting behind a historical read | 7.118 s | 20.493 s |
| Successful concurrent reads before memory exhaustion | 14 of 50 | 13 of 50 |

Both containers had a 3 GiB memory limit. On the heavy history, 33 of 50 concurrent late scans also exceeded one second. Import and restart met their own limits on all three histories. Even the normal history showed occasional overruns after restart under load. The team noted host sensitivity, no proven upper bound on exact search and incomplete restart logs. Some request bodies were regenerated from seeds.

## How much loss did the planner avoid?

Verify compared the Stage 4 reference policy and the candidate on the same seeds for 2,610 simulated days per policy. The totals fell from 9,384,993,613 to 3,415,155,405. That is a **63.61% reduction** across these scenarios, calculated from summed loss. Across the 2,610 days the candidate had 33 worse days and 30 ties. This measure covers planning quality. It does not measure how many concurrent users the service can support.

| Profile and size | Seed | Days | Reference loss | Candidate loss | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| interrupted-default | 1 | 90 | 379,239,963 | 156,383,515 | 58.8% |
| interrupted-default | 2 | 90 | 347,568,375 | 128,916,791 | 62.9% |
| interrupted-default | 3 | 90 | 296,986,043 | 107,441,291 | 63.8% |
| interrupted-default | 4 | 90 | 343,349,515 | 76,596,593 | 77.7% |
| interrupted-default | 5 | 90 | 283,549,355 | 115,256,044 | 59.4% |
| shared-default | 1 | 90 | 359,249,288 | 136,051,029 | 62.1% |
| shared-default | 2 | 90 | 320,206,005 | 106,791,735 | 66.6% |
| shared-default | 3 | 90 | 274,180,049 | 79,659,472 | 70.9% |
| shared-default | 4 | 90 | 316,805,603 | 59,382,853 | 81.3% |
| shared-default | 5 | 90 | 272,287,970 | 100,226,665 | 63.2% |
| staggered-default | 1 | 90 | 342,080,249 | 137,097,222 | 59.9% |
| staggered-default | 2 | 90 | 300,153,915 | 101,041,717 | 66.3% |
| staggered-default | 3 | 90 | 256,956,060 | 72,776,629 | 71.7% |
| staggered-default | 4 | 90 | 308,677,272 | 64,700,737 | 79.0% |
| staggered-default | 5 | 90 | 254,210,444 | 85,504,694 | 66.4% |
| standard-default | 1 | 90 | 266,019,955 | 124,297,962 | 53.3% |
| standard-default | 2 | 90 | 187,428,651 | 102,956,898 | 45.1% |
| standard-default | 3 | 90 | 181,752,226 | 79,609,020 | 56.2% |
| standard-default | 4 | 90 | 213,141,150 | 64,751,260 | 69.6% |
| standard-default | 5 | 90 | 196,321,598 | 93,297,044 | 52.5% |
| standard-default | 6 | 90 | 165,110,035 | 72,683,793 | 56.0% |
| standard-default | 7 | 90 | 251,271,324 | 98,666,911 | 60.7% |
| standard-default | 8 | 90 | 207,396,712 | 112,257,744 | 45.9% |
| standard-default | 9 | 90 | 231,021,495 | 85,023,978 | 63.2% |
| standard-default | 10 | 90 | 176,774,110 | 76,125,355 | 56.9% |
| standard-largest | 1 | 180 | 1,245,162,426 | 445,683,563 | 64.2% |
| standard-largest | 2 | 180 | 1,408,093,825 | 531,974,890 | 62.2% |
