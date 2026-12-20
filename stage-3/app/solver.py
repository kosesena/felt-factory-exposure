"""Finite-domain search for compatible upgrades within one deployment.

A bit represents an index in a package's complete ordered release history.
An unchanged package may keep an already-broken requirement to another
unchanged package. Assigning a *new* version enforces both directions.
"""

from bisect import bisect_left
from collections import defaultdict


def indices(bits):
    """Yield the newest remaining version first, without expanding a range."""
    while bits:
        i = bits.bit_length() - 1
        yield i
        bits ^= 1 << i


class Graph:
    def __init__(self, day, releases, versions, active):
        self.versions = versions
        self.links = {p: [{} for _ in vs] for p, vs in versions.items()}
        self.needs = defaultdict(dict)
        self.available = {}
        self.impossible = set()
        self.partitions = {}
        # Each incoming range contributes two events. Sweep the destination
        # versions once per pair, instead of comparing every pair of releases.
        reverse = defaultdict(lambda: defaultdict(int))
        for p, history in releases.items():
            for i, (_, _, _, requirements) in enumerate(history):
                bit = 1 << i
                for q, start, end in requirements:
                    self.needs[p][q] = self.needs[p].get(q, 0) | bit
                    if q not in versions:
                        continue
                    vs = versions[q]
                    lo = 0 if start is None else bisect_left(vs, start)
                    hi = len(vs) if end is None else bisect_left(vs, end)
                    if lo == 0 and hi == len(vs):
                        continue
                    self.links[p][i][q] = (1 << hi) - (1 << lo)
                    events = reverse[q, p]
                    # Initially deny this owner version, then allow it
                    # between the two endpoints. Empty intervals stay denied.
                    events[0] ^= bit
                    events[lo] ^= bit
                    events[hi] ^= bit

        for (q, p), events in reverse.items():
            all_owners = (1 << len(versions[p])) - 1
            denied = 0
            for j, links in enumerate(self.links[q]):
                denied ^= events.get(j, 0)
                if denied:
                    links[p] = links.get(p, all_owners) & ~denied

        # For each directed edge, index just the versions which constrain
        # the neighbour. Any other version supports its entire domain.
        self.edges = {}
        for p, links in self.links.items():
            edges = defaultdict(int)
            for i, neighbours in enumerate(links):
                for q in neighbours:
                    edges[q] |= 1 << i
            self.edges[p] = dict(edges)

        for p, history in releases.items():
            # Keep the newest interchangeable target. These releases have
            # identical incoming/outgoing restrictions, presence requirements
            # and advisories. Substitution never makes a slot less shareable.
            seen = set()
            available = 0
            for i in reversed(range(len(history))):
                _, released, yanked, requires = history[i]
                if yanked or released > day:
                    continue
                signature = (active[p][i], tuple(sorted(self.links[p][i].items())),
                             tuple(sorted(q for q, _, _ in requires)))
                if signature not in seen:
                    seen.add(signature)
                    available |= 1 << i
            self.available[p] = available

        # Pack all release positions into one integer, with one contiguous
        # slice per package. A version forbids values at either end of a
        # dependency. Compute all its forbidden neighbours in one operation.
        self.offset = {}
        self.owner = []
        self.full = {}
        self.below = {}
        for p, keys in versions.items():
            self.offset[p] = len(self.owner)
            self.below[p] = (1 << len(self.owner)) - 1
            self.full[p] = (1 << len(keys)) - 1
            self.owner.extend([p] * len(keys))
        self.forbidden = {}
        self.common = {}
        for p, links in self.links.items():
            masks = []
            for neighbours in links:
                denied = 0
                for q, allowed in neighbours.items():
                    denied |= (self.full[q] ^ allowed) << self.offset[q]
                masks.append(denied)
            self.forbidden[p] = masks
            self.common[p] = {1 << i: mask for i, mask in enumerate(masks)}

    def components(self, current):
        """Partition the scan by version constraints after presence checks.

        The same package names can have different installed versions.
        Use every release's links here so the partition remains valid as
        upgrades are selected. Presence-only dependencies are already
        accounted for by domains() and installations cannot be added.
        """
        names = tuple(current)
        if names in self.partitions:
            return self.partitions[names]

        neighbours = {p: set() for p in names}
        for p in names:
            for q in self.edges[p]:
                if q in neighbours:
                    neighbours[p].add(q)
                    neighbours[q].add(p)

        groups = {}
        for root in names:
            if root in groups:
                continue
            members = {root}
            stack = [root]
            while stack:
                p = stack.pop()
                for q in neighbours[p]:
                    if q not in members:
                        members.add(q)
                        stack.append(q)
            group = tuple(sorted(members))
            for p in group:
                groups[p] = group
        self.partitions[names] = groups
        return groups

    def domains(self, installed):
        """Leave scanned versions eligible to stay put, even after a yank."""
        current = {}
        domains = {}
        for p, version in sorted(installed.items()):
            i = bisect_left(self.versions[p], version)
            present = 1 << i
            candidates = self.available[p] & -(present << 1)
            for q, needs_q in self.needs[p].items():
                if q not in installed:
                    candidates &= ~needs_q
            current[p] = present
            domains[p] = present | candidates
        return current, domains


