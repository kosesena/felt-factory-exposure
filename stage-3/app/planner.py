"""Deterministic maintenance planning from a single snapshot of the fleet."""

from bisect import bisect_left
from collections import defaultdict
from itertools import accumulate
from math import lcm

from .solver import Graph, find_set, indices

UNITS = lcm(*range(1, 31))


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
    paid = {}
    remaining = slots
    upgrades = []

    def choose(did, root, fixes):
        """Compare the preferred fix with feasible lower-cost alternatives."""
        if root not in domains[did]:
            return None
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

        budget = remaining
        best = None
        # Every cheaper proposal must cost at least one less slot. Each
        # search is exhaustive for feasibility at that budget. A positive
        # zero-cost fix takes priority over spending another shared slot.
        floor = 0 if paid.get(root, 0) & fixes else 1
        while budget >= floor:
            result = find_set(graph, current[did], domains[did], root, fixes,
                              budget, paid, order)
            if result is None:
                break
            assignments, rest = result
            used = sum(not (paid.get(p, 0) & (1 << i))
                       for p, i in assignments.items())
            net = sum(gain(p, i) for p, i in assignments.items())
            projected = net
            i = assignments[root]
            if root in pooled and gain(root, i) > 0 and net > 0:
                projected += pooled[root][i] - gain(root, i)
            # Exact comparison with a common denominator for 1..30 slots.
            rate = projected * UNITS // used if used and projected > 0 else projected * UNITS
            priority = (used == 0 and net > 0, rate, net, -used)
            if best is None or priority > best[0]:
                best = priority, assignments, rest
            budget = used - 1
        return best

    # Check each deployment's best target before sorting the queue. If
    # today's highest-ranked release requires another package, the score
    # includes the cost and benefit of the entire compatible set.
    queue = []
    for did, p, fixes, closing in candidates:
        benefit = gains[did, p]
        best = max(closing, key=benefit.__getitem__)
        if p in pooled and benefit[best] > 0:
            totals = pooled[p]
            best = max((i for i in closing if benefit[i] > 0),
                       key=lambda i: (totals[i], benefit[i]))
        preferred[did, p] = best
        proposal = choose(did, p, fixes)
        if proposal is not None:
            (_, rate, net, _), _, _ = proposal
            queue.append((-rate, -net, did, p, fixes, domains[did], proposal))

    def commit(did, proposal):
        nonlocal remaining
        _, assignments, rest = proposal
        domains[did] = rest
        for p, i in sorted(assignments.items()):
            bit = 1 << i
            if not paid.get(p, 0) & bit:
                remaining -= 1
            if p[0] != "plain":
                paid[p] = paid.get(p, 0) | bit
            upgrades.append((did, p, versions[p][i]))

    # Constraints on a deployment can only tighten. A previously
    # impossible addition cannot become affordable by sharing, since the
    # intervening plan pays at least the slots that sharing would save.
    # Reprice feasible choices when the deployment or shared costs change.
    deferred = []
    queue.sort(key=lambda row: row[:4])
    for _, _, did, p, fixes, original, proposal in queue:
        if not remaining and not (fixes & paid.get(p, 0)):
            continue
        if (domains[did] is not original or len(proposal[1]) > remaining
                or (p[0] != "plain" and paid)):
            proposal = choose(did, p, fixes)
        if proposal is None:
            continue
        if proposal[0][2] > 0:
            commit(did, proposal)
        else:
            deferred.append((did, p, fixes))
    for candidate in deferred:
        if not remaining:
            break
        proposal = choose(*candidate)
        if proposal is not None:
            commit(candidate[0], proposal)
    return upgrades
