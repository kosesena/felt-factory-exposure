"""Errors and the syntax rules of the API (sections 3, 4 and 7)."""

import re

ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_PART = r"(0|[1-9][0-9]{0,8})"
VERSION = re.compile(rf"{_PART}\.{_PART}\.{_PART}")


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def body(self):
        return {"error": {"code": self.code, "message": self.message}}


def invalid(message):
    return ApiError(422, "validation_failed", message)


def not_found():
    return ApiError(404, "not_found", "not found")


def fields(value, required, optional=()):
    """An object with every required field and no field that is not named."""
    if not isinstance(value, dict):
        raise invalid("expected an object")
    for name in required:
        if name not in value:
            raise invalid(f"missing field {name}")
    for name in value:
        if name not in required and name not in optional:
            raise invalid("unexpected field")
    return value


def integer(value, low, high=None):
    # type() rather than isinstance(): true and false are not integers here.
    if type(value) is not int or value < low or (high is not None and value > high):
        raise invalid("integer expected or value out of range")
    return value


def text(value):
    if not isinstance(value, str) or not value:
        raise invalid("non-empty string expected")
    return value


def matching(value, pattern):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise invalid("malformed name, id or version")
    return value


def array(value):
    if not isinstance(value, list):
        raise invalid("array expected")
    return value


def parse_version(value):
    match = VERSION.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise invalid("malformed version")
    return (int(match[1]), int(match[2]), int(match[3]))


def format_version(version):
    return "%d.%d.%d" % version


def windows(value):
    days = [integer(day, 0, 6) for day in array(value)]
    if not days or len(set(days)) != len(days):
        raise invalid("windows must be a non-empty list of distinct days 0 to 6")
    return days
