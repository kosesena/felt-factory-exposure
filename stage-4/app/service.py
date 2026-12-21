"""Routing and the operations of the API.

Every request is checked in the order of section 4: token, permission, ids in
the path, body, repeated key, stale_time, then the state it needs.
"""

import hashlib
import json
import re
import threading
import time
from bisect import bisect_right
from urllib.parse import parse_qs, unquote

from app import validate as v
from app.planner import plan_upgrades
from app.state import State
from app.store import dumps
from app.versions import ECOSYSTEMS, ecosystem_of, parse

_LIMIT = re.compile(r"[0-9]{1,9}")
_DAY = re.compile(r"[0-9]{1,4000}")
EXPORT_INTERVAL = 0.1  # seconds between export builds, at least
LATE_SCAN_DAYS = 14    # how many days before the highest a scan may be dated
WARM_SLICE = 0.003     # seconds of work at a time, in the fill after a restart
WARM_PAUSE = 0.001     # seconds between slices, for requests to take the lock
# The fill stops when its time is up, however much is left: what it has not
# reached is worked out when first read.
STARTUP_FILL = 20.0    # seconds for the fill after a restart
IMPORT_BUDGET = 8.0    # seconds from an import's arrival to the end of its fill


def _reject_constant(name):
    raise ValueError(name)


def parse_json(raw):
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise v.invalid("malformed JSON body") from None


def _params(query):
    """Query parameters; of a repeated one, the first."""
    return {k: values[0] for k, values in parse_qs(query, keep_blank_values=True).items()}


def _header_text(value):
    """Header bytes arrive as latin-1; tokens are JSON (Unicode) strings."""
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


# -- bodies: syntax only, no state --------------------------------------

def _day(body):
    return v.integer(body["day"], 0)


def _package_version(item):
    """Check the name, ecosystem and version of one package entry."""
    v.matching(item["package"], v.NAME)
    parse(ecosystem_of(item), item["version"])


def _range(item, ecosystem):
    v.fields(item, ("introduced", "fixed"))
    introduced, fixed = (
        None if item[name] is None else parse(ecosystem, item[name])
        for name in ("introduced", "fixed")
    )
    if introduced is not None and fixed is not None and introduced >= fixed:
        raise v.invalid("introduced must be older than fixed")


def _release_body(body):
    v.fields(body, ("package", "version", "day"), ("ecosystem", "requires"))
    _package_version(body)
    _day(body)
    if "requires" in body:
        requires = v.array(body["requires"])
        if len(requires) > 10:
            raise v.invalid("at most 10 requirements")
        ecosystem = ecosystem_of(body)
        named = {body["package"]}  # a release cannot require its own package
        for item in requires:
            v.fields(item, ("package", "range"))
            name = v.matching(item["package"], v.NAME)
            if name in named:
                raise v.invalid("a requirement names another package, once")
            named.add(name)
            _range(item["range"], ecosystem)


def _yank_body(body):
    v.fields(body, ("package", "version", "day"), ("ecosystem",))
    _package_version(body)
    _day(body)


def _advisory_body(body):
    v.fields(
        body,
        ("advisory_id", "package", "ranges", "severity", "likelihood", "day"),
        ("ecosystem",),
    )
    v.matching(body["advisory_id"], v.ID)
    v.matching(body["package"], v.NAME)
    ecosystem = ecosystem_of(body)
    _ranges(body, ecosystem)
    v.integer(body["severity"], 0, 100)
    v.integer(body["likelihood"], 0, 1000)
    _day(body)


def _exploited_body(body):
    v.fields(body, ("day",), ("since",))
    day = _day(body)
    if "since" in body:
        v.integer(body["since"], 0, day)


def _ranges(body, ecosystem):
    ranges = v.array(body["ranges"])
    if not 1 <= len(ranges) <= 10:
        raise v.invalid("1 to 10 ranges")
    for item in ranges:
        _range(item, ecosystem)


def _amend_body(body, ecosystem="plain"):
    v.fields(body, ("day",), ("ranges", "severity"))
    _day(body)
    if "ranges" not in body and "severity" not in body:
        raise v.invalid("nothing to amend")
    if "ranges" in body:
        _ranges(body, ecosystem)
    if "severity" in body:
        v.integer(body["severity"], 0, 100)


