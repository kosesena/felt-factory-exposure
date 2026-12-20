"""The fleet model: what runs, what is released and published, what is exposed.

State changes only through apply(event). Events are validated before they are
built, so the same events replayed from the journal give the same state.

A package is the tuple (ecosystem, name). Versions are compared by their keys
(see versions.py) and shown as the request that gave them wrote them.
"""

import json

from app import validate as v
from app.versions import ECOSYSTEMS, ecosystem_of, parse

RESET_FIELDS = ("teams", "deployments", "feed_token", "scanner_token", "ops_token")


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


def upgrade_stage1(data):
    """A stage-1 snapshot in this stage's shape: every package is plain."""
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


class State:
    def __init__(self):
        self.day = 0
        self.teams = []
        self.deployments = {}  # packages: {package: (key, text)}
        self.order = []        # deployment ids, sorted
        self.tokens = {}       # current token -> caller
        self.current = {}      # caller -> current token
        self.held = set()      # every token any caller holds or has held
        self.releases = {}     # package -> {key: (text, release day, yanked)}
        self.advisories = {}
        self.by_package = {}   # package -> [advisory id]
        self.exposures = {}    # deployment id -> {advisory id: (opened_day, fix_by)}
        self.plans = {}        # day -> (slots, upgrades)
        # Per-deployment caches: there can be 180,000 open exposures, too many
        # to walk on every request.
        self._totals = {}      # deployment id -> see _totals_of
        self._inputs = {}      # deployment id -> exposure rows for the planner
        self._sorted = {}      # deployment id -> see open_ids
        # JSON text of the large parts of a snapshot, serialized once.
        self._deployment_text = {}
        self._exposure_text = {}
        self._release_text = {}  # (package, key) -> row
        self._plan_text = []

    # -- construction -----------------------------------------------------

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
            state.deployments[deployment_id] = {
                "team_id": team_id,
                "criticality": v.integer(item["criticality"], 1, 5),
                "windows": v.windows(item["windows"]),
                "packages": {},
                "last_scan_day": None,
                "freezes": [],
            }

        claim("feed", body["feed_token"])
        claim("scanner", body["scanner_token"])
        claim("ops", body["ops_token"])
        state.order = sorted(state.deployments)
        return state

    def snapshot_text(self):
        """The whole state as JSON text, which from_snapshot reads back."""
        for deployment_id, d in self.deployments.items():
            if deployment_id not in self._deployment_text:
                self._deployment_text[deployment_id] = _dumps([
                    deployment_id,
                    d["team_id"],
                    d["criticality"],
                    d["windows"],
                    [[e, n, text] for (e, n), (_, text) in d["packages"].items()],
                    d["last_scan_day"],
                    d["freezes"],
                ])
        for deployment_id, open_ in self.exposures.items():
            if deployment_id not in self._exposure_text:
                self._exposure_text[deployment_id] = _dumps([
                    [deployment_id, advisory_id, opened, fix_by]
                    for advisory_id, (opened, fix_by) in open_.items()
                ])[1:-1]
        small = _dumps({
            "day": self.day,
            "teams": self.teams,
            "current": [[c, t] for c, t in self.current.items()],
            "held": sorted(self.held),
            "advisories": [self.advisory_view(a) for a in self.advisories],
        })
        return '%s,"deployments":[%s],"releases":[%s],"exposures":[%s],"plans":[%s]}' % (
            small[:-1],
            ",".join(self._deployment_text[d] for d in self.deployments),
            ",".join(self._release_text.values()),
            ",".join(filter(None, (self._exposure_text[d] for d in self.exposures))),
            ",".join(self._plan_text),
        )

    def _set_release(self, package, key, text, day, yanked):
        self.releases.setdefault(package, {})[key] = (text, day, yanked)
        self._release_text[(package, key)] = _dumps([*package, text, day, yanked])

    def _add_plan(self, day, slots, upgrades):
        self.plans[day] = (slots, upgrades)
        self._plan_text.append(_dumps([day, slots, upgrades]))

    @classmethod
    def from_snapshot(cls, data):
        state = cls()
        state.day = data["day"]
        state.teams = list(data["teams"])
        for row in data["deployments"]:
            deployment_id, team_id, criticality, days, packages, scanned, freezes = row
            state.deployments[deployment_id] = {
                "team_id": team_id,
                "criticality": criticality,
                "windows": days,
                "packages": {(e, n): (parse(e, text), text) for e, n, text in packages},
                "last_scan_day": scanned,
                "freezes": [tuple(freeze) for freeze in freezes],
            }
        state.order = sorted(state.deployments)
        for caller, token in data["current"]:
            state._give_token(caller, token)
        state.held.update(data["held"])
        for ecosystem, name, text, day, yanked in data["releases"]:
            state._set_release((ecosystem, name), parse(ecosystem, text), text, day, yanked)
        for item in data["advisories"]:
            state._store_advisory(item)
        for deployment_id, advisory_id, opened, fix_by in data["exposures"]:
            state.exposures.setdefault(deployment_id, {})[advisory_id] = (opened, fix_by)
        for day, slots, upgrades in data["plans"]:
            state._add_plan(day, slots, upgrades)
        return state

    # -- changes ----------------------------------------------------------

    def apply(self, event):
        getattr(self, "_apply_" + event["type"])(event)
        self.day = max(self.day, event["day"])

    def _exposures_changed(self, deployment_id):
        self._totals.pop(deployment_id, None)
        self._inputs.pop(deployment_id, None)
        self._sorted.pop(deployment_id, None)
        self._exposure_text.pop(deployment_id, None)

    def _store_advisory(self, item):
        advisory_id = item["advisory_id"]
        package = (item["ecosystem"], item["package"])
        texts = [(r["introduced"], r["fixed"]) for r in item["ranges"]]
        self.advisories[advisory_id] = {
            "package": package,
            "range_texts": texts,
            "ranges": [
                tuple(None if t is None else parse(package[0], t) for t in pair)
                for pair in texts
            ],
            "severity": item["severity"],
            "likelihood": item["likelihood"],
            "published_day": item["published_day"],
            "exploited_day": item["exploited_day"],
        }
        self.by_package.setdefault(package, []).append(advisory_id)

    def _apply_release(self, event):
        package = (ecosystem_of(event), event["package"])
        text = event["version"]
        self._set_release(package, parse(package[0], text), text, event["day"], False)

    def _apply_yank(self, event):
        package = (ecosystem_of(event), event["package"])
        key = parse(package[0], event["version"])
        text, day, _ = self.releases[package][key]
        self._set_release(package, key, text, day, True)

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

    def _apply_scan(self, event):
        day = event["day"]
        deployment_id = event["deployment_id"]
        deployment = self.deployments[deployment_id]
        packages = {}
        for item in event["packages"]:
            ecosystem = ecosystem_of(item)
            text = item["version"]
            packages[(ecosystem, item["package"])] = (parse(ecosystem, text), text)
        deployment["packages"] = packages
        deployment["last_scan_day"] = day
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
        self.exposures[deployment_id] = after
        self._exposures_changed(deployment_id)
        self._deployment_text.pop(deployment_id, None)

    def _apply_change(self, event):
        deployment = self.deployments[event["deployment_id"]]
        for name in ("criticality", "windows"):
            if name in event:
                deployment[name] = event[name]
        self._deployment_text.pop(event["deployment_id"], None)

    def _apply_freeze(self, event):
        deployment_id = event["deployment_id"]
        self.deployments[deployment_id]["freezes"].append((event["from"], event["until"]))
        self._deployment_text.pop(deployment_id, None)

    def _apply_token(self, event):
        self._give_token(event["caller"], event["token"])

    def _apply_plan(self, event):
        self._add_plan(event["day"], event["slots"], event["upgrades"])

    # -- views ------------------------------------------------------------

    def release_text(self, package, key):
        return self.releases[package][key][0]

    def deployment_view(self, deployment_id):
        d = self.deployments[deployment_id]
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

    def exposure_view(self, deployment_id, advisory_id):
        opened, fix_by = self.exposures[deployment_id][advisory_id]
        advisory = self.advisories[advisory_id]
        package = advisory["package"]
        return {
            "deployment_id": deployment_id,
            "advisory_id": advisory_id,
            "ecosystem": package[0],
            "package": package[1],
            "version": self.deployments[deployment_id]["packages"][package][1],
            "opened_day": opened,
            "fix_by": fix_by,
            "exploited": advisory["exploited_day"] is not None,
            "overdue": self.day > fix_by,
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

    def summary(self):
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
            package: [(key, day, yanked) for key, (_, day, yanked) in sorted(known.items())]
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
