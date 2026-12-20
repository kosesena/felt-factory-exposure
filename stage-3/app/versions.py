"""Version text and version order in the four ecosystems.

parse() turns a version into a key. Keys of one ecosystem are totally ordered,
hashable, and equal exactly when the two texts are the same version.
"""

import re

from app.validate import invalid

ECOSYSTEMS = ("plain", "wren", "heron", "crane")
MAX_LENGTH = 64

# A number: at most 9 digits, no leading zero.
_N = r"(?:0|[1-9][0-9]{0,8})"
_NUMBER = re.compile(_N)

_PLAIN = re.compile(rf"({_N})\.({_N})\.({_N})")

_IDS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
_WREN = re.compile(rf"({_N})\.({_N})\.({_N})(?:-({_IDS}))?(?:\+{_IDS})?")

_HERON = re.compile(
    rf"(?:({_N})!)?({_N}(?:\.{_N}){{0,4}})(?:(a|b|rc)({_N})|\.(post|dev)({_N}))?"
)
_HERON_SUFFIX = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}

_CRANE = re.compile(rf"(?:({_N}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?")
_TOO_MANY_DIGITS = re.compile(r"[0-9]{10}")
_RUNS = re.compile(r"([^0-9]*)([0-9]*)")
# Stands for "nothing more": an empty non-digit run and an empty digit run.
_END = ((1,), 0)


def ecosystem_of(item):
    """The ecosystem a request names; without one the package is plain."""
    value = item.get("ecosystem", "plain")
    if value not in ECOSYSTEMS:
        raise invalid("unknown ecosystem")
    return value


def _plain(text):
    match = _PLAIN.fullmatch(text)
    return match and (int(match[1]), int(match[2]), int(match[3]))


def _wren(text):
    match = _WREN.fullmatch(text)
    if not match:
        return None
    if match[4] is None:
        pre = (1,)  # newer than any pre-release of the same numbers
    else:
        identifiers = []
        for part in match[4].split("."):
            if part.isdigit():
                if not _NUMBER.fullmatch(part):
                    return None
                identifiers.append((1, int(part)))  # newer than any word
            else:
                identifiers.append((0, part))
        pre = (0, tuple(identifiers))
    return (int(match[1]), int(match[2]), int(match[3]), pre)


def _heron(text):
    match = _HERON.fullmatch(text)
    if not match:
        return None
    release = [int(part) for part in match[2].split(".")]
    release += [0] * (5 - len(release))
    kind = match[3] or match[5]
    number = match[4] or match[6]
    return (int(match[1] or 0), tuple(release), _HERON_SUFFIX[kind], int(number or 0))


def _rank(character):
    """~ before the end of a run (1), before letters, before "." and "+"."""
    if character == "~":
        return 0
    if character == ".":
        return 200
    if character == "+":
        return 201
    return ord(character)  # a letter


def _crane_part(text):
    # Every pair after the first has a non-empty non-digit run, so comparing it
    # with _END in a shorter version gives the right answer.
    pairs = [
        (tuple(map(_rank, other)) + (1,), int(digits or 0))
        for other, digits in _RUNS.findall(text)
        if other or digits
    ]
    pairs.append(_END)
    return tuple(pairs)


def _crane(text):
    match = _CRANE.fullmatch(text)
    if not match or _TOO_MANY_DIGITS.search(match[2]):
        return None
    revision = match[3] or "0"
    if _TOO_MANY_DIGITS.search(revision):
        return None
    return (int(match[1] or 0), _crane_part(match[2]), _crane_part(revision))


_PARSERS = {"plain": _plain, "wren": _wren, "heron": _heron, "crane": _crane}


def parse(ecosystem, text):
    key = None
    if isinstance(text, str) and len(text) <= MAX_LENGTH:
        key = _PARSERS[ecosystem](text)
    if key is None:
        raise invalid("malformed version")
    return key
