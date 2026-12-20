"""Deterministic maintenance planning from a single snapshot of the fleet."""

from bisect import bisect_left
from collections import defaultdict
from heapq import heapify, heappop, heappush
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
        details[aid] = weight, spans, 1 << i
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
    adjustments = None
    required = masks[installed]
    # Only continuing exposures can be overdue in a seven-day horizon.
    # Newly opened ones cannot cross their first deadline that soon.
    for aid, days_left, covered in items:
        if not covered and days_left >= horizon:
            continue
        weight, spans, bit = details[aid]
        if covered:
            required &= ~bit
        # The index charges one base weight per day. Remove covered days
        # and charge the overdue multiplier only on uncovered late days.
        # A continuing exposure gets the same correction after the move.
        late = max(0, horizon - max(covered, days_left))
        extra = weight * (4 * late - covered)
        if not extra:
            continue
        before += extra
        if adjustments is None:
            adjustments = [0] * (len(costs) + 1)
        for lo, hi in spans:
            adjustments[lo] += extra
            adjustments[hi] -= extra
    if adjustments is not None:
        adjustments = list(accumulate(adjustments))

    fixes = 0
    closing = []
    benefits = {}
    for i in indices(targets):
        after = costs[i] * horizon + (adjustments[i] if adjustments else 0)
        benefits[i] = (before - after) * criticality
        if required & ~masks[i]:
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
            # Every acceptance starts on its request day, so coverage
            # from this snapshot forward is a single inclusive prefix.
            covered = 0
            for start, until in exposure.get("accepted", ()):
                if start <= day <= until:
                    covered = max(covered, until - day + 1)
            if covered:
                covered = min(covered, horizons[did])
            opened[did][p].append((aid, exposure["fix_by"] + 1 - day, covered))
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
    groups = {}
    scores = {}

    # Score every distinct fixing target, including the second choices
    # of deployments that could share one slot. The solver checks actual
    # feasibility, including the cost of the required companion upgrades.
    for did, packages in opened.items():
        deployment = deployments[did]
        old, options = graph.domains(deployment["packages"])
        current[did], domains[did] = old, options
        groups[did] = graph.components(old)
        horizon = horizons[did]
        criticality = deployment["criticality"]
        for p, items in packages.items():
            targets = options[p] ^ old[p]
            if not targets:
                continue
            # A large version history may be identical across the fleet.
            # Coverage changes both the score and which targets count
            # as fixes, even if the deadline lies beyond this window.
            cache_key = (p, old[p], targets, horizon, criticality, tuple(
                (aid, max(0, left), covered) for aid, left, covered in items
                if covered or left < horizon
            ))
            if cache_key not in repeated:
                repeated[cache_key] = len(repeated), _savings(
                    items, risk[p], old[p].bit_length() - 1, targets,
                    horizon, criticality
                )
            score_id, (fixes, closing, benefit) = repeated[cache_key]
            scores[did, p] = score_id
            gains[did, p] = benefit
            if not fixes:
                continue
            if p in pooled:
                totals = pooled[p]
                for i in closing:
                    if benefit[i] > 0:
                        totals[i] += benefit[i]
            candidates.append((did, p, fixes, closing, score_id))

    preferred = {}
    paid = {}
    remaining = slots
    upgrades = []

    proposals = {}
    rankings = {}

    def choose(did, root, fixes):
        available = domains[did]
        if root not in available:
            return None
        # Only the root's component can be forced to move. Its remaining
        # domains already include the restrictions of earlier choices.
        options = {p: available[p] for p in groups[did][root] if p in available}
        # A set changes each remaining installation at most once. Larger
        # budgets therefore have the same feasible sets. Include current
        # restrictions and paid targets even when two scans are identical.
        cap = min(remaining, len(options))
        state = tuple((p, current[did][p], bits, paid.get(p, 0) & bits,
                       scores.get((did, p))) for p, bits in options.items())
        key = (root, fixes, cap, horizons[did], deployments[did]["criticality"], state)
        if key in proposals:
            return proposals[key]
        result = evaluate(did, root, fixes, cap, options)
        # Bound the cache, never the solver. Cached domains are immutable
        # by convention: every extension starts from a fresh copy.
        if len(proposals) < 4096:
            proposals[key] = result
        return result

    def evaluate(did, root, fixes, budget, options):
        """Compare the preferred fix with feasible lower-cost alternatives."""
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
            # The same narrowed companion domains recur throughout a
            # chain. Keep preference order local to this plan. Without
            # an open exposure the score is just a positive rescaling
            # of negative release risk, so its order is also reusable.
            if bits:
                key = p, scores.get((did, p)), bits, free & bits, p == root
                ranked = rankings.get(key)
                if ranked is None:
                    ranked = sorted(indices(bits), key=rank, reverse=True)
                    if len(rankings) < 8192:
                        rankings[key] = ranked
                yield from ranked

        best = None
        # Every cheaper proposal must cost at least one less slot. Each
        # search is exhaustive for feasibility at that budget. A positive
        # zero-cost fix takes priority over spending another shared slot.
        floor = 0 if paid.get(root, 0) & fixes else 1
        while budget >= floor:
            result = find_set(graph, current[did], options, root, fixes,
                              budget, paid, order)
            if result is None:
                break
            assignments, rest, lower = result
            floor = max(floor, lower)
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

    # Seed the queue with per-target estimates. Price the complete
    # dependency set lazily, when the request reaches the front, rather
    # than solving for every exposed package before spending the first slot.
    queue = []
    favourites = {}
    for did, p, fixes, closing, score_id in candidates:
        benefit = gains[did, p]
        if score_id not in favourites:
            best = max(closing, key=benefit.__getitem__)
            if p in pooled and benefit[best] > 0:
                totals = pooled[p]
                best = max((i for i in closing if benefit[i] > 0),
                           key=lambda i: (totals[i], benefit[i]))
            favourites[score_id] = best
        best = preferred[did, p] = favourites[score_id]
        own = benefit[best]
        estimate = pooled[p][best] if p in pooled and own > 0 else own
        queue.append((-estimate * UNITS, -own, did, p, fixes, False))
    heapify(queue)

    def commit(did, proposal):
        nonlocal remaining
        _, assignments, rest = proposal
        # The cached result contains just this component. Keep unrelated
        # packages and constraints local to their own deployment, and
        # never mutate either dictionary in a reusable proposal.
        domains[did].update(rest)
        for p, i in sorted(assignments.items()):
            del domains[did][p]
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
    while queue:
        _, _, did, p, fixes, priced = heappop(queue)
        if not remaining and not (fixes & paid.get(p, 0)):
            if not paid:
                break
            continue
        if p not in domains[did]:
            continue
        proposal = choose(did, p, fixes)
        if proposal is None:
            continue
        (free, rate, net, _), _, _ = proposal
        if net <= 0:
            if remaining:
                deferred.append((-net, did, p, fixes))
        elif not priced and not free and queue and (-rate, -net) > queue[0][:2]:
            # Reinsert once at the actual saving per slot. Recheck the
            # proposal on removal against any intervening commitments.
            heappush(queue, (-rate, -net, did, p, fixes, True))
        else:
            commit(did, proposal)
    for _, did, p, fixes in sorted(deferred):
        if not remaining:
            break
        proposal = choose(did, p, fixes)
        if proposal is not None:
            commit(did, proposal)
    return upgrades
