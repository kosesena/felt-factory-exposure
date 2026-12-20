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

    def domains(self, installed):
        """Leave scanned versions eligible to stay put, even after a yank."""
        current = {}
        domains = {}
        for p, version in installed.items():
            i = bisect_left(self.versions[p], version)
            present = 1 << i
            candidates = self.available[p] & -(present << 1)
            for q, needs_q in self.needs[p].items():
                if q not in installed:
                    candidates &= ~needs_q
            current[p] = present
            domains[p] = present | candidates
        return current, domains


def find_set(graph, current, domains, root, targets, remaining, paid, order):
    """Find a legal extension, leaving the input plan and domains untouched.

    A committed package disappears from the domains. Its restrictions on
    every possible future upgrade have already been intersected into them.
    Unassigned packages may stay installed unless their current bit is gone.
    """
    targets &= domains.get(root, 0)
    if not remaining:
        targets &= paid.get(root, 0)
    if not targets:
        return None
    start = domains.copy()
    start[root] = targets
    # Reuse impossibility proofs across deployments in this request only.
    # Order and criticality affect preferences, never feasibility.
    signature = (remaining, tuple(
        (p, current[p], options, paid.get(p, 0) & options)
        for p, options in start.items()
    ))
    if signature in graph.impossible:
        return None
    failed = set()

    def visit(options, forced, budget):
        # Each newly forced package needs a distinct slot unless at least
        # one already paid target is still in its domain.
        required = sum(not (options[p] & paid.get(p, 0)) for p in forced)
        if required > budget:
            return None
        key = (budget, tuple(options.items()))
        if key in failed:
            return None

        def choices(p):
            values = options[p]
            free = values & paid.get(p, 0)
            return free if free and required == budget else values

        p = min(forced, key=lambda q: (choices(q).bit_count(), q))
        free = paid.get(p, 0)
        others = forced - {p}
        for i in order(p, choices(p), free):
            narrowed = options.copy()
            del narrowed[p]
            pending = others.copy()
            # Each link already includes the reverse requirement. Missing
            # dependencies were filtered before search. Missing owners and
            # previously assigned neighbours need no further work here.
            for q, allowed in graph.links[p][i].items():
                if q not in narrowed:
                    continue
                keep = narrowed[q] & allowed
                if not keep:
                    break
                narrowed[q] = keep
                if not keep & current[q]:
                    pending.add(q)
            else:
                if not pending:
                    return {p: i}, narrowed
                cost = 0 if free & (1 << i) else 1
                result = visit(narrowed, pending, budget - cost)
                if result is not None:
                    assignments, rest = result
                    assignments[p] = i
                    return assignments, rest
        # Bound retained proofs, never the search itself.
        if len(failed) < 8192:
            failed.add(key)
        return None

    result = visit(start, {root}, remaining)
    if result is None:
        graph.impossible.add(signature)
    return result