def _withdraw_body(body):
    v.fields(body, ("day",))
    _day(body)


def _acceptance_body(body):
    v.fields(body, ("deployment_id", "advisory_id", "until", "day"))
    v.matching(body["deployment_id"], v.ID)
    v.matching(body["advisory_id"], v.ID)
    v.integer(body["until"], _day(body))


def _scan_body(body):
    v.fields(body, ("day", "packages"))
    _day(body)
    seen = set()
    for item in v.array(body["packages"]):
        v.fields(item, ("package", "version"), ("ecosystem",))
        _package_version(item)
        package = (ecosystem_of(item), item["package"])
        if package in seen:
            raise v.invalid("package listed twice")
        seen.add(package)


def _change_body(body):
    v.fields(body, ("day",), ("criticality", "windows"))
    _day(body)
    if "criticality" not in body and "windows" not in body:
        raise v.invalid("nothing to change")
    if "criticality" in body:
        v.integer(body["criticality"], 1, 5)
    if "windows" in body:
        v.windows(body["windows"])


def _freeze_body(body):
    v.fields(body, ("deployment_id", "from", "until", "day"))
    v.matching(body["deployment_id"], v.ID)
    day = _day(body)
    v.integer(body["until"], v.integer(body["from"], day))


def _token_body(body):
    v.fields(body, ("token", "day"), ("role", "team_id"))
    if ("role" in body) == ("team_id" in body):
        raise v.invalid("exactly one of role and team_id")
    if "role" in body:
        if body["role"] not in ("feed", "scanner"):
            raise v.invalid("role is feed or scanner")
    else:
        v.matching(body["team_id"], v.ID)
    v.text(body["token"])
    _day(body)


def _plan_body(body):
    v.fields(body, ("day", "slots"))
    _day(body)
    v.integer(body["slots"], 0, 1000)


# -- operations: state checks, then the event ---------------------------
# Each takes (state, subject, body), the subject being the id in the path or,
# where the path has none, the caller. It returns (status, event, render);
# render runs after the event applies.

def _conflict(code):
    return v.ApiError(409, code, code.replace("_", " "))


def _release(state, subject, body):
    ecosystem = ecosystem_of(body)
    package = (ecosystem, body["package"])
    if parse(ecosystem, body["version"]) in state.releases.get(package, ()):
        raise _conflict("already_released")
    event = {"type": "release", **body}
    view = {
        "ecosystem": ecosystem,
        "package": body["package"],
        "version": body["version"],
        "day": body["day"],
        "requires": body.get("requires", []),
    }
    return 201, event, lambda: {"release": view}


def _yank(state, subject, body):
    ecosystem = ecosystem_of(body)
    package = (ecosystem, body["package"])
    release = state.releases.get(package, {}).get(parse(ecosystem, body["version"]))
    if release is None:
        raise _conflict("unknown_release")
    text, yanked = release[0], release[2]
    if yanked:
        raise _conflict("already_yanked")
    event = {"type": "yank", **body}
    view = {
        "ecosystem": ecosystem,
        "package": body["package"],
        "version": text,
        "day": body["day"],
    }
    return 200, event, lambda: {"yank": view}


def _advisory(state, subject, body):
    advisory_id = body["advisory_id"]
    if advisory_id in state.advisories:
        raise _conflict("already_exists")
    event = {"type": "advisory", **body}
    return 201, event, lambda: {"advisory": state.advisory_view(advisory_id)}


def _exploited(state, advisory_id, body):
    advisory = state.advisories[advisory_id]
    if advisory["withdrawn_day"] is not None:
        raise _conflict("withdrawn")
    if advisory["exploited_day"] is not None:
        raise _conflict("already_exploited")
    since = body.get("since", body["day"])
    if since < advisory["published_day"]:
        raise _conflict("before_publication")
    event = {"type": "exploited", "advisory_id": advisory_id, "day": body["day"], "since": since}
    return 200, event, lambda: {"advisory": state.advisory_view(advisory_id)}


def _amend(state, advisory_id, body):
    if state.advisories[advisory_id]["withdrawn_day"] is not None:
        raise _conflict("withdrawn")
    event = {"type": "amend", "advisory_id": advisory_id, **body}
    return 200, event, lambda: {"advisory": state.advisory_view(advisory_id)}


