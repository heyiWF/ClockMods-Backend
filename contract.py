"""Validation shared by the CLI and import jobs."""
import re

PRODUCT = "clockmods"
REQUIRED = {"id", "version", "title", "author", "renderer", "schemaVersion"}


def require(test, field):
    if not test:
        raise ValueError(f"invalid {field}")


def label(value):
    require(isinstance(value, str) and value.strip() and len(value.encode("utf-16-le")) <= 160
            and not re.search(r"[\x00-\x1f\x7f-\x9f]", value), "label")


def integer(value, low, high, field):
    require(type(value) is int and low <= value <= high, field)


def common(m, optional, schema, scopes):
    require(isinstance(m, dict) and REQUIRED <= m.keys() <= REQUIRED | optional, "manifest keys")
    integer(m["schemaVersion"], 1, schema, "schemaVersion")
    integer(m["version"], 1, 2147483647, "version")
    key = m["id"]
    require(isinstance(key, str) and len(key) <= 120 and key.startswith(scopes)
            and re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)+", key), "id")
    label(m["title"])
    label(m["author"])
    require(isinstance(m["renderer"], str), "renderer")


def color(value, opaque=False):
    pattern = r"#[fF]{2}[a-fA-F0-9]{6}" if opaque else r"#[a-fA-F0-9]{8}"
    require(isinstance(value, str) and re.fullmatch(pattern, value), "color")


CLOCKS = {"ultimate." + name for name in ("orbit", "dual_blocks", "bubbles", "blend", "ribbon")}
CALENDARS = {"calendar." + name for name in ("paper", "graphite", "carbon", "poster", "agenda")}
CALENDAR_COLORS = set("""backgroundStart backgroundEnd panel panelStroke text secondary day weekday accent
weatherIcon forecastIcon today todayFill restBadge workBadge weekend suitable avoid selectionFill selectionStroke""".split())


def validate(m):
    common(m, {"options"}, 1, ("remote.clock.", "remote.calendar."))
    clock = m["id"].startswith("remote.clock.")
    require(m["renderer"] in (CLOCKS if clock else CALENDARS), "renderer")
    options = m.get("options")
    require(isinstance(options, dict), "options")
    for key, value in options.items():
        if key in ({"background", "panel", "accent"} if clock else CALENDAR_COLORS):
            color(value, clock)
        elif clock and key in {"blur", "cardShadow"}:
            require(type(value) is bool, key)
        elif clock and key in {"blurBrightness", "blurStrength"}:
            integer(value, 0, 100, key)
        elif not clock and key == "cornerRadiusDp":
            integer(value, 0, 48, key)
        else:
            raise ValueError(f"unsupported option {key}")
    return {}
