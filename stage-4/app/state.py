"""The fleet model: what runs, what is released and published, what is exposed.

State changes only through apply(event). Events are validated before they are
built, so the same events replayed from the journal give the same state.

A package is the tuple (ecosystem, name). Versions are compared by their keys
(see versions.py) and shown as the request that gave them wrote them.

The past is kept as one append-only list of rows, so that reads can ask how
things stood at the end of an earlier day:
  ["h", deployment, day, criticality, windows, packages, last scan day]
      a deployment's record from that day until its next one;
  ["x", deployment, advisory, opened, closed, fix_by]
      an exposure open at the end of the days opened <= d < closed.
A day is closed when a later one is accepted, and can no longer change. Two
more rows are written then, so that no read has to walk the exposures:
  ["o", deployment, day, open advisories as a hex bit set]
      only when the set differs from the deployment's previous one;
  ["s", day, open, exploited, weight, [[fix_by, count, weight], ...]]
      the fleet's totals, with those that can fall overdue grouped by fix_by.
"""

import json
from bisect import bisect_left, bisect_right
from itertools import accumulate

from app import validate as v
from app.stream import Stream
from app.versions import ECOSYSTEMS, ecosystem_of, parse

RESET_FIELDS = ("teams", "deployments", "feed_token", "scanner_token", "ops_token")
# Parsed past records kept for repeated reads.
_CACHED = 16384


