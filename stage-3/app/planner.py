"""Deterministic maintenance planning from a single snapshot of the fleet."""

from bisect import bisect_left
from collections import defaultdict
from itertools import accumulate

from .solver import Graph, find_set, indices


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


def _savings(items, index, installed, targets, horizon, criticality):
    """Loss avoided until the next regular window, holding exploit flags fixed."""
    costs, masks, details = index
    before = costs[installed] * horizon
    penalties = None
    # Only continuing exposures can be overdue in a seven-day horizon.
    # Newly opened ones cannot cross their first deadline that soon.
    for aid, days_left in items:
        late = horizon - max(0, days_left)
        if late <= 0:
            continue
        weight, spans = details[aid]
        extra = 4 * weight * late
        before += extra
        if penalties is None:
            penalties = [0] * (len(costs) + 1)
        for lo, hi in spans:
            penalties[lo] += extra
            penalties[hi] -= extra
    if penalties is not None:
        penalties = list(accumulate(penalties))

    fixes = 0
    closing = []
    benefits = {}
    old = masks[installed]
    for i in indices(targets):
        after = costs[i] * horizon + (penalties[i] if penalties else 0)
        benefits[i] = (before - after) * criticality
        if old & ~masks[i]:
            fixes |= 1 << i
            closing.append(i)
    return fixes, closing, benefits


def plan_upgrades(day, slots, deployments, releases, advisories, exposures):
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

    opened = defaultdict(lambda: defaultdict(list))
    for exposure in exposures:
        did = exposure["deployment_id"]
        if did in horizons:
            aid = exposure["advisory_id"]
            p = advisories[aid]["package"]
            opened[did][p].append((aid, exposure["fix_by"] + 1 - day))
    if not opened:
        return []

    published = defaultdict(list)
    for aid, advisory in advisories.items():
        published[advisory["package"]].append((aid, advisory))
    versions = {p: [r[0] for r in history] for p, history in releases.items()}
    risk = {p: _index(day, keys, published[p]) for p, keys in versions.items()}
    graph = Graph(day, releases, versions, {p: r[1] for p, r in risk.items()})
    current, domains, gains = {}, {}, {}
    pooled = {p: [0] * len(keys) for p, keys in versions.items() if p[0] != "plain"}
    candidates = []
    repeated = {}

    # Score every distinct fixing target, including the second choices
    # of deployments that could share one slot. The solver checks actual
    # feasibility, including the cost of the required companion upgrades.
    for did, packages in opened.items():
        deployment = deployments[did]
        old, options = graph.domains(deployment["packages"])
        current[did], domains[did] = old, options
        for p, items in packages.items():
            targets = options[p] ^ old[p]
            if not targets:
                continue
            horizon = horizons[did]
            criticality = deployment["criticality"]
            # A large version history may be identical across the fleet.
            # Only deadlines crossed in this window affect the score.
            cache_key = (p, old[p], targets, horizon, criticality, tuple(
                (aid, max(0, left)) for aid, left in items if left < horizon
            ))
            if cache_key not in repeated:
                repeated[cache_key] = _savings(
                    items, risk[p], old[p].bit_length() - 1, targets,
                    horizon, criticality
                )
            fixes, closing, benefit = repeated[cache_key]
            gains[did, p] = benefit
            if not fixes:
                continue
            if p in pooled:
                totals = pooled[p]
                for i in closing:
                    if benefit[i] > 0:
                        totals[i] += benefit[i]
            candidates.append((did, p, fixes, closing))

    preferred = {}

    def priority(item):
        did, p, _, closing = item
        benefit = gains[did, p]
        # Closing indices are newest first, so equal scores prefer newer.
        best = max(closing, key=benefit.__getitem__)
        score = benefit[best]
        if p in pooled and score > 0:
            totals = pooled[p]
            best = max((i for i in closing if benefit[i] > 0),
                       key=lambda i: (totals[i], benefit[i]))
            score = totals[best]
        preferred[did, p] = best
        return -score, -benefit[best], did, p

    paid = {}
    remaining = slots
    upgrades = []

    def attempt(did, root, fixes, mandatory):
        nonlocal remaining
        if root not in domains[did]:
            return False
        scale = horizons[did] * deployments[did]["criticality"]

        def gain(p, i):
            benefits = gains.get((did, p))
            # A companion package with no current exposure may acquire one.
            return benefits[i] if benefits is not None else -scale * risk[p][0][i]

        def order(p, bits, free):
            if not bits & (bits - 1):
                yield bits.bit_length() - 1
                return

            def rank(i):
                own = gain(p, i)
                shared = pooled[p][i] if p in pooled and own > 0 else own
                already_paid = bool(free & (1 << i))
                return (already_paid and (own > 0 or p != root), shared, own, i)

            # Try profitable paid targets and the precomputed favourite
            # before sorting the remaining alternatives.
            if p == root:
                for i in sorted(indices(bits & free), key=rank, reverse=True):
                    if gain(p, i) > 0:
                        yield i
                        bits ^= 1 << i
                first = preferred[did, p]
                if bits & (1 << first):
                    yield first
                    bits ^= 1 << first
            yield from sorted(indices(bits), key=rank, reverse=True)

        result = find_set(graph, current[did], domains[did], root, fixes,
                          remaining, paid, order)
        if result is None:
            return False
        assignments, rest = result
        if not mandatory and sum(gain(p, i) for p, i in assignments.items()) <= 0:
            return True

        domains[did] = rest
        for p, i in sorted(assignments.items()):
            bit = 1 << i
            if not paid.get(p, 0) & bit:
                remaining -= 1
            if p[0] != "plain":
                paid[p] = paid.get(p, 0) | bit
            upgrades.append((did, p, versions[p][i]))
        return False

    # A failed feasibility search cannot become feasible later. A later
    # extension plus the intervening upgrades of that same deployment would
    # have been a valid set now, within today's remaining slot budget.
    # Revisit deferred sets whose total benefit was zero or negative.
    deferred = []
    for did, p, fixes, _ in sorted(candidates, key=priority):
        candidate = did, p, fixes
        if attempt(*candidate, mandatory=False):
            deferred.append(candidate)
    for candidate in deferred:
        if not remaining:
            break
        attempt(*candidate, mandatory=True)
    return upgrades