def _consistent(graph, current, options, changed=None):
    """Enforce arc consistency with the same support rules for all packages.

    A value can be removed only when *every* possible source version
    forbids it. Cache that intersection across deployments, then intersect
    with the local choices and exempt pairs of unchanged versions.
    """
    queue = list(options) if changed is None else changed
    if not queue:
        return True
    queued = set(queue)
    live = installed = 0
    offsets = graph.offset
    for p, values in options.items():
        live |= values << offsets[p]
        installed |= current[p] << offsets[p]

    while queue:
        p = queue.pop()
        queued.remove(p)
        values = options[p]
        cache = graph.common[p]
        denied = cache.get(values)
        if denied is None:
            masks = graph.forbidden[p]
            denied = masks[values.bit_length() - 1]
            rest = values & (values - 1)
            # Start at both ends. Monotone ranges often reach their full
            # union immediately. Always account for remaining versions.
            denied &= masks[(values ^ rest).bit_length() - 1]
            rest &= (1 << (values.bit_length() - 1)) - 1
            while rest and denied:
                i = rest.bit_length() - 1
                denied &= masks[i]
                rest ^= 1 << i
            if len(cache) < 4096:
                cache[values] = denied
        removed = denied & live
        if values & current[p]:
            removed &= ~installed
        live ^= removed
        while removed:
            q = graph.owner[removed.bit_length() - 1]
            removed &= graph.below[q]
            keep = (live >> offsets[q]) & graph.full[q]
            if not keep:
                return False
            options[q] = keep
            if q not in queued:
                queued.add(q)
                queue.append(q)
    return True


def _components(graph, options, forced):
    """After propagation, singletons cannot couple two unresolved choices."""
    unseen = {p for p, bits in options.items() if bits.bit_count() > 1}
    groups = []
    for seed in sorted(forced):
        if seed not in unseen:
            continue
        unseen.remove(seed)
        group = {seed}
        stack = [seed]
        while stack:
            p = stack.pop()
            for q, restricted in graph.edges[p].items():
                if q in unseen and options[p] & restricted:
                    unseen.remove(q)
                    group.add(q)
                    stack.append(q)
        groups.append({p: options[p] for p in sorted(group)})
    return groups


def _restrict(graph, options, p, i, changed=None):
    """Commit one choice. Reverse requirements are already in the links."""
    del options[p]
    for q, allowed in graph.links[p][i].items():
        if q in options and options[q] & ~allowed:
            options[q] &= allowed
            if not options[q]:
                return False
            if changed is not None:
                changed.append(q)
    return True


def _direct_fit(graph, current, domains, root, targets, remaining, paid):
    """Necessary slot bound, without copying or propagating the deployment.

    Each link combines both directions of one package pair. A direct
    neighbour needs a distinct additional slot only if neither its scan
    nor any paid target in its remaining domain can satisfy the link.
    Assigned neighbours have already restricted the root's domain.
    """
    free = paid.get(root, 0)
    for i in indices(targets):
        spare = remaining - (0 if free & (1 << i) else 1)
        if spare < 0:
            continue
        for q, allowed in graph.links[root][i].items():
            if q not in domains:
                continue
            compatible = domains[q] & allowed
            if not compatible:
                break
            if not compatible & (current[q] | paid.get(q, 0)):
                spare -= 1
                if spare < 0:
                    break
        else:
            return True
    return False