def _dumps(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def fix_days(severity):
    if severity >= 90:
        return 7
    if severity >= 70:
        return 30
    if severity >= 40:
        return 90
    return 180


def inside(key, ranges):
    return any(
        (introduced is None or key >= introduced) and (fixed is None or key < fixed)
        for introduced, fixed in ranges
    )


def _parse_optional(ecosystem, text):
    return None if text is None else parse(ecosystem, text)


def _packages_of(rows):
    return {(e, n): (parse(e, text), text) for e, n, text in rows}


def _package_rows(packages):
    return [[e, n, text] for (e, n), (_, text) in packages.items()]


def upgrade_stage1(data):
    """A stage-1 snapshot in stage-2 shape: every package is plain."""
    return {
        **data,
        "deployments": [
            [*row[:4], [["plain", name, text] for name, text in row[4]], row[5], []]
            for row in data["deployments"]
        ],
        "releases": [
            ["plain", name, text, day, False] for name, text, day in data["releases"]
        ],
        "advisories": [{**item, "ecosystem": "plain"} for item in data["advisories"]],
    }


def upgrade_stage2(data):
    """A stage-2 snapshot in this stage's shape.

    Releases require nothing and there is no history, so the past can be read
    only from the highest day the document records.
    """
    return {
        **data,
        "floor": data["day"],
        "deployments": [[*row, data["day"]] for row in data["deployments"]],
        "releases": [[*row, []] for row in data["releases"]],
    }


class State:
    def __init__(self):
        self.day = 0
        self.floor = 0         # the earliest day that can be read as_of
        self.teams = []
        self.deployments = {}  # see _deployment
        self.order = []        # deployment ids, sorted
        self.tokens = {}       # current token -> caller
        self.current = {}      # caller -> current token
        self.held = set()      # every token any caller holds or has held
        # package -> {key: (text, release day, yanked, requires, parsed requires)}
        self.releases = {}
        self.advisories = {}
        self.by_package = {}   # package -> [advisory id]
        self.exposures = {}    # deployment id -> {advisory id: (opened_day, fix_by)}
        self.plans = {}        # day -> (slots, upgrades)
        # day -> a plan accepted and still being searched. It holds the request
        # and "inputs", the state it was accepted in, to search it again from.
        self.pending = {}
        # History, see the module's rows.
        self.history = Stream()
        self._past_days = {}   # deployment -> days of its earlier records
        self._past_rows = {}
        self._closed = {}      # deployment -> {advisory: [(opened, closed, fix_by)]}
        self._records = {}     # (deployment, index) -> parsed past record
        self._mask_days = {}   # deployment -> days its open set changed
        self._masks = {}       # deployment -> the open sets, as bit sets
        self._total_days = []  # closed days
        self._day_totals = []  # per closed day, see _add_history
        self._changed = set()  # deployments whose open set may have changed
        # Advisory bit positions, in publication order.
        self._advisory_ids = []
        self._advisory_bit = {}
        self._ecosystem_mask = {e: 0 for e in ECOSYSTEMS}
        # Per-deployment caches: there can be 180,000 open exposures, too many
        # to walk on every request.
        self._totals = {}      # deployment id -> see _totals_of
        self._groups = {}      # deployment id -> see _group_of
        self._inputs = {}      # deployment id -> exposure rows for the planner
        self._sorted = {}      # deployment id -> see open_ids
        # JSON text of the large parts of a snapshot, serialized once.
        self._deployment_text = {}
        self._exposure_text = {}
        self._release_text = {}  # (package, key) -> row
        self._plan_text = []

    # -- construction -----------------------------------------------------

    @staticmethod
    def _deployment(team_id, criticality, windows, packages, scanned, freezes, since):
        """packages: {package: (key, text)}; since: day of the latest change."""
        return {
            "team_id": team_id,
            "criticality": criticality,
            "windows": windows,
            "packages": packages,
            "last_scan_day": scanned,
            "freezes": freezes,
            "since": since,
        }

    def _give_token(self, caller, token):
        old = self.current.get(caller)
        if old is not None:
            del self.tokens[old]
        self.current[caller] = token
        self.tokens[token] = caller
        self.held.add(token)

    @classmethod
    def from_reset(cls, body):
        v.fields(body, RESET_FIELDS)
        state = cls()

        def claim(caller, token):
            v.text(token)
            if token in state.held:
                raise v.invalid("tokens must be unique")
            state._give_token(caller, token)

        seen_teams = set()
        for team in v.array(body["teams"]):
            v.fields(team, ("team_id", "token"))
            team_id = v.matching(team["team_id"], v.ID)
            if team_id in seen_teams:
                raise v.invalid("team ids must be unique")
            seen_teams.add(team_id)
            state.teams.append(team_id)
            claim("team:" + team_id, team["token"])

        for item in v.array(body["deployments"]):
            v.fields(item, ("deployment_id", "team_id", "criticality", "windows"))
            deployment_id = v.matching(item["deployment_id"], v.ID)
            if deployment_id in state.deployments:
                raise v.invalid("deployment ids must be unique")
            team_id = v.matching(item["team_id"], v.ID)
            if team_id not in seen_teams:
                raise v.invalid("deployment of an unlisted team")
            state.deployments[deployment_id] = cls._deployment(
                team_id,
                v.integer(item["criticality"], 1, 5),
                v.windows(item["windows"]),
                {},
                None,
                [],
                0,
            )

        claim("feed", body["feed_token"])
        claim("scanner", body["scanner_token"])
        claim("ops", body["ops_token"])
        state.order = sorted(state.deployments)
        return state

    def snapshot_text(self, pending=True):
        """The state as JSON text, which with `history` from_snapshot reads."""
        for deployment_id, d in self.deployments.items():
            if deployment_id not in self._deployment_text:
                self._deployment_text[deployment_id] = _dumps([
                    deployment_id,
                    d["team_id"],
                    d["criticality"],
                    d["windows"],
                    _package_rows(d["packages"]),
                    d["last_scan_day"],
                    d["freezes"],
                    d["since"],
                ])
        for deployment_id, open_ in self.exposures.items():
            if deployment_id not in self._exposure_text:
                self._exposure_text[deployment_id] = _dumps([
                    [deployment_id, advisory_id, opened, fix_by]
                    for advisory_id, (opened, fix_by) in open_.items()
                ])[1:-1]
        small = _dumps({
            "day": self.day,
            "floor": self.floor,
            "teams": self.teams,
            "current": [[c, t] for c, t in self.current.items()],
            "held": sorted(self.held),
            "advisories": [self.advisory_view(a) for a in self.advisories],
            "pending": list(self.pending.values()) if pending else [],
        })
        return '%s,"deployments":[%s],"releases":[%s],"exposures":[%s],"plans":[%s]}' % (
            small[:-1],
            ",".join(self._deployment_text[d] for d in self.deployments),
            ",".join(self._release_text.values()),
            ",".join(filter(None, (self._exposure_text[d] for d in self.exposures))),
            ",".join(self._plan_text),
        )

    def _set_release(self, package, key, text, day, yanked, requires):
        ecosystem = package[0]
        parsed = tuple(
            (
                (ecosystem, item["package"]),
                _parse_optional(ecosystem, item["range"]["introduced"]),
                _parse_optional(ecosystem, item["range"]["fixed"]),
            )
            for item in requires
        )
        self.releases.setdefault(package, {})[key] = (text, day, yanked, requires, parsed)
        self._release_text[(package, key)] = _dumps([*package, text, day, yanked, requires])

    def _add_plan(self, day, slots, upgrades):
        self.plans[day] = (slots, upgrades)
        self._plan_text.append(_dumps([day, slots, upgrades]))

    def _add_history(self, row):
        text = _dumps(row)
        self.history.add(text)
        kind = row[0]
        if kind == "h":
            _, deployment_id, day = row[:3]
            self._past_days.setdefault(deployment_id, []).append(day)
            self._past_rows.setdefault(deployment_id, []).append(text)
        elif kind == "x":
            _, deployment_id, advisory_id, opened, closed, fix_by = row
            closed_here = self._closed.setdefault(deployment_id, {})
            closed_here.setdefault(advisory_id, []).append((opened, closed, fix_by))
        elif kind == "o":
            _, deployment_id, day, bits = row
            self._mask_days.setdefault(deployment_id, []).append(day)
            self._masks.setdefault(deployment_id, []).append(int(bits, 16))
        else:
            _, day, count, exploited, weight, groups = row
            self._total_days.append(day)
            self._day_totals.append((
                count,
                exploited,
                weight,
                [group[0] for group in groups],
                list(accumulate(group[1] for group in groups)),
                list(accumulate(group[2] for group in groups)),
            ))

    @classmethod
    def from_snapshot(cls, data, history):
        state = cls()
        state.day = data["day"]
        state.floor = data["floor"]
        state.teams = list(data["teams"])
        for row in data["deployments"]:
            deployment_id, team_id, criticality, days, packages, scanned, freezes, since = row
            state.deployments[deployment_id] = cls._deployment(
                team_id,
                criticality,
                days,
                _packages_of(packages),
                scanned,
                [tuple(freeze) for freeze in freezes],
                since,
            )
        state.order = sorted(state.deployments)
        for caller, token in data["current"]:
            state._give_token(caller, token)
        state.held.update(data["held"])
        for ecosystem, name, text, day, yanked, requires in data["releases"]:
            state._set_release(
                (ecosystem, name), parse(ecosystem, text), text, day, yanked, requires
            )
        for item in data["advisories"]:
            state._store_advisory(item)
        for deployment_id, advisory_id, opened, fix_by in data["exposures"]:
            state.exposures.setdefault(deployment_id, {})[advisory_id] = (opened, fix_by)
        for day, slots, upgrades in data["plans"]:
            state._add_plan(day, slots, upgrades)
        state.pending = {record["day"]: record for record in data.get("pending", [])}
        for row in history:
            state._add_history(row)
        # The current day is still open: check every set it may have changed,
        # including one it has emptied.
        state._changed = set(state.exposures) | set(state._masks)
        return state

    # -- changes ----------------------------------------------------------

    def apply(self, event):
        if event["day"] > self.day:
            self._close_day()
        getattr(self, "_apply_" + event["type"])(event)
        self.day = max(self.day, event["day"])

    def _group_of(self, deployment_id):
        """(open, exploited, weight, {fix_by: [count, weight]}), at criticality
        1 and before any overdue factor."""
        cached = self._groups.get(deployment_id)
        if cached is None:
            open_ = self.exposures[deployment_id]
            exploited = weights = 0
            by_fix = {}
            for advisory_id, (_, fix_by) in open_.items():
                advisory = self.advisories[advisory_id]
                weight = advisory["severity"]
                if advisory["exploited_day"] is not None:
                    exploited += 1
                    weight *= 10
                weights += weight
                group = by_fix.get(fix_by)
                if group is None:
                    by_fix[fix_by] = [1, weight]
                else:
                    group[0] += 1
                    group[1] += weight
            cached = self._groups[deployment_id] = (len(open_), exploited, weights, by_fix)
        return cached

    def _close_day(self):
        """Record how the current day ends, before a later one is accepted."""
        for deployment_id in sorted(self._changed):
            mask = 0
            for advisory_id in self.exposures.get(deployment_id, ()):
                mask |= 1 << self._advisory_bit[advisory_id]
            known = self._masks.get(deployment_id)
            if mask != (known[-1] if known else 0):
                self._add_history(["o", deployment_id, self.day, "%x" % mask])
        self._changed.clear()

        total = exploited = weight = 0
        merged = {}
        for deployment_id in self.exposures:
            count, known_count, weights, by_fix = self._group_of(deployment_id)
            criticality = self.deployments[deployment_id]["criticality"]
            total += count
            exploited += known_count
            weight += weights * criticality
            for fix_by, (number, part) in by_fix.items():
                group = merged.get(fix_by)
                if group is None:
                    merged[fix_by] = [number, part * criticality]
                else:
                    group[0] += number
                    group[1] += part * criticality
        groups = [[fix_by, *merged[fix_by]] for fix_by in sorted(merged)]
        self._add_history(["s", self.day, total, exploited, weight, groups])

    def _retire(self, deployment_id, day):
        """Before a deployment's record changes on `day`, keep the earlier one."""
        d = self.deployments[deployment_id]
        if day > d["since"]:
            self._add_history([
                "h",
                deployment_id,
                d["since"],
                d["criticality"],
                d["windows"],
                _package_rows(d["packages"]),
                d["last_scan_day"],
            ])
            d["since"] = day

    def _exposures_changed(self, deployment_id):
        self._totals.pop(deployment_id, None)
        self._inputs.pop(deployment_id, None)
        self._sorted.pop(deployment_id, None)
        self._groups.pop(deployment_id, None)
        self._exposure_text.pop(deployment_id, None)
        self._changed.add(deployment_id)

    def _store_advisory(self, item):
        advisory_id = item["advisory_id"]
        package = (item["ecosystem"], item["package"])
        texts = [(r["introduced"], r["fixed"]) for r in item["ranges"]]
        self.advisories[advisory_id] = {
            "package": package,
            "range_texts": texts,
            "ranges": [
                tuple(_parse_optional(package[0], t) for t in pair) for pair in texts
            ],
            "severity": item["severity"],
            "likelihood": item["likelihood"],
            "published_day": item["published_day"],
            "exploited_day": item["exploited_day"],
        }
        self.by_package.setdefault(package, []).append(advisory_id)
        bit = self._advisory_bit[advisory_id] = len(self._advisory_ids)
        self._advisory_ids.append(advisory_id)
        self._ecosystem_mask[package[0]] |= 1 << bit

    def _apply_release(self, event):
        package = (ecosystem_of(event), event["package"])
        text = event["version"]
        self._set_release(
            package,
            parse(package[0], text),
            text,
            event["day"],
            False,
            event.get("requires", []),
        )

    def _apply_yank(self, event):
        package = (ecosystem_of(event), event["package"])
        key = parse(package[0], event["version"])
        text, day, _, requires, _ = self.releases[package][key]
        self._set_release(package, key, text, day, True, requires)

    def _apply_advisory(self, event):
        day = event["day"]
        advisory_id = event["advisory_id"]
        self._store_advisory({
            **event,
            "ecosystem": ecosystem_of(event),
            "published_day": day,
            "exploited_day": None,
        })
        advisory = self.advisories[advisory_id]
        for deployment_id, deployment in self.deployments.items():
            running = deployment["packages"].get(advisory["package"])
            if running is not None and inside(running[0], advisory["ranges"]):
                self.exposures.setdefault(deployment_id, {})[advisory_id] = (
                    day,
                    day + fix_days(advisory["severity"]),
                )
                self._exposures_changed(deployment_id)

    def _apply_exploited(self, event):
        advisory_id = event["advisory_id"]
        self.advisories[advisory_id]["exploited_day"] = event["day"]
        for deployment_id, open_ in self.exposures.items():
            if advisory_id in open_:
                self._totals.pop(deployment_id, None)
                self._groups.pop(deployment_id, None)

    def _apply_scan(self, event):
        day = event["day"]
        deployment_id = event["deployment_id"]
        self._retire(deployment_id, day)
        deployment = self.deployments[deployment_id]
        packages = {}
        for item in event["packages"]:
            ecosystem = ecosystem_of(item)
            text = item["version"]
            packages[(ecosystem, item["package"])] = (parse(ecosystem, text), text)
        deployment["packages"] = packages
        deployment["last_scan_day"] = day
        deployment.pop("via", None)
        before = self.exposures.get(deployment_id, {})
        after = {}
        for package, (key, _) in packages.items():
            for advisory_id in self.by_package.get(package, ()):
                advisory = self.advisories[advisory_id]
                if inside(key, advisory["ranges"]):
                    # Still open: keeps its opening day and fix-by day.
                    after[advisory_id] = before.get(advisory_id) or (
                        day,
                        day + fix_days(advisory["severity"]),
                    )
        for advisory_id, (opened, fix_by) in before.items():
            # One opened and closed on the same day was never open at its end.
            if advisory_id not in after and day > opened:
                self._add_history(["x", deployment_id, advisory_id, opened, day, fix_by])
        self.exposures[deployment_id] = after
        self._exposures_changed(deployment_id)
        self._deployment_text.pop(deployment_id, None)

    def _apply_change(self, event):
        deployment_id = event["deployment_id"]
        self._retire(deployment_id, event["day"])
        deployment = self.deployments[deployment_id]
        for name in ("criticality", "windows"):
            if name in event:
                deployment[name] = event[name]
        self._deployment_text.pop(deployment_id, None)

    def _apply_freeze(self, event):
        deployment_id = event["deployment_id"]
        self.deployments[deployment_id]["freezes"].append((event["from"], event["until"]))
        self._deployment_text.pop(deployment_id, None)

    def _apply_token(self, event):
        self._give_token(event["caller"], event["token"])

    def _apply_accept(self, event):
        self.pending[event["day"]] = {
            name: event[name]
            for name in ("day", "slots", "caller", "key", "route", "digest", "inputs")
        }

    def _apply_plan(self, event):
        self.pending.pop(event["day"], None)
        self._add_plan(event["day"], event["slots"], event["upgrades"])

    # -- the past ---------------------------------------------------------

    def _past_index(self, deployment_id, day):
        """Index of the earlier record in force at the end of `day`, or None
        when the current record already was."""
        if day >= self.deployments[deployment_id]["since"]:
            return None
        return bisect_right(self._past_days[deployment_id], day) - 1

    def record_at(self, deployment_id, day=None):
        """A deployment's record now, or as it stood at the end of `day`."""
        index = None if day is None else self._past_index(deployment_id, day)
        current = self.deployments[deployment_id]
        if index is None:
            return current
        record = self._records.get((deployment_id, index))
        if record is None:
            row = json.loads(self._past_rows[deployment_id][index])
            _, _, _, criticality, windows, packages, scanned = row
            record = {
                "team_id": current["team_id"],
                "criticality": criticality,
                "windows": windows,
                "packages": _packages_of(packages),
                "last_scan_day": scanned,
            }
            if len(self._records) >= _CACHED:
                self._records.clear()
            self._records[(deployment_id, index)] = record
        return record

    def open_at(self, deployment_id, advisory_id, day):
        """(opened_day, fix_by) if the exposure was open at the end of `day`."""
        current = self.exposures.get(deployment_id, {}).get(advisory_id)
        if current is not None and current[0] <= day:
            return current
        intervals = self._closed.get(deployment_id, {}).get(advisory_id)
        if intervals:
            index = bisect_left(intervals, (day + 1,)) - 1
            if index >= 0:
                opened, closed, fix_by = intervals[index]
                if day < closed:
                    return opened, fix_by
        return None

    def _via_of(self, record):
        """{package: names of the top-level packages that reach it}."""
        via = record.get("via")
        if via is None:
            packages = record["packages"]
            requires = {
                package: [
                    needed
                    for needed, _, _ in self.releases[package][key][4]
                    if needed in packages
                ]
                for package, (key, _) in packages.items()
            }
            required = {needed for found in requires.values() for needed in found}
            reached = {package: [] for package in packages}
            for top in sorted(p for p in packages if p not in required):
                seen = {top}
                stack = [top]
                while stack:
                    package = stack.pop()
                    reached[package].append(top[1])
                    for needed in requires[package]:
                        if needed not in seen:
                            seen.add(needed)
                            stack.append(needed)
            via = record["via"] = reached
        return via

    # -- views ------------------------------------------------------------

    def release_text(self, package, key):
        return self.releases[package][key][0]

    def deployment_view(self, deployment_id, as_of=None):
        d = self.record_at(deployment_id, as_of)
        return {
            "deployment_id": deployment_id,
            "team_id": d["team_id"],
            "criticality": d["criticality"],
            "windows": d["windows"],
            "packages": [
                {"ecosystem": ecosystem, "package": name, "version": text}
                for (ecosystem, name), (_, text) in sorted(d["packages"].items())
            ],
            "last_scan_day": d["last_scan_day"],
        }

    def advisory_view(self, advisory_id):
        a = self.advisories[advisory_id]
        ecosystem, name = a["package"]
        return {
            "advisory_id": advisory_id,
            "ecosystem": ecosystem,
            "package": name,
            "ranges": [{"introduced": i, "fixed": f} for i, f in a["range_texts"]],
            "severity": a["severity"],
            "likelihood": a["likelihood"],
            "published_day": a["published_day"],
            "exploited_day": a["exploited_day"],
        }

    def open_ids(self, deployment_id, ecosystem=None):
        """Open advisory ids of a deployment, sorted, optionally of one ecosystem."""
        cached = self._sorted.get(deployment_id)
        if cached is None:
            ids = sorted(self.exposures.get(deployment_id, ()))
            cached = self._sorted[deployment_id] = {e: [] for e in ECOSYSTEMS}
            cached[None] = ids
            for advisory_id in ids:
                cached[self.advisories[advisory_id]["package"][0]].append(advisory_id)
        return cached[ecosystem]

    def ids_at(self, deployment_id, day, ecosystem=None):
        """Like open_ids, at the end of a closed day."""
        days = self._mask_days.get(deployment_id)
        index = bisect_right(days, day) - 1 if days else -1
        if index < 0:
            return []
        mask = self._masks[deployment_id][index]
        if ecosystem is not None:
            mask &= self._ecosystem_mask[ecosystem]
        ids = []
        while mask:
            low = mask & -mask
            ids.append(self._advisory_ids[low.bit_length() - 1])
            mask ^= low
        ids.sort()
        return ids

    def exposure_view(self, deployment_id, advisory_id, as_of=None):
        """An open exposure, or one that was open at the end of `as_of`."""
        day = self.day if as_of is None else as_of
        if as_of is None:
            opened, fix_by = self.exposures[deployment_id][advisory_id]
        else:
            opened, fix_by = self.open_at(deployment_id, advisory_id, as_of)
        record = self.record_at(deployment_id, as_of)
        advisory = self.advisories[advisory_id]
        package = advisory["package"]
        exploited = advisory["exploited_day"]
        return {
            "deployment_id": deployment_id,
            "advisory_id": advisory_id,
            "ecosystem": package[0],
            "package": package[1],
            "version": record["packages"][package][1],
            "via": self._via_of(record)[package],
            "opened_day": opened,
            "fix_by": fix_by,
            "exploited": exploited is not None and exploited <= day,
            "overdue": day > fix_by,
        }

    def _totals_of(self, deployment_id):
        """(open, overdue, exploited, weight at criticality 1, good until day).

        The last item is the earliest fix-by day not yet passed: the totals
        hold until the highest accepted day goes beyond it.
        """
        cached = self._totals.get(deployment_id)
        if cached is not None and (cached[4] is None or self.day <= cached[4]):
            return cached
        open_ = self.exposures[deployment_id]
        overdue = exploited = weights = 0
        until = None
        for advisory_id, (_, fix_by) in open_.items():
            advisory = self.advisories[advisory_id]
            weight = advisory["severity"]
            # exploited_day never exceeds the highest accepted day.
            if advisory["exploited_day"] is not None:
                exploited += 1
                weight *= 10
            if self.day > fix_by:
                overdue += 1
                weight *= 5
            elif until is None or fix_by < until:
                until = fix_by
            weights += weight
        cached = self._totals[deployment_id] = (len(open_), overdue, exploited, weights, until)
        return cached

    def summary(self, as_of=None):
        if as_of is not None and as_of < self.day:
            return self._past_summary(as_of)
        total = overdue = exploited = risk = 0
        for deployment_id in self.exposures:
            count, late, known, weights, _ = self._totals_of(deployment_id)
            total += count
            overdue += late
            exploited += known
            risk += weights * self.deployments[deployment_id]["criticality"]
        return {
            "day": self.day,
            "open_exposures": total,
            "overdue": overdue,
            "exploited_open": exploited,
            "risk": risk,
        }

    def _past_summary(self, day):
        """From the totals of the last day closed at or before `day`: since
        then only the passing of fix-by days has changed them."""
        total, exploited, weight, fix_bys, counts, weights = self._day_totals[
            bisect_right(self._total_days, day) - 1
        ]
        late = bisect_left(fix_bys, day)  # how many of these days have passed
        overdue = counts[late - 1] if late else 0
        # An overdue exposure weighs five times as much: four times extra.
        extra = 4 * weights[late - 1] if late else 0
        return {
            "day": day,
            "open_exposures": total,
            "overdue": overdue,
            "exploited_open": exploited,
            "risk": weight + extra,
        }

    def planner_inputs(self):
        """The shapes app.planner.plan_upgrades takes.

        The exposure rows are reused between plans; the planner does not
        modify its inputs.
        """
        deployments = {
            deployment_id: {
                "criticality": d["criticality"],
                "windows": list(d["windows"]),
                "packages": {package: key for package, (key, _) in d["packages"].items()},
                "frozen": list(d["freezes"]),
            }
            for deployment_id, d in self.deployments.items()
        }
        releases = {
            package: [
                (key, day, yanked, list(requires))
                for key, (_, day, yanked, _, requires) in sorted(known.items())
            ]
            for package, known in self.releases.items()
        }
        advisories = {
            advisory_id: {
                "package": a["package"],
                "ranges": list(a["ranges"]),
                "severity": a["severity"],
                "likelihood": a["likelihood"],
                "published_day": a["published_day"],
                "exploited_day": a["exploited_day"],
            }
            for advisory_id, a in self.advisories.items()
        }
        exposures = []
        for deployment_id in self.order:
            rows = self._inputs.get(deployment_id)
            if rows is None:
                open_ = self.exposures.get(deployment_id, {})
                rows = self._inputs[deployment_id] = [
                    {
                        "deployment_id": deployment_id,
                        "advisory_id": advisory_id,
                        "opened_day": open_[advisory_id][0],
                        "fix_by": open_[advisory_id][1],
                    }
                    for advisory_id in self.open_ids(deployment_id)
                ]
            exposures += rows
        return deployments, releases, advisories, exposures
