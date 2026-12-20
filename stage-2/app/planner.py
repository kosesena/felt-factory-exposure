"""Deterministic maintenance planning from a single snapshot of the fleet."""

from bisect import bisect_left
from collections import defaultdict
from itertools import accumulate


def _spans(versions, ranges):
    """Union the half-open ranges in release-index space, counting overlaps once."""
    spans = []
    for start, end in ranges:
        lo = bisect_left(versions, start) if start is not None else 0
        hi = bisect_left(versions, end) if end is not None else len(versions)
        if lo < hi:
            spans.append((lo, hi))
    merged = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    return merged


def _index(day, versions, published):
    """Share per-release costs and exposure sets across all deployments."""
    changes = [0] * (len(versions) + 1)
    toggles = [0] * len(changes)
    details = {}
    for i, (aid, advisory) in enumerate(published):
        weight = advisory["severity"]
        exploited = advisory["exploited_day"]
        if exploited is not None and exploited <= day:
            weight *= 10
        spans = _spans(versions, advisory["ranges"])
        details[aid] = weight, spans
        for lo, hi in spans:
            changes[lo] += weight
            changes[hi] -= weight
            toggles[lo] ^= 1 << i
            toggles[hi] ^= 1 << i

    active = 0
    masks = []
    for change in toggles[:-1]:
        active ^= change
        masks.append(active)
    return list(accumulate(changes[:-1])), masks, details


def _best_target(current, horizon, open_items, available, costs, masks, details):
    """Minimize remaining loss up to (but excluding) the next window.

    Hold known exploit flags constant. A newly opened exposure cannot be
    overdue in these seven days. A continuing one retains its original
    deadline, so only those deadlines need deployment-specific corrections.
    """
    penalties = None
    before = costs[current] * horizon
    # If the newest release is clean, every overdue penalty disappears.
    clean = available[-1] and not masks[-1]
    for aid, days_left in open_items:
        late_days = horizon - max(0, days_left)
        if late_days <= 0:
            continue
        weight, spans = details[aid]
        extra = 4 * weight * late_days
        before += extra
        if clean:
            continue
        if penalties is None:
            penalties = [0] * (len(costs) + 1)
        for lo, hi in spans:
            penalties[lo] += extra
            penalties[hi] -= extra

    if clean:
        return before, len(costs) - 1

    # Sweep the difference array backwards. A candidate must drop at
    # least one open advisory, even if it also introduces another one.
    best = None
    penalty = 0
    for target in range(len(costs) - 1, current, -1):
        if penalties is not None:
            penalty -= penalties[target + 1]
        if available[target] and masks[current] & ~masks[target]:
            after = costs[target] * horizon + penalty
            if best is None or after < best[0]:
                best = after, target
                if after == 0:
                    break
    if best is None:
        return None
    return before - best[0], best[1]


def plan_upgrades(day, slots, deployments, releases, advisories, exposures):
    """Return at most one fixing upgrade per eligible deployment and package."""
    if not slots or not exposures:
        return []

    weekday = day % 7
    horizons = {}
    for did, deployment in deployments.items():
        windows = deployment["windows"]
        if weekday in windows and not any(
            start <= day <= end for start, end in deployment["frozen"]
        ):
            horizons[did] = min((w - weekday) % 7 or 7 for w in windows)

    grouped = defaultdict(lambda: defaultdict(list))
    for exposure in exposures:
        did = exposure["deployment_id"]
        if did in horizons:
            aid = exposure["advisory_id"]
            package = advisories[aid]["package"]
            # fix_by itself still has ordinary weight.
            grouped[package][did].append((aid, exposure["fix_by"] + 1 - day))

    published = defaultdict(list)
    for aid, advisory in advisories.items():
        published[advisory["package"]].append((aid, advisory))

    # One group per slot. Each deployment nominates its best fixing target
    # once per package, so no two slots compete for the same installation.
    groups = defaultdict(list)
    for package, affected in grouped.items():
        # A scan can report a yanked version. Keep its position in the
        # advisory index even though it must never be chosen as a target.
        versions = []
        available = []
        for version, released, yanked in releases.get(package, ()):
            if released <= day:
                versions.append(version)
                available.append(not yanked)
        if len(versions) < 2:
            continue
        index = _index(day, versions, published[package])
        for did, items in affected.items():
            deployment = deployments[did]
            current = bisect_left(versions, deployment["packages"][package])
            if current >= len(versions) - 1:
                continue
            result = _best_target(current, horizons[did], items, available, *index)
            if result is not None:
                benefit, target = result
                owner = did if package[0] == "plain" else None
                groups[package, target, owner].append(
                    (did, benefit * deployment["criticality"], versions[target])
                )

    # Rank the aggregate loss avoided by a slot. Include nonpositive
    # candidates to satisfy rule 4 even if no profitable fixes remain.
    choices = []
    for (package, target, _), members in groups.items():
        members.sort()
        total = sum(benefit for _, benefit, _ in members)
        choices.append((-total, members[0][0], package, target, members))
    choices.sort()
    return [
        (did, package, version)
        for _, _, package, _, members in choices[:slots]
        for did, _, version in members
    ]