def _extra_slots(graph, current, options, pending, paid):
    """Lower bound for optional neighbours alone, or None if impossible."""
    optional = {q for q, bits in options.items() if bits & current[q]}
    if not optional:
        return 0

    layers = {}
    demand = 0
    occupied = {}
    distinct = 0
    for p in sorted(pending):
        # Count p only if *every* choice disallows staying put on at
        # least one optional neighbour. The neighbour can vary by choice.
        support = {}
        choices = options[p]
        while choices:
            i = choices.bit_length() - 1
            choices ^= 1 << i
            needs_move = False
            for q, allowed in graph.links[p][i].items():
                if q in optional and not allowed & current[q]:
                    needs_move = True
                    support[q] = support.get(q, 0) | (allowed & options[q])
            if not needs_move:
                break
        else:
            # A solution must serve each such p on at least one q.
            # Merge p's alternatives so each q version counts p once.
            # Layer k holds the versions serving at least k+1 packages.
            demand += 1
            # Greedily pack demands with disjoint (package, version)
            # support. One slot cannot satisfy two of these demands.
            # Skip any demand with even one potentially free option.
            if all(not mask & (paid.get(q, 0) | occupied.get(q, 0))
                   for q, mask in support.items()):
                distinct += 1
                for q, mask in support.items():
                    occupied[q] = occupied.get(q, 0) | mask

            for q, mask in support.items():
                counts = layers.setdefault(q, [])
                for k, seen in enumerate(counts):
                    counts[k] = seen | mask
                    mask &= seen
                    if not mask:
                        break
                if mask:
                    counts.append(mask)

            # Each q ends at one version. Summing the independent maxima
            # overestimates what can be served, even with free upgrades.
            # A shortfall for any prefix rules out the whole assignment.
            if demand > sum(map(len, layers.values())):
                return None

    if demand == distinct:
        return distinct

    # Credit each neighbour's best already-paid version. Spending one
    # slot on it can raise that capacity only by the difference between
    # its best unrestricted and free versions. Using the largest gains
    # first is optimistic because several hubs may cover the same demand.
    gains = []
    for q, counts in layers.items():
        free = paid.get(q, 0)
        capacity = len(counts)
        while capacity and not counts[capacity - 1] & free:
            capacity -= 1
        demand -= capacity
        gains.append(len(counts) - capacity)
    if demand <= 0:
        return distinct
    for slots, gain in enumerate(sorted(gains, reverse=True), 1):
        demand -= gain
        if demand <= 0:
            return max(distinct, slots)
    return None