def _withdraw(state, advisory_id, body):
    if state.advisories[advisory_id]["withdrawn_day"] is not None:
        raise _conflict("withdrawn")
    event = {"type": "withdraw", "advisory_id": advisory_id, "day": body["day"]}
    return 200, event, lambda: {"advisory": state.advisory_view(advisory_id)}


def _scan(state, deployment_id, body):
    for item in body["packages"]:
        ecosystem = ecosystem_of(item)
        package = (ecosystem, item["package"])
        if parse(ecosystem, item["version"]) not in state.releases.get(package, ()):
            raise _conflict("unknown_release")
    event = {"type": "scan", "deployment_id": deployment_id, **body}
    return 200, event, lambda: {"deployment": state.deployment_view(deployment_id)}


def _change(state, deployment_id, body):
    event = {"type": "change", "deployment_id": deployment_id, **body}
    return 200, event, lambda: {"deployment": state.deployment_view(deployment_id)}


def _owns(state, caller, deployment_id):
    """Whether the caller may see this deployment at all."""
    deployment = state.deployments.get(deployment_id)
    return deployment is not None and (
        caller == "ops" or caller == "team:" + deployment["team_id"]
    )


def _freeze(state, caller, body):
    if not _owns(state, caller, body["deployment_id"]):
        raise v.not_found()
    event = {"type": "freeze", **body}
    view = {name: body[name] for name in ("deployment_id", "from", "until", "day")}
    return 201, event, lambda: {"freeze": view}


def _acceptance(state, caller, body):
    if not _owns(state, caller, body["deployment_id"]):
        raise v.not_found()
    if body["advisory_id"] not in state.exposures.get(body["deployment_id"], ()):
        raise _conflict("not_exposed")
    event = {"type": "acceptance", **body}
    view = {
        "deployment_id": body["deployment_id"],
        "advisory_id": body["advisory_id"],
        "from": body["day"],
        "until": body["until"],
    }
    return 201, event, lambda: {"acceptance": view}


def _token(state, subject, body):
    if "role" in body:
        name, caller = "role", body["role"]
    else:
        name, caller = "team_id", "team:" + body["team_id"]
        if caller not in state.current:
            raise v.not_found()
    if body["token"] in state.held:
        raise _conflict("token_taken")
    event = {"type": "token", "caller": caller, "token": body["token"], "day": body["day"]}
    return 200, event, lambda: {"token": {name: body[name], "day": body["day"]}}


def _plan(state, subject, body):
    """Only whether the plan can be accepted; Service searches it afterwards."""
    if body["day"] in state.plans or body["day"] in state.pending:
        raise _conflict("already_planned")
    return 201, None, None


class _Flight:
    """A plan being searched; retries of its key wait for `result`."""

    def __init__(self):
        self.done = threading.Event()
        self.result = None


