"""The fleet model: what runs, what is released and published, what is exposed.

State changes only through apply(event). Events are validated before they are
built, so the same events replayed from the journal give the same state.

A package is the tuple (ecosystem, name). Versions are compared by their keys
(see versions.py) and shown as the request that gave them wrote them.

Time. Requests are ordered by day, and by acceptance within a day, so a late
scan (up to 14 days late) goes back in that order. The service keeps, apart
from the present:
  logs of what was accepted, from which anything can be worked out again for a
  chosen day and for the requests accepted before a chosen moment (seq);
  rows written as days close, which answer the common reads for the past
  without working anything out.
Every row is also an entry in one append-only list, so that exports and
restarts carry it. The rows:
  ["S", deployment, day, seq, packages]        a scan
  ["C", deployment, day, seq, criticality, windows]
  ["D", advisory, day, seq, kind, ranges, severity]   published, amended, withdrawn
  ["F", advisory, seq, since]                  flagged as exploited
  ["A", deployment, advisory, from, until, seq]   an acceptance
  ["P", seq, day]                              the highest day went up
  ["R", kind, seq, from day, key]              a change that reaches back
  ["x", deployment, advisory, opened, closed]  an exposure open on days
                                               opened <= d < closed
  ["o", deployment, day, open advisories as a hex bit set]
  ["s", day, open, exploited, weight, [[fix_by, count, weight], ...]]
The last three are written as the present moves on, and are what the past
read from before a reaching-back change. After one, the deployments or
advisories it touches are worked out from the logs instead.
"""

import gc
import json
from bisect import bisect_left, bisect_right, insort_right
from functools import lru_cache
from itertools import accumulate

from app import validate as v
from app.stream import Stream
from app.versions import ECOSYSTEMS, ecosystem_of, parse

RESET_FIELDS = ("teams", "deployments", "feed_token", "scanner_token", "ops_token")
# Parsed past records and derived timelines kept for repeated reads.
_CACHED = 4096
# How many timelines one step of the fill works out.
_STEP = 24
# Caps that keep memory flat on a long history: what is kept past them is
# worked out again when needed.
_PAIRS = 120000        # timelines of one deployment and advisory
_DIFFS = 20000         # what a late scan changed
_DERIVED = 512         # a whole deployment's timelines
_FILL_PAIRS = 100000   # the fill stops here, leaving room for reads
_FILL_DIFFS = 10000
# Version texts and package names repeat: parse each once, and let every scan
# that reports one share it, so that a long history stays small in memory.
_key_of = lru_cache(maxsize=65536)(parse)


@lru_cache(maxsize=65536)
def _value_of(ecosystem, text):
    return _key_of(ecosystem, text), text


@lru_cache(maxsize=4096)
def _package_of(ecosystem, name):
    return ecosystem, name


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
    return None if text is None else _key_of(ecosystem, text)


def _packages_of(rows):
    return {_package_of(e, n): _value_of(e, text) for e, n, text in rows}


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
    """A stage-2 snapshot in stage-3 shape.

    Releases require nothing and there is no history, so the past can be read
    only from the highest day the document records.
    """
    return {
        **data,
        "floor": data["day"],
        "deployments": [[*row, data["day"]] for row in data["deployments"]],
        "releases": [[*row, []] for row in data["releases"]],
    }


def upgrade_stage3(data, history):
    """A stage-3 snapshot and history in this stage's shape.

    Its advisories were never amended or withdrawn, it has no acceptances and
    no late scans: all of it happened at seq 0, before anything here. A plan
    it was still searching stays pending, to be searched here from the state
    it was accepted in.
    """
    rows = []
    scanned_days = {}

    def scan(deployment_id, day, packages):
        seen = scanned_days.setdefault(deployment_id, set())
        if day is not None and day not in seen:
            seen.add(day)
            rows.append(["S", deployment_id, day, 0, packages])

    for row in history:
        if row[0] == "h":
            _, deployment_id, day, criticality, windows, packages, scanned = row
            rows.append(["C", deployment_id, day, 0, criticality, windows])
            scan(deployment_id, scanned, packages)
        elif row[0] == "x":
            rows.append(["x", *row[1:5]])
        else:
            rows.append(row)
    deployments = []
    for row in data["deployments"]:
        deployment_id, team_id, criticality, windows, packages, scanned, freezes, since = row
        rows.append(["C", deployment_id, since, 0, criticality, windows])
        scan(deployment_id, scanned, packages)
        deployments.append([deployment_id, team_id, criticality, windows, packages, scanned, freezes])
    advisories = []
    for item in data["advisories"]:
        advisory_id = item["advisory_id"]
        ranges = [[r["introduced"], r["fixed"]] for r in item["ranges"]]
        rows.append(["D", advisory_id, item["published_day"], 0, "p", ranges, item["severity"]])
        if item["exploited_day"] is not None:
            rows.append(["F", advisory_id, 0, item["exploited_day"]])
        advisories.append({**item, "amended_day": None, "withdrawn_day": None})
    exposures = [[d, a, opened] for d, a, opened, _ in data["exposures"]]
    pending = [
        {
            **record,
            "inputs": _dumps(upgrade_stage3(json.loads(record["inputs"]), [])[0])
            if record["inputs"]
            else "",
        }
        for record in data.get("pending", [])
    ]
    return {
        **data,
        "base_day": data["day"],
        "seq": 0,
        "deployments": deployments,
        "advisories": advisories,
        "exposures": exposures,
        "seeds": exposures,
        "pending": pending,
    }, rows