def find_set(graph, current, domains, root, targets, remaining, paid, order):
    """Return a compatible extension, remaining domains and a slot lower bound."""
    targets &= domains.get(root, 0)
    if not remaining:
        targets &= paid.get(root, 0)
    if not targets:
        return None
    # Reject only if every fixing version fails. Leave target ordering,
    # scoring and the full search unchanged for any surviving request.
    if remaining < len(domains) and not _direct_fit(
        graph, current, domains, root, targets, remaining, paid
    ):
        return None

    def cost(p, i):
        return 0 if paid.get(p, 0) & (1 << i) else 1

    def minimum(options):
        return sum(not (bits & (current[p] | paid.get(p, 0)))
                   for p, bits in options.items())

    def too_costly(options, forced, spare):
        """Count disjoint demands not included in the simple slot bound.

        A forced upgrade can require one of several other packages to
        move, without forcing any individual one. For each source, take
        the minimum number of neighbours that must leave their current
        or already-paid versions, over all choices of the source. Exclude
        the union of these neighbours from subsequent counts so even a
        dependency shared by many clients is never counted twice.
        """
        free = {p: choices for p, bits in options.items()
                if (choices := bits & (current[p] | paid.get(p, 0)))}
        for p in sorted(forced):
            values = options[p]
            if values.bit_count() == 1:
                # Propagation already applied this value's constraints.
                continue
            affected = set()
            guaranteed = len(free)
            for i in indices(values):
                needed = 0
                for q, allowed in graph.links[p][i].items():
                    if q in free and not (free[q] & allowed):
                        needed += 1
                        affected.add(q)
                if not needed:
                    guaranteed = 0
                    break
                guaranteed = min(guaranteed, needed)
            if guaranteed:
                spare -= guaranteed
                if spare < 0:
                    return True
                for q in affected:
                    del free[q]
        return False

    def spend(solution):
        return sum(cost(p, i) for p, i in solution.items())

    def excluded(solution):
        # Every chosen version has to be compatible with the final scan.
        # Combine the restrictions once, including reverse dependencies.
        denied = 0
        for p, i in solution.items():
            denied |= graph.forbidden[p][i]
        return denied

    def independent(groups, budget):
        # Different groups can share no package and hence no slot on this
        # deployment. Reserve the lower bounds of all later groups. Minimize
        # each earlier group's consumption before committing its result.
        lower = [minimum(group) for group in groups]
        reserved = sum(lower)
        combined = {}
        for group, bound in zip(groups, lower):
            reserved -= bound
            cap = budget - reserved
            if cap < bound:
                return None
            solution = visit(group, cap, propagated=True)
            if solution is None:
                return None
            used = spend(solution)
            while used > bound:
                smaller = visit(group, used - 1, propagated=True)
                if smaller is None:
                    break
                solution = smaller
                used = spend(smaller)
            combined.update(solution)
            budget -= used
        return combined

    initial_extra = 0

    def visit(options, budget, propagated=False, changed=None):
        nonlocal initial_extra
        if budget < 0 or minimum(options) > budget:
            return None
        if not propagated:
            # Both the initial and branched domains are private copies.
            # A parent at fixed point needs only changed neighbours queued.
            if not _consistent(graph, current, options, changed):
                return None
        forced = {p for p, bits in options.items() if not bits & current[p]}
        if not forced:
            return {}
        lower = minimum(options)
        if lower > budget:
            return None

        # Cache failures across deployments only for identical domains,
        # installed versions, marginal costs and remaining capacity.
        key = (budget, tuple((p, current[p], bits, paid.get(p, 0) & bits)
                             for p, bits in options.items()))
        if key in graph.impossible:
            return None

        fixed = {p: options[p].bit_length() - 1 for p in forced
                 if options[p].bit_count() == 1}
        pending = forced.difference(fixed)
        if not pending:
            return fixed

        # Only use the extra lower bound to prove infeasibility. It does
        # not identify which member of a disjunction needs a paid slot.
        if budget < len(options) and too_costly(options, pending, budget - lower):
            return None

        # A compatible first choice for every forced package is already
        # a complete witness. Check it in one pass before branching.
        witness = fixed.copy()
        for p in sorted(pending):
            bits = options[p]
            if lower == budget and bits & paid.get(p, 0):
                bits &= paid[p]
            witness[p] = next(iter(order(p, bits, paid.get(p, 0))))
        if spend(witness) <= budget:
            denied = excluded(witness)
            for q in options:
                value = 1 << witness[q] if q in witness else current[q]
                if denied & (value << graph.offset[q]):
                    break
            else:
                return witness

        if len(pending) > 1:
            extra = _extra_slots(graph, current, options, pending, paid)
            if extra is None or lower + extra > budget:
                return None
            # Only the initial domains give a bound valid for every
            # branch. Keep the existing witness and branch order intact.
            if options is start:
                initial_extra = extra

        groups = _components(graph, options, pending) if len(pending) > 1 else []
        if len(groups) > 1:
            result = independent(groups, budget - spend(fixed))
            if result is not None:
                result.update(fixed)
                return result
        else:
            def choices(p):
                values = options[p]
                free = values & paid.get(p, 0)
                return free if free and lower == budget else values

            # Singletons already propagated their constraints. Choose the
            # most restricted remaining package, preferring a busy junction.
            p = min(pending, key=lambda q: (
                choices(q).bit_count(), -len(graph.edges[q]), q
            ))
            for i in order(p, choices(p), paid.get(p, 0)):
                narrowed = options.copy()
                changed = []
                if not _restrict(graph, narrowed, p, i, changed):
                    continue
                result = visit(narrowed, budget - cost(p, i), changed=changed)
                if result is not None:
                    result[p] = i
                    return result
        # This bounds memory only. No feasible branch is discarded.
        if len(graph.impossible) < 8192:
            graph.impossible.add(key)
        return None

    # Common case: the preferred target is legal on its own. If a
    # companion must move, propagate all root alternatives together before
    # branching so a common contradiction rejects them in one pass.
    free = paid.get(root, 0)
    first = next(iter(order(root, targets, free)))
    rest = domains.copy()
    if _restrict(graph, rest, root, first) and all(
        rest[q] & current[q] for q in graph.links[root][first] if q in rest
    ):
        return {root: first}, rest, (0 if free & targets else 1)

    start = domains.copy()
    start[root] = targets
    result = visit(start, remaining)
    if result is None:
        return None
    # Commit only the constraints due to actual upgrades. In particular,
    # preserve other valid options for future additions to this deployment.
    denied = excluded(result)
    rest = {}
    for p, values in domains.items():
        if p in result:
            continue
        rest[p] = values & ~(denied >> graph.offset[p])
        if not rest[p] & current[p]:
            raise AssertionError("inconsistent assignment")
    # The initial propagation only removed unsupported versions. Search
    # branches operated on copies, so this lower bound applies to every
    # solution for the original targets, including cheaper alternatives.
    return result, rest, minimum(start) + initial_extra