class Service:
    """A plan can take long to search, so it is searched without the lock.

    It takes effect when accepted: under the lock the request is checked, the
    planner's inputs are copied and the acceptance is stored, so the day counts
    as planned and as the highest day at once. Every later request is answered
    as coming after the plan, which changes nothing they could read besides
    that. The response follows when the search ends. After a kill, an import or
    a failed search, the plan is searched again from the state it was accepted
    in.
    """

    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.export_lock = threading.Lock()  # one build at a time; taken first
        self.next_build = 0.0
        self.flights = {}  # (caller, key) -> _Flight
        # (method, path pattern, roles, kind of id in the path, handler)
        self.routes = [
            ("POST", ("tokens",), ("ops",), None, (_token_body, _token)),
            ("POST", ("releases",), ("feed",), None, (_release_body, _release)),
            ("POST", ("yanks",), ("feed",), None, (_yank_body, _yank)),
            ("POST", ("advisories",), ("feed",), None, (_advisory_body, _advisory)),
            ("GET", ("advisories", None), ("ops",), "advisory", self._get_advisory),
            ("POST", ("advisories", None, "exploited"), ("feed",), "advisory",
             (_exploited_body, _exploited)),
            ("POST", ("advisories", None, "amendments"), ("feed",), "advisory",
             (_amend_body, _amend)),
            ("POST", ("advisories", None, "withdrawal"), ("feed",), "advisory",
             (_withdraw_body, _withdraw)),
            ("POST", ("acceptances",), ("team", "ops"), None, (_acceptance_body, _acceptance)),
            ("GET", ("deployments", None), ("team", "ops"), "deployment",
             self._get_deployment),
            ("POST", ("deployments", None, "scans"), ("scanner",), "deployment",
             (_scan_body, _scan)),
            ("POST", ("deployments", None, "changes"), ("ops",), "deployment",
             (_change_body, _change)),
            ("POST", ("freezes",), ("team", "ops"), None, (_freeze_body, _freeze)),
            ("GET", ("exposures",), ("team", "ops"), None, self._get_exposures),
            ("POST", ("plans",), ("ops",), None, (_plan_body, _plan)),
            ("GET", ("summary",), ("ops",), None, self._get_summary),
        ]
        self.resume_pending()
        self.warm(time.monotonic() + STARTUP_FILL)

    def warm(self, deadline):
        """Work out what reading the past will need, before the first read,
        until `deadline` or until enough is kept.

        This is done at startup and during an import, a few milliseconds at a
        time under the lock with a pause between, so that requests meanwhile
        wait only for one slice, and the lock is not held back from them. The
        latest changes come first: recent days are read the most.
        """
        generation = self.store.generation
        index = None
        progress = None
        while time.monotonic() < deadline:
            with self.lock:
                state = self.store.state
                if self.store.generation != generation:
                    return
                if index is None:
                    index = len(state.rewrites) - 1
                slice_end = time.perf_counter() + WARM_SLICE
                while index >= 0 and time.perf_counter() < slice_end:
                    if state.full():
                        return
                    progress = state.warm(index, progress)
                    if progress is None:
                        index -= 1
                if index < 0:
                    return
            time.sleep(WARM_PAUSE)

    def handle(self, method, target, authorization, key, raw):
        """Return (status, response bytes)."""
        try:
            return self._handle(method, target, authorization, key, raw)
        except v.ApiError as error:
            return error.status, dumps(error.body()).encode("ascii")

    def _handle(self, method, target, authorization, key, raw):
        path, _, query = target.partition("?")
        parts = tuple(unquote(part) for part in path.split("/")[1:])

        if method == "GET" and parts == ("health",):
            return 200, b'{"status":"ok"}'
        if method == "POST" and parts == ("_test", "reset"):
            state = State.from_reset(parse_json(raw))
            with self.lock:
                self.store.replace(state, [])
                self.flights.clear()  # their plans belong to the old state
            return 204, b""
        if method == "GET" and parts == ("_test", "export"):
            return 200, self._export()
        if method == "POST" and parts == ("_test", "import"):
            arrived = time.monotonic()
            document = parse_json(raw)
            with self.lock:
                self.store.import_document(document)
                self.flights.clear()
            self.resume_pending()
            self.warm(arrived + IMPORT_BUDGET)
            return 204, b""

        for route_method, pattern, roles, id_kind, handler in self.routes:
            if (
                route_method == method
                and len(pattern) == len(parts)
                and all(want is None or want == got for want, got in zip(pattern, parts))
            ):
                break
        else:
            raise v.not_found()

        with self.lock:
            caller = self._authenticate(authorization)
            if caller.partition(":")[0] not in roles:
                raise v.ApiError(403, "forbidden", "not allowed")
            path_id = parts[1] if id_kind else None
            if method == "GET":
                return 200, dumps(handler(caller, path_id, query)).encode("ascii")
            outcome = self._post(caller, parts, id_kind, path_id, handler, key, raw)
        # A plan's search, or the wait for one, happens without the lock.
        return outcome() if callable(outcome) else outcome

    def _export(self):
        arrived = self.store.builds  # before any waiting
        document = self.store.shared_export(arrived)
        if document is None:
            with self.export_lock:
                document = self.store.shared_export(arrived)
                if document is None:
                    # Spacing the builds leaves time for other requests while
                    # many clients export a state that keeps changing.
                    time.sleep(max(0.0, self.next_build - time.monotonic()))
                    self.next_build = time.monotonic() + EXPORT_INTERVAL
                    with self.lock:
                        captured = self.store.capture()
                    document = self.store.build(captured)
        return document

    def _authenticate(self, authorization):
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() == "bearer":
            caller = self.store.state.tokens.get(_header_text(token.strip()))
            if caller is not None:
                return caller
        raise v.ApiError(401, "unauthenticated", "missing or unknown token")

    def _post(self, caller, parts, id_kind, path_id, handler, key, raw):
        state = self.store.state
        check_body, operate = handler
        route = "/".join(parts)

        missing = None
        if id_kind == "deployment" and path_id not in state.deployments:
            raise v.not_found()
        if id_kind == "advisory" and path_id not in state.advisories:
            missing = v.not_found()

        try:
            if key is None or not 1 <= len(key) <= 200:
                raise v.invalid("Idempotency-Key of 1 to 200 characters required")
            body = parse_json(raw)
            if check_body is _amend_body and not missing:
                check_body(body, state.advisories[path_id]["package"][0])
            else:
                check_body(body)
        except v.ApiError:
            if missing:
                raise missing from None
            raise

        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode("ascii")).hexdigest()
        earlier = self.store.replies.get((caller, key))
        if earlier is not None:
            if missing:
                raise missing
            earlier_route, earlier_digest, status, response = earlier
            if (earlier_route, earlier_digest) != (route, digest):
                raise _conflict("idempotency_key_reuse")
            return status, response.encode("ascii")

        for record in state.pending.values():
            if (record["caller"], record["key"]) == (caller, key):
                if missing:
                    raise missing
                if (record["route"], record["digest"]) != (route, digest):
                    raise _conflict("idempotency_key_reuse")
                flight = self.flights.get((caller, key))
                return self._resume(record) if flight is None else self._wait(flight)

        event = None
        try:
            # An advisory can appear later, so this 404 is kept like any
            # other refusal and a retry gets it again.
            if missing:
                raise missing
            # A scan may be late by up to 14 days, but not before an import.
            earliest = state.day
            if parts[-1] == "scans":
                earliest = max(state.day - LATE_SCAN_DAYS, state.base_day)
            if body["day"] < earliest:
                raise _conflict("stale_time")
            status, event, render = operate(state, path_id if id_kind else caller, body)
        except v.ApiError as error:
            status, result = error.status, error.body()
        else:
            if operate is _plan:
                return self._accept(caller, key, route, digest, body)
            state.apply(event)
            result = render()

        response = dumps(result)
        self.store.append([caller, key, route, digest, status, response], event)
        return status, response.encode("ascii")

    # -- plans ------------------------------------------------------------

    def _accept(self, caller, key, route, digest, body):
        """Under the lock: make the plan take effect, then hand back its search."""
        state = self.store.state
        record = {
            "type": "accept",
            "day": body["day"],
            "slots": body["slots"],
            "caller": caller,
            "key": key,
            "route": route,
            "digest": digest,
        }
        inputs = state.planner_inputs()
        state.apply({**record, "inputs": state.snapshot_text(False)})
        self.store.append_accept(record)
        return self._start(record, state, inputs)

    def _resume(self, record):
        """Under the lock: search a pending plan from its accepted state."""
        source = State.from_snapshot(json.loads(record["inputs"]), [])
        return self._start(record, source, source.planner_inputs())

    def _start(self, record, source, inputs):
        owner = (record["caller"], record["key"])
        flight = self.flights[owner] = _Flight()
        generation = self.store.generation
        return lambda: self._search(flight, generation, record, source, inputs)

    def _search(self, flight, generation, record, source, inputs):
        """Without the lock: run the planner, then store its answer."""
        owner = (record["caller"], record["key"])
        day, slots = record["day"], record["slots"]
        try:
            # `source` may be changing meanwhile, but its releases only grow.
            upgrades = [
                {
                    "deployment_id": deployment_id,
                    "ecosystem": package[0],
                    "package": package[1],
                    "version": source.release_text(package, version),
                }
                for deployment_id, package, version in plan_upgrades(day, slots, *inputs)
            ]
            response = dumps({"plan": {"day": day, "slots": slots, "upgrades": upgrades}})
            with self.lock:
                # Not stored if a reset or import has since replaced the state.
                if self.store.generation == generation:
                    event = {"type": "plan", "day": day, "slots": slots, "upgrades": upgrades}
                    self.store.state.apply(event)
                    self.store.append(
                        [*owner, record["route"], record["digest"], 201, response], event
                    )
                flight.result = 201, response.encode("ascii")
        finally:
            with self.lock:
                if self.flights.get(owner) is flight:
                    del self.flights[owner]
            flight.done.set()
        return flight.result

    def _wait(self, flight):
        def wait():
            flight.done.wait()
            if flight.result is None:
                raise RuntimeError("the plan's search failed")
            return flight.result
        return wait

    def resume_pending(self):
        """Search plans left pending by a restart or an import."""
        with self.lock:
            searches = [
                self._resume(record)
                for record in self.store.state.pending.values()
                if (record["caller"], record["key"]) not in self.flights
            ]
        for search in searches:
            threading.Thread(target=search, daemon=True).start()

    # -- reads ------------------------------------------------------------

    def _get_advisory(self, caller, advisory_id, query):
        state = self.store.state
        if advisory_id not in state.advisories:
            raise v.not_found()
        return {"advisory": state.advisory_view(advisory_id)}

    def _as_of(self, params):
        """The day to read back to, or None for the present."""
        text = params.get("as_of")
        if text is None:
            return None
        state = self.store.state
        if not _DAY.fullmatch(text) or not state.floor <= int(text) <= state.day:
            raise v.invalid("as_of is a recorded day up to the highest accepted day")
        return int(text)

    def _known(self, params, as_of):
        """The cutoff for `known`: what was accepted before the day after it, or
        None for everything accepted."""
        text = params.get("known")
        if text is None:
            return None
        state = self.store.state
        if as_of is None or not _DAY.fullmatch(text):
            raise v.invalid("known goes with as_of and is a day from it to the highest")
        if not max(as_of, state.base_day) <= int(text) <= state.day:
            raise v.invalid("known goes with as_of and is a day from it to the highest")
        return state.cutoff(int(text))

    def _get_deployment(self, caller, deployment_id, query):
        state = self.store.state
        if not _owns(state, caller, deployment_id):
            raise v.not_found()
        as_of = self._as_of(_params(query))
        if as_of is not None and as_of >= state.day:
            as_of = None
        return {"deployment": state.deployment_view(deployment_id, as_of)}

    def _get_summary(self, caller, path_id, query):
        params = _params(query)
        as_of = self._as_of(params)
        return self.store.state.summary(as_of, self._known(params, as_of))

    def _get_exposures(self, caller, path_id, query):
        state = self.store.state
        params = _params(query)
        wanted = params.get("deployment_id")
        if wanted is not None and not _owns(state, caller, wanted):
            raise v.not_found()
        ecosystem = params.get("ecosystem")
        if ecosystem is not None and ecosystem not in ECOSYSTEMS:
            raise v.invalid("unknown ecosystem")
        limit = params.get("limit", "100")
        if not _LIMIT.fullmatch(limit) or not 1 <= int(limit) <= 500:
            raise v.invalid("limit is 1 to 500")
        limit = int(limit)
        after = params.get("after")
        if after is not None:
            after = tuple(after.split("/"))
            if len(after) != 2 or not all(v.ID.fullmatch(part) for part in after):
                raise v.invalid("after is <deployment_id>/<advisory_id>")
        as_of = self._as_of(params)
        known = self._known(params, as_of)
        if as_of == state.day:
            as_of = None  # the end of the highest day is the present

        page = []
        for deployment_id in state.order if wanted is None else (wanted,):
            if after is not None and deployment_id < after[0]:
                continue
            if not _owns(state, caller, deployment_id):
                continue
            if as_of is None:
                ids = state.open_ids(deployment_id, ecosystem)
            else:
                ids = state.ids_at(deployment_id, as_of, known, ecosystem)
            start = 0
            if after is not None and deployment_id == after[0]:
                start = bisect_right(ids, after[1])
            for index in range(start, len(ids)):
                if len(page) == limit:
                    return {"exposures": page, "has_more": True}
                page.append(state.exposure_view(deployment_id, ids[index], as_of, known))
        return {"exposures": page, "has_more": False}