class State:
    def __init__(self):
        self.day = 0           # the highest day accepted
        self.floor = 0         # the earliest day that can be read as_of
        self.base_day = 0      # the earliest day for known, and for a scan
        self.seq = 0           # requests accepted so far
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
        self.exposures = {}    # deployment id -> {advisory id: opened_day}
        self.plans = {}        # day -> (slots, upgrades)
        # day -> a plan accepted and still being searched. It holds the request
        # and "inputs", the state it was accepted in, to search it again from.
        self.pending = {}
        self.accepts = {}      # (deployment, advisory) -> [(from, until, seq)]
        self.seeds = {}        # deployment -> {advisory: opened day at an import}

        # Logs, see the module's rows.
        self.history = Stream()
        self.scan_log = {}     # deployment -> [[day, seq, packages text, parsed]], sorted
        self.change_days = {}  # deployment -> days of its criticality/windows records
        self.change_log = {}   # deployment -> [(criticality, windows)]
        self.defs = {}         # advisory -> [(day, seq, kind, texts, ranges, severity)]
        self.flags = {}        # advisory -> (seq, since)
        self.peak_days = []    # each time the highest day went up: the day
        self.peak_seqs = []    # ... and the request that did it
        self.rewrites = []     # (kind, seq, from day, key) in acceptance order
        self.late_scans = {}   # deployment -> [(seq, day)]

        # Rows for the past.
        self._closed = {}      # deployment -> {advisory: [(opened, closed)]}
        self._mask_days = {}   # deployment -> days its open set changed
        self._masks = {}       # deployment -> the open sets, as bit sets
        self._total_days = []  # closed days
        self._day_totals = []  # per closed day, see _add_history
        self._changed = set()  # deployments whose open set may have changed
        # Advisory bit positions, in publication order.
        self._advisory_ids = []
        self._advisory_bit = {}
        self._ecosystem_mask = {e: 0 for e in ECOSYSTEMS}

        # Caches.
        self._records = {}     # a deployment's record on a past day
        self._derived = {}     # (deployment, seq) -> its exposures worked out
        self._pairs = {}       # (deployment, advisory, seq) -> its runs of exposure
        self._diffs = {}       # a scan that reaches back -> the runs it changed
        self._flag_cache = {}  # a flag that reaches back -> runs of its advisory
        self._runners = {}     # package -> deployments that have run it
        self._deltas = {}      # (rewrite, day) -> what it changed in a summary
        self._groups = {}      # deployment id -> see _group_of
        self._groups_day = 0
        self._inputs = {}      # deployment id -> exposure rows for the planner
        self._sorted = {}      # deployment id -> see open_ids
        # JSON text of the large parts of a snapshot, serialized once.
        self._deployment_text = {}
        self._exposure_text = {}
        self._release_text = {}  # (package, key) -> row
        self._plan_text = []

    # -- construction -----------------------------------------------------

    @staticmethod
    def _deployment(team_id, criticality, windows, packages, scanned, freezes):
        """packages: {package: (key, text)}."""
        return {
            "team_id": team_id,
            "criticality": criticality,
            "windows": windows,
            "packages": packages,
            "last_scan_day": scanned,
            "freezes": freezes,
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
            criticality = v.integer(item["criticality"], 1, 5)
            windows = v.windows(item["windows"])
            state.deployments[deployment_id] = cls._deployment(
                team_id, criticality, windows, {}, None, []
            )
            state._add_history(["C", deployment_id, 0, 0, criticality, windows])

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
                ])
        for deployment_id, open_ in self.exposures.items():
            if deployment_id not in self._exposure_text:
                self._exposure_text[deployment_id] = _dumps([
                    [deployment_id, advisory_id, opened]
                    for advisory_id, opened in open_.items()
                ])[1:-1]
        small = _dumps({
            "day": self.day,
            "floor": self.floor,
            "base_day": self.base_day,
            "seq": self.seq,
            "teams": self.teams,
            "current": [[c, t] for c, t in self.current.items()],
            "held": sorted(self.held),
            "advisories": [self.advisory_view(a) for a in self.advisories],
            "pending": list(self.pending.values()) if pending else [],
            "seeds": [
                [deployment_id, advisory_id, opened]
                for deployment_id, open_ in self.seeds.items()
                for advisory_id, opened in open_.items()
            ],
            # Also in the history; here for a plan searched without it.
            "accepts": [
                [deployment_id, advisory_id, start, until]
                for (deployment_id, advisory_id), found in self.accepts.items()
                for start, until, _ in found
            ],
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
        self.history.add(_dumps(row))
        self._index_history(row)

    def _index_history(self, row):
        kind = row[0]
        if kind == "S":
            _, deployment_id, day, seq, packages = row
            entry = [day, seq, _dumps(packages), None]
            log = self.scan_log.setdefault(deployment_id, [])
            insort_right(log, entry, key=lambda e: (e[0], e[1]))
            for ecosystem, name, _ in packages:
                self._runners.setdefault((ecosystem, name), set()).add(deployment_id)
        elif kind == "C":
            _, deployment_id, day, seq, criticality, windows = row
            self.change_days.setdefault(deployment_id, []).append(day)
            self.change_log.setdefault(deployment_id, []).append((criticality, windows))
        elif kind == "D":
            _, advisory_id, day, seq, what, texts, severity = row
            ecosystem = self.advisories[advisory_id]["package"][0]
            ranges = [tuple(_parse_optional(ecosystem, t) for t in pair) for pair in texts]
            self.defs.setdefault(advisory_id, []).append(
                (day, seq, what, texts, ranges, severity)
            )
        elif kind == "F":
            _, advisory_id, seq, since = row
            self.flags[advisory_id] = (seq, since)
        elif kind == "A":
            _, deployment_id, advisory_id, start, until, seq = row
            self.accepts.setdefault((deployment_id, advisory_id), []).append((start, until, seq))
        elif kind == "P":
            _, seq, day = row
            self.peak_seqs.append(seq)
            self.peak_days.append(day)
        elif kind == "R":
            _, what, seq, since, key = row
            self.rewrites.append((what, seq, since, key))
            if what == "scan":
                self.late_scans.setdefault(key, []).append((seq, since))
        elif kind == "x":
            _, deployment_id, advisory_id, opened, closed = row
            closed_here = self._closed.setdefault(deployment_id, {})
            closed_here.setdefault(advisory_id, []).append((opened, closed))
        elif kind == "o":
            _, deployment_id, day, bits = row
            self._mask_days.setdefault(deployment_id, []).append(day)
            self._masks.setdefault(deployment_id, []).append(int(bits, 16))
        else:
            _, day, count, exploited, weight, groups, *held = row
            self._total_days.append(day)
            self._day_totals.append((
                count,
                exploited,
                weight,
                [group[0] for group in groups],
                list(accumulate(group[1] for group in groups)),
                list(accumulate(group[2] for group in groups)),
                held[0] if held else [],
            ))

    @classmethod
    def from_snapshot(cls, data, history, history_text=None):
        """`history_text`, if given, is the rows of `history` as they arrived,
        comma separated: kept as one piece instead of written out again."""
        state = cls()
        state.day = data["day"]
        state.floor = data["floor"]
        state.base_day = data["base_day"]
        state.seq = data["seq"]
        state.teams = list(data["teams"])
        for row in data["deployments"]:
            deployment_id, team_id, criticality, days, packages, scanned, freezes = row
            state.deployments[deployment_id] = cls._deployment(
                team_id,
                criticality,
                days,
                _packages_of(packages),
                scanned,
                [tuple(freeze) for freeze in freezes],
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
        for deployment_id, advisory_id, opened in data["exposures"]:
            state.exposures.setdefault(deployment_id, {})[advisory_id] = opened
        for day, slots, upgrades in data["plans"]:
            state._add_plan(day, slots, upgrades)
        state.pending = {record["day"]: record for record in data.get("pending", [])}
        for deployment_id, advisory_id, opened in data.get("seeds", []):
            state.seeds.setdefault(deployment_id, {})[advisory_id] = opened
        if history_text is None:
            for row in history:
                state._add_history(row)
        else:
            state.history.add_bytes(history_text)
            for row in history:
                state._index_history(row)
        if not history:
            for deployment_id, advisory_id, start, until in data.get("accepts", []):
                state.accepts.setdefault((deployment_id, advisory_id), []).append(
                    (start, until, 0)
                )
        # The current day is still open: check every set it may have changed,
        # including one it has emptied.
        state._changed = set(state.exposures) | set(state._masks)
        return state

    # -- changes ----------------------------------------------------------

    def apply(self, event):
        self.seq += 1
        day = event["day"]
        if day > self.day:
            self._close_day()
            self._add_history(["P", self.seq, day])
            # Keep collection pauses from growing with the history: set what
            # has built up aside, once per day. It holds no cycles worth
            # finding, and the young garbage is collected first.
            gc.collect(1)
            gc.freeze()
        getattr(self, "_apply_" + event["type"])(event)
        self.day = max(self.day, day)

    def _group_of(self, deployment_id):
        """(open, exploited, weight, {fix_by: [count, weight]}, held) of the
        present, at criticality 1 and before any overdue factor.

        An exposure accepted today counts as open, and as exploited if it is,
        but weighs nothing and cannot fall overdue. It is not in the weight or
        the groups, but in `held`: {(until, fix_by): [count, weight]}, since
        once the acceptance has run out it weighs what it would have.
        """
        if self._groups_day != self.day:
            self._groups.clear()
            self._groups_day = self.day
        cached = self._groups.get(deployment_id)
        if cached is None:
            open_ = self.exposures[deployment_id]
            exploited = weights = 0
            by_fix = {}
            held = {}
            for advisory_id, opened in open_.items():
                advisory = self.advisories[advisory_id]
                severity = advisory["severity"]
                weight = severity
                if advisory["exploited_day"] is not None:
                    exploited += 1
                    weight *= 10
                fix_by = opened + fix_days(severity)
                until = self._accepted_until(deployment_id, advisory_id, self.day)
                groups = by_fix if until is None else held
                key = fix_by if until is None else (until, fix_by)
                if until is None:
                    weights += weight
                group = groups.get(key)
                if group is None:
                    groups[key] = [1, weight]
                else:
                    group[0] += 1
                    group[1] += weight
            cached = self._groups[deployment_id] = (
                len(open_), exploited, weights, by_fix, held
            )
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
        held_merged = {}
        for deployment_id in self.exposures:
            count, known_count, weights, by_fix, held = self._group_of(deployment_id)
            criticality = self.deployments[deployment_id]["criticality"]
            total += count
            exploited += known_count
            weight += weights * criticality
            for target, found in ((merged, by_fix), (held_merged, held)):
                for key, (number, part) in found.items():
                    group = target.get(key)
                    if group is None:
                        target[key] = [number, part * criticality]
                    else:
                        group[0] += number
                        group[1] += part * criticality
        groups = [[fix_by, *merged[fix_by]] for fix_by in sorted(merged)]
        held_rows = [[until, fix_by, *held_merged[until, fix_by]] for until, fix_by in sorted(held_merged)]
        self._add_history(["s", self.day, total, exploited, weight, groups, held_rows])

    def _exposures_changed(self, deployment_id):
        self._groups.pop(deployment_id, None)
        self._inputs.pop(deployment_id, None)
        self._sorted.pop(deployment_id, None)
        self._exposure_text.pop(deployment_id, None)
        self._changed.add(deployment_id)

    def _close_exposure(self, deployment_id, advisory_id, day):
        opened = self.exposures[deployment_id].pop(advisory_id)
        # One opened and closed on the same day was never open at its end.
        if day > opened:
            self._add_history(["x", deployment_id, advisory_id, opened, day])
        self._exposures_changed(deployment_id)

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
            "amended_day": item["amended_day"],
            "withdrawn_day": item["withdrawn_day"],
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

    def _log_definition(self, advisory_id, day, what):
        advisory = self.advisories[advisory_id]
        self._add_history([
            "D",
            advisory_id,
            day,
            self.seq,
            what,
            [list(pair) for pair in advisory["range_texts"]],
            advisory["severity"],
        ])

    def _apply_advisory(self, event):
        day = event["day"]
        advisory_id = event["advisory_id"]
        self._store_advisory({
            **event,
            "ecosystem": ecosystem_of(event),
            "published_day": day,
            "exploited_day": None,
            "amended_day": None,
            "withdrawn_day": None,
        })
        self._log_definition(advisory_id, day, "p")
        advisory = self.advisories[advisory_id]
        for deployment_id, deployment in self.deployments.items():
            running = deployment["packages"].get(advisory["package"])
            if running is not None and inside(running[0], advisory["ranges"]):
                self.exposures.setdefault(deployment_id, {})[advisory_id] = day
                self._exposures_changed(deployment_id)

    def _apply_amend(self, event):
        day = event["day"]
        advisory_id = event["advisory_id"]
        advisory = self.advisories[advisory_id]
        if "ranges" in event:
            advisory["range_texts"] = [(r["introduced"], r["fixed"]) for r in event["ranges"]]
            advisory["ranges"] = [
                tuple(_parse_optional(advisory["package"][0], t) for t in pair)
                for pair in advisory["range_texts"]
            ]
        if "severity" in event:
            advisory["severity"] = event["severity"]
        advisory["amended_day"] = day
        self._log_definition(advisory_id, day, "a")
        for deployment_id, deployment in self.deployments.items():
            running = deployment["packages"].get(advisory["package"])
            holds = running is not None and inside(running[0], advisory["ranges"])
            was = advisory_id in self.exposures.get(deployment_id, ())
            if was and not holds:
                self._close_exposure(deployment_id, advisory_id, day)
            elif holds and not was:
                self.exposures.setdefault(deployment_id, {})[advisory_id] = day
                self._exposures_changed(deployment_id)
            elif was:
                self._exposures_changed(deployment_id)  # its fix_by moves

    def _apply_withdraw(self, event):
        day = event["day"]
        advisory_id = event["advisory_id"]
        self.advisories[advisory_id]["withdrawn_day"] = day
        self._log_definition(advisory_id, day, "w")
        for deployment_id, open_ in self.exposures.items():
            if advisory_id in open_:
                self._close_exposure(deployment_id, advisory_id, day)

    def _apply_exploited(self, event):
        advisory_id = event["advisory_id"]
        since = event["since"]
        self.advisories[advisory_id]["exploited_day"] = since
        self._add_history(["F", advisory_id, self.seq, since])
        if since < event["day"]:
            self._add_history(["R", "flag", self.seq, since, advisory_id])
        for deployment_id, open_ in self.exposures.items():
            if advisory_id in open_:
                self._groups.pop(deployment_id, None)

    def _apply_scan(self, event):
        day = event["day"]
        deployment_id = event["deployment_id"]
        packages = {}
        for item in event["packages"]:
            ecosystem = ecosystem_of(item)
            text = item["version"]
            packages[(ecosystem, item["package"])] = (parse(ecosystem, text), text)
        late = day < self.day
        self._add_history(["S", deployment_id, day, self.seq, _package_rows(packages)])
        log = self.scan_log[deployment_id]
        deployment = self.deployments[deployment_id]
        # What runs is what the last scan in order reported, whenever it came.
        if log[-1][1] == self.seq:
            deployment["packages"] = packages
        deployment["last_scan_day"] = log[-1][0]
        deployment.pop("via", None)
        before = self.exposures.get(deployment_id, {})
        if not late:
            after = {}
            for package, (key, _) in packages.items():
                for advisory_id in self.by_package.get(package, ()):
                    advisory = self.advisories[advisory_id]
                    if advisory["withdrawn_day"] is None and inside(key, advisory["ranges"]):
                        # Still open: keeps its opening day.
                        after[advisory_id] = before[advisory_id] if advisory_id in before else day
            for advisory_id, opened in before.items():
                if advisory_id not in after and day > opened:
                    self._add_history(["x", deployment_id, advisory_id, opened, day])
        else:
            # It changes the past, but only for a package whose version it
            # reports differently from the scan before it in order: work out
            # again just the advisories of those. What was open before the
            # scan's day stays as it was.
            after = dict(before)
            for advisory_id in self._reached(deployment_id, self.seq):
                # Everything accepted so far, so no copies and nothing kept.
                runs = self._runs(
                    log, self.defs[advisory_id], self.advisories[advisory_id]["package"]
                )
                self._seed(deployment_id, advisory_id, runs)
                now = next((run[0] for run in runs if run[1] is None), None)
                if now is None:
                    after.pop(advisory_id, None)
                else:
                    after[advisory_id] = now
                was = before.get(advisory_id)
                if was is not None and now != was and was < day:
                    self._add_history(["x", deployment_id, advisory_id, was, day])
            self._add_history(["R", "scan", self.seq, day, deployment_id])
        self.exposures[deployment_id] = after
        self._exposures_changed(deployment_id)
        self._deployment_text.pop(deployment_id, None)

    def _apply_change(self, event):
        deployment_id = event["deployment_id"]
        deployment = self.deployments[deployment_id]
        for name in ("criticality", "windows"):
            if name in event:
                deployment[name] = event[name]
        self._add_history([
            "C",
            deployment_id,
            event["day"],
            self.seq,
            deployment["criticality"],
            deployment["windows"],
        ])
        self._deployment_text.pop(deployment_id, None)

    def _apply_freeze(self, event):
        deployment_id = event["deployment_id"]
        self.deployments[deployment_id]["freezes"].append((event["from"], event["until"]))
        self._deployment_text.pop(deployment_id, None)

    def _apply_acceptance(self, event):
        deployment_id = event["deployment_id"]
        self._add_history([
            "A",
            deployment_id,
            event["advisory_id"],
            event["day"],
            event["until"],
            self.seq,
        ])
        self._groups.pop(deployment_id, None)
        self._inputs.pop(deployment_id, None)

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

    # -- working the past out ---------------------------------------------

    def _norm(self, c):
        """A cutoff: only requests accepted before seq c are considered."""
        return self.seq + 1 if c is None else min(c, self.seq + 1)

    def cutoff(self, known):
        """The first request that took the highest day past `known`; what was
        accepted before it is what was known at the end of that day."""
        index = bisect_right(self.peak_days, known)
        return self.peak_seqs[index] if index < len(self.peak_seqs) else self.seq + 1

    def _special(self, deployment_id, day):
        """Whether a scan accepted after `day` closed reaches back into it."""
        late = self.late_scans.get(deployment_id)
        if not late:
            return False
        closed_by = self.cutoff(day)
        return any(since <= day and seq >= closed_by for seq, since in late)

    def _scan_packages(self, entry):
        if entry[3] is None:
            entry[3] = _packages_of(json.loads(entry[2]))
        return entry[3]

    def _runs(self, scans, defs, package):
        """When one deployment is exposed to one advisory: [[from day, to day
        or None], ...], working through the scans and definitions in order."""
        runs = []
        i = j = 0
        version = ranges = start = None
        active = holds = False
        while i < len(scans) or j < len(defs):
            if j == len(defs) or (
                i < len(scans) and (scans[i][0], scans[i][1]) < (defs[j][0], defs[j][1])
            ):
                entry = scans[i]
                i += 1
                running = self._scan_packages(entry).get(package)
                version = None if running is None else running[0]
                moment = entry[0]
            else:
                moment, _, what, _, parsed, _ = defs[j]
                j += 1
                active = what != "w"
                if active:
                    ranges = parsed
            now = active and version is not None and inside(version, ranges)
            if now and not holds:
                start, holds = moment, True
            elif holds and not now:
                runs.append([start, moment])
                holds = False
        if holds:
            runs.append([start, None])
        return runs

    def _seed(self, deployment_id, advisory_id, runs):
        """An import knew when exposures opened before it kept any scans."""
        opened = self.seeds.get(deployment_id, {}).get(advisory_id)
        if opened is not None:
            for run in runs:
                if run[0] <= self.base_day and (run[1] is None or run[1] > self.base_day):
                    run[0] = min(run[0], opened)

    def _pair_runs(self, deployment_id, advisory_id, c=None):
        """The runs of one deployment and advisory, as known before c."""
        c = self._norm(c)
        key = (deployment_id, advisory_id, c)
        runs = self._pairs.get(key)
        if runs is None:
            scans = [e for e in self.scan_log.get(deployment_id, ()) if e[1] < c]
            defs = [d for d in self.defs.get(advisory_id, ()) if d[1] < c]
            package = self.advisories[advisory_id]["package"]
            runs = self._runs(scans, defs, package) if defs else []
            self._seed(deployment_id, advisory_id, runs)
            if len(self._pairs) >= _PAIRS:
                self._pairs.clear()
            self._pairs[key] = runs
        return runs

    def _reached(self, deployment_id, seq):
        """The advisories a scan that reaches back can change: those of the
        packages it reports differently from the scan before it in order,
        among the requests accepted before seq + 1."""
        log = self.scan_log[deployment_id]
        position = next(i for i, e in enumerate(log) if e[1] == seq)
        mine = self._scan_packages(log[position])
        previous = {}
        for entry in reversed(log[:position]):
            if entry[1] < seq:
                previous = self._scan_packages(entry)
                break
        changed = []
        for package in mine.keys() | previous.keys():
            a, b = mine.get(package), previous.get(package)
            new = None if a is None else a[0]
            old = None if b is None else b[0]
            if new == old:
                continue
            for advisory_id in self.by_package.get(package, ()):
                # Unless one of the two versions is inside a range the
                # advisory has had, it holds in neither case and nothing moves.
                if any(
                    key is not None and inside(key, entry[4])
                    for entry in self.defs.get(advisory_id, ())
                    for key in (new, old)
                ):
                    changed.append(advisory_id)
        return changed

    def _diff(self, index):
        """advisory -> (runs before, runs after) for what a scan that reaches
        back changed. Worked out when first needed."""
        diff = self._diffs.get(index)
        if diff is None:
            _, seq, _, deployment_id = self.rewrites[index]
            diff = {}
            for advisory_id in self._reached(deployment_id, seq):
                before = self._pair_runs(deployment_id, advisory_id, seq)
                after = self._pair_runs(deployment_id, advisory_id, seq + 1)
                if before != after:
                    diff[advisory_id] = (before, after)
            self._keep_diff(index, diff)
        return diff

    def _keep_diff(self, index, diff):
        if len(self._diffs) >= _DIFFS:
            self._diffs.clear()
        self._diffs[index] = diff

    def full(self):
        """Whether the fill has kept as much as it should."""
        return len(self._diffs) >= _FILL_DIFFS or len(self._pairs) >= _FILL_PAIRS

    def _flag_runs(self, index):
        """[(deployment, runs)] of a flagged advisory, before it was flagged.

        Only deployments that have run its package can have been exposed, and
        this is the same whichever day is read, so it is worked out once.
        """
        cached = self._flag_cache.get(index)
        if cached is None:
            _, seq, _, advisory_id = self.rewrites[index]
            package = self.advisories[advisory_id]["package"]
            cached = []
            for deployment_id in self._runners.get(package, ()):
                runs = self._pair_runs(deployment_id, advisory_id, seq)
                if runs:
                    cached.append((deployment_id, runs))
            self._flag_cache[index] = cached
        return cached

    def warm(self, index, progress=None):
        """One small step towards working out what reading the past before
        a rewrite will need: what to pass in next time, or None when done."""
        what, seq, _, key = self.rewrites[index]
        if what == "scan":
            if index in self._diffs:
                return None
            if progress is None:
                progress = [self._reached(key, seq), 0, {}]
            found, position, diff = progress
            for advisory_id in found[position:position + _STEP]:
                before = self._pair_runs(key, advisory_id, seq)
                after = self._pair_runs(key, advisory_id, seq + 1)
                if before != after:
                    diff[advisory_id] = (before, after)
            progress[1] = position + _STEP
            if progress[1] >= len(found):
                self._keep_diff(index, diff)
                return None
            return progress
        if index in self._flag_cache:
            return None
        if progress is None:
            package = self.advisories[key]["package"]
            progress = [sorted(self._runners.get(package, ())), 0, []]
        found, position, runs = progress
        for deployment_id in found[position:position + _STEP]:
            pair = self._pair_runs(deployment_id, key, seq)
            if pair:
                runs.append((deployment_id, pair))
        progress[1] = position + _STEP
        if progress[1] >= len(found):
            self._flag_cache[index] = runs
            return None
        return progress

    def derive(self, deployment_id, c=None):
        """advisory -> its runs of exposure, from the requests accepted before c."""
        c = self._norm(c)
        cached = self._derived.get((deployment_id, c))
        if cached is not None:
            return cached
        scans = [e for e in self.scan_log.get(deployment_id, ()) if e[1] < c]
        packages = set()
        for entry in scans:
            packages.update(self._scan_packages(entry))
        result = {}
        for package in packages:
            for advisory_id in self.by_package.get(package, ()):
                defs = [d for d in self.defs.get(advisory_id, ()) if d[1] < c]
                if defs:
                    runs = self._runs(scans, defs, package)
                    if runs:
                        result[advisory_id] = runs
        for advisory_id, runs in result.items():
            self._seed(deployment_id, advisory_id, runs)
        if len(self._derived) >= _DERIVED:
            self._derived.clear()
        self._derived[(deployment_id, c)] = result
        return result

    @staticmethod
    def _open_in(runs, day):
        for start, end in runs:
            if start <= day and (end is None or end > day):
                return start
        return None

    def derive_open(self, deployment_id, day, c=None):
        """advisory -> opening day, for what was open at the end of `day`."""
        found = {}
        for advisory_id, runs in self.derive(deployment_id, c).items():
            opened = self._open_in(runs, day)
            if opened is not None:
                found[advisory_id] = opened
        return found

    def _criticality_at(self, deployment_id, day):
        index = max(bisect_right(self.change_days[deployment_id], day) - 1, 0)
        return self.change_log[deployment_id][index][0]

    def _severity_at(self, advisory_id, day):
        defs = self.defs[advisory_id]
        for entry in reversed(defs):
            if entry[0] <= day and entry[2] != "w":
                return entry[5]
        return defs[0][5]

    def _accepted_until(self, deployment_id, advisory_id, day, c=None):
        """The highest `until` of the acceptances covering `day`, or None."""
        c = self._norm(c)
        best = None
        for start, until, seq in self.accepts.get((deployment_id, advisory_id), ()):
            if seq < c and start <= day <= until and (best is None or until > best):
                best = until
        return best

    def _exploited_at(self, advisory_id, day, c=None):
        flag = self.flags.get(advisory_id)
        return flag is not None and flag[0] < self._norm(c) and flag[1] <= day

    def open_at(self, deployment_id, advisory_id, day):
        """The opening day if the exposure was open at the end of `day`, from
        the rows: what was known when that day closed."""
        current = self.exposures.get(deployment_id, {}).get(advisory_id)
        if current is not None and current <= day:
            return current
        intervals = self._closed.get(deployment_id, {}).get(advisory_id)
        if intervals:
            index = bisect_left(intervals, (day + 1,)) - 1
            if index >= 0:
                opened, closed = intervals[index]
                if day < closed:
                    return opened
        return None

    def open_run_at(self, deployment_id, advisory_id, day, c=None):
        if self._special(deployment_id, day):
            return self._open_in(self._pair_runs(deployment_id, advisory_id, c), day)
        return self.open_at(deployment_id, advisory_id, day)

    def ids_at(self, deployment_id, day, c=None, ecosystem=None):
        """Like open_ids, at the end of a closed day, as known before c."""
        if self._special(deployment_id, day):
            found = self.derive_open(deployment_id, day, c)
            return sorted(
                a for a in found
                if ecosystem is None or self.advisories[a]["package"][0] == ecosystem
            )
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

    def open_map(self, deployment_id, day, c=None):
        """advisory -> opening day, for everything open at the end of `day`."""
        if self._special(deployment_id, day):
            return self.derive_open(deployment_id, day, c)
        found = {}
        for advisory_id in self.ids_at(deployment_id, day):
            found[advisory_id] = self.open_at(deployment_id, advisory_id, day)
        return found

    def record_at(self, deployment_id, day=None, c=None):
        """A deployment's record now, or as it stood at the end of `day`."""
        current = self.deployments[deployment_id]
        if day is None:
            return current
        c = self._norm(c)
        log = self.scan_log.get(deployment_id, ())
        index = bisect_left(log, (day + 1,), key=lambda e: (e[0],)) - 1
        while index >= 0 and log[index][1] >= c:
            index -= 1
        entry = log[index] if index >= 0 else None
        changes = max(bisect_right(self.change_days[deployment_id], day) - 1, 0)
        key = (deployment_id, id(entry), changes)
        record = self._records.get(key)
        if record is None:
            criticality, windows = self.change_log[deployment_id][changes]
            record = {
                "team_id": current["team_id"],
                "criticality": criticality,
                "windows": windows,
                "packages": {} if entry is None else self._scan_packages(entry),
                "last_scan_day": None if entry is None else entry[0],
                "entry": entry,  # keeps the entry alive, so its id stays unique
            }
            if len(self._records) >= _CACHED:
                self._records.clear()
            self._records[key] = record
        return record

    def _summarize(self, deployment_id, opened_map, day, c):
        """(open, exploited, overdue, risk) of a deployment's exposures on a day."""
        criticality = self._criticality_at(deployment_id, day)
        total = exploited = late = risk = 0
        for advisory_id, opened in opened_map.items():
            severity = self._severity_at(advisory_id, day)
            known = self._exploited_at(advisory_id, day, c)
            total += 1
            exploited += known
            if self._accepted_until(deployment_id, advisory_id, day, c) is not None:
                continue
            weight = criticality * severity * (10 if known else 1)
            if day > opened + fix_days(severity):
                late += 1
                weight *= 5
            risk += weight
        return total, exploited, late, risk

    def _delta(self, index, day):
        """What a change that reaches back made of the summary of a day."""
        cached = self._deltas.get((index, day))
        if cached is None:
            kind, seq, since, key = self.rewrites[index]
            if kind == "scan":
                # Only what this scan changed: the rest is in both sums.
                old, new = {}, {}
                for advisory_id, (runs_before, runs_after) in self._diff(index).items():
                    opened = self._open_in(runs_before, day)
                    if opened is not None:
                        old[advisory_id] = opened
                    opened = self._open_in(runs_after, day)
                    if opened is not None:
                        new[advisory_id] = opened
                before = self._summarize(key, old, day, seq)
                after = self._summarize(key, new, day, seq + 1)
                cached = tuple(a - b for a, b in zip(after, before))
            else:
                severity = self._severity_at(key, day)
                count = risk = 0
                for deployment_id, runs in self._flag_runs(index):
                    opened = self._open_in(runs, day)
                    if opened is None:
                        continue
                    count += 1
                    if self._accepted_until(deployment_id, key, day, seq) is not None:
                        continue
                    weight = self._criticality_at(deployment_id, day) * severity
                    if day > opened + fix_days(severity):
                        weight *= 5
                    risk += 9 * weight
                cached = (0, count, 0, risk)
            if len(self._deltas) >= _CACHED:
                self._deltas.clear()
            self._deltas[(index, day)] = cached
        return cached

    def _past_summary(self, day, c):
        """The row of the last day closed at or before `day`, with what has
        reached back into it since, among the requests accepted before c."""
        c = self._norm(c)
        total, exploited, weight, fix_bys, counts, weights, held = self._day_totals[
            bisect_right(self._total_days, day) - 1
        ]
        late = bisect_left(fix_bys, day)  # how many of these days have passed
        overdue = counts[late - 1] if late else 0
        # An overdue exposure weighs five times as much: four times extra.
        risk = weight + (4 * weights[late - 1] if late else 0)
        for until, fix_by, number, part in held:
            if until < day:  # the acceptance has run out since the row
                risk += part
                if fix_by < day:
                    overdue += number
                    risk += 4 * part
        closed_by = self.cutoff(day)
        for index, (_, seq, since, _) in enumerate(self.rewrites):
            if since <= day and closed_by <= seq < c:
                d_total, d_exploited, d_overdue, d_risk = self._delta(index, day)
                total += d_total
                exploited += d_exploited
                overdue += d_overdue
                risk += d_risk
        return {
            "day": day,
            "open_exposures": total,
            "overdue": overdue,
            "exploited_open": exploited,
            "risk": risk,
        }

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
            "amended_day": a["amended_day"],
            "withdrawn_day": a["withdrawn_day"],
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

    def exposure_view(self, deployment_id, advisory_id, as_of=None, c=None):
        """An open exposure, or one open at the end of `as_of`, as known before c."""
        advisory = self.advisories[advisory_id]
        package = advisory["package"]
        if as_of is None:
            day = self.day
            opened = self.exposures[deployment_id][advisory_id]
            record = self.deployments[deployment_id]
            severity = advisory["severity"]
            exploited = advisory["exploited_day"] is not None
            accepted = self._accepted_until(deployment_id, advisory_id, day)
        else:
            day = as_of
            opened = self.open_run_at(deployment_id, advisory_id, day, c)
            record = self.record_at(deployment_id, day, c)
            severity = self._severity_at(advisory_id, day)
            exploited = self._exploited_at(advisory_id, day, c)
            accepted = self._accepted_until(deployment_id, advisory_id, day, c)
        fix_by = opened + fix_days(severity)
        return {
            "deployment_id": deployment_id,
            "advisory_id": advisory_id,
            "ecosystem": package[0],
            "package": package[1],
            "version": record["packages"][package][1],
            "via": self._via_of(record)[package],
            "opened_day": opened,
            "fix_by": fix_by,
            "exploited": exploited,
            "overdue": accepted is None and day > fix_by,
            "accepted_until": accepted,
        }

    def summary(self, as_of=None, c=None):
        if as_of is not None and as_of < self.day:
            return self._past_summary(as_of, c)
        total = overdue = exploited = risk = 0
        day = self.day
        for deployment_id in self.exposures:
            count, known, weights, by_fix, _ = self._group_of(deployment_id)
            criticality = self.deployments[deployment_id]["criticality"]
            total += count
            exploited += known
            risk += weights * criticality
            for fix_by, (number, part) in by_fix.items():
                if fix_by < day:
                    overdue += number
                    risk += 4 * part * criticality
        return {
            "day": day,
            "open_exposures": total,
            "overdue": overdue,
            "exploited_open": exploited,
            "risk": risk,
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
            if a["withdrawn_day"] is None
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
                        "opened_day": open_[advisory_id],
                        "fix_by": open_[advisory_id]
                        + fix_days(self.advisories[advisory_id]["severity"]),
                        "accepted": [
                            (start, until)
                            for start, until, _ in self.accepts.get((deployment_id, advisory_id), ())
                        ],
                    }
                    for advisory_id in self.open_ids(deployment_id)
                ]
            exposures += rows
        return deployments, releases, advisories, exposures
