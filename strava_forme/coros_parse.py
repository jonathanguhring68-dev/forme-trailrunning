"""Pure text parsers for decoded COROS MCP responses.

Each function consumes the plain text returned by
``coros_source.call_tool`` and returns plain dicts. Missing values stay
``None``; a missing line never raises.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_DATE = r"\d{4}-\d{2}-\d{2}"
_NUMBER_RE = r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:[.,]\d+)?"
_NO_DATA = {"", "n/a", "none", "-"}

_DATE_LINE = re.compile(rf"({_DATE})")
_DATE_COLON_LINE = re.compile(rf"({_DATE}):?")
_HEALTH_LINE = re.compile(r"---\s*(\d{4}-\d{2}-\d{2}|\d{8})\s*---")

_SPORT_BY_TYPE = {1: "Run", 2: "Ride", 5: "TrailRun"}


def _clean(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.lower().startswith("no data") or text.lower() in _NO_DATA:
        return None
    return text


def _to_float(token: str) -> float | None:
    text = token.strip().replace("\u202f", "").replace(" ", "").rstrip(".")
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    elif "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _number(value) -> float | None:
    text = _clean(value)
    if text is None:
        return None
    match = re.search(_NUMBER_RE, text)
    return _to_float(match.group(0)) if match else None


def _integer(value) -> int | None:
    number = _number(value)
    return int(round(number)) if number is not None else None


def _field(block: str, label_pattern: str) -> str | None:
    match = re.search(rf"^[ \t]*{label_pattern}\s*:\s*(.+?)\s*$", block, re.MULTILINE)
    return match.group(1).strip() if match else None


def _blocks(text: str, header_re) -> list[tuple[str, list[str]]]:
    blocks: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    for line in (text or "").splitlines():
        match = header_re.fullmatch(line.strip())
        if match:
            current = [line]
            blocks.append((match.group(1), current))
        elif current is not None:
            current.append(line)
    return blocks


def _duration_part(token: str | None) -> float:
    if token is None:
        return 0.0
    value = _to_float(token)
    return value or 0.0


def parse_duration(value: str | None) -> int | None:
    """Parse ``9h 18min``, ``30 min``, ``57:00`` or ``1:22:00`` into seconds."""
    text = _clean(value)
    if text is None or text.startswith("-"):
        return None

    if ":" in text:
        match = re.match(r"(\d+)\s*:\s*(\d{1,2})(?:\s*:\s*(\d{1,2}))?", text)
        if match:
            first = int(match.group(1))
            second = int(match.group(2))
            if match.group(3) is not None:
                return first * 3600 + second * 60 + int(match.group(3))
            return first * 60 + second
        return None

    match = re.match(
        r"(?:(\d+(?:[.,]\d+)?)\s*h)?\s*"
        r"(?:(\d+(?:[.,]\d+)?)\s*min)?\s*"
        r"(?:(\d+(?:[.,]\d+)?)\s*(?:s|sec|seconds?))?",
        text,
        re.IGNORECASE,
    )
    if not match or all(group is None for group in match.groups()):
        return None
    hours = _duration_part(match.group(1))
    minutes = _duration_part(match.group(2))
    seconds = _duration_part(match.group(3))
    return int(round(hours * 3600 + minutes * 60 + seconds))


def parse_sleep_overview(text: str) -> list[dict]:
    rows = []
    for day, lines in _blocks(text, _DATE_LINE):
        block = "\n".join(lines)
        asleep_s = parse_duration(_field(block, r"Main Sleep \(asleep\)"))
        period_s = parse_duration(_field(block, r"Main Sleep Period \(incl\. awake\)"))
        awake_s = parse_duration(_field(block, r"Awake Time"))
        naps_s = parse_duration(_field(block, r"Naps Total"))

        total_s = parse_duration(_field(block, r"Daily Sleep"))
        if total_s is None and asleep_s is not None and naps_s is not None:
            total_s = asleep_s + naps_s

        # Stage ratios are shares of the main sleep period including awake.
        base_s = period_s
        if base_s is None and asleep_s is not None and awake_s is not None:
            base_s = asleep_s + awake_s
        if base_s is None:
            base_s = asleep_s

        def stage(label: str) -> int | None:
            pct = _number(_field(block, label))
            if pct is None or base_s is None:
                return None
            return int(round(pct / 100 * base_s))

        rows.append(
            {
                "day": day,
                "score": _integer(_field(block, r"Sleep Score")),
                "total_s": total_s,
                "deep_s": stage(r"Deep Sleep Ratio"),
                "light_s": stage(r"Light Sleep Ratio"),
                "rem_s": stage(r"REM Ratio"),
                "awake_s": awake_s,
                "naps_s": naps_s,
                "window": _clean(_field(block, r"Main Sleep Window")),
                "awake_count": _integer(_field(block, r"Awake Count[^:\n]*")),
            }
        )
    return rows


def parse_hrv(text: str) -> list[dict]:
    assessment_lines = []
    for line in (text or "").splitlines():
        if "Sleep HRV Time Series" in line:
            break
        assessment_lines.append(line)

    rows = []
    for day, lines in _blocks("\n".join(assessment_lines), _DATE_COLON_LINE):
        block = "\n".join(lines)
        range_low = range_high = None
        range_text = _field(block, r"Normal Range")
        if range_text is not None:
            values = [_to_float(token) for token in re.findall(_NUMBER_RE, range_text)]
            values = [value for value in values if value is not None]
            if len(values) >= 2:
                range_low, range_high = values[0], values[1]
        rows.append(
            {
                "day": day,
                "hrv": _number(_field(block, r"HRV Avg")),
                "range_low": range_low,
                "range_high": range_high,
                "baseline": _number(_field(block, r"Baseline")),
            }
        )
    return rows


def parse_resting_hr(text: str) -> list[dict]:
    rows = []
    for match in re.finditer(rf"^({_DATE})\s*:\s*(.+?)\s*$", text or "", re.MULTILINE):
        rows.append({"day": match.group(1), "bpm": _number(match.group(2))})
    return rows


def parse_stress(text: str) -> list[dict]:
    rows = []
    for day, lines in _blocks(text, _DATE_COLON_LINE):
        block = "\n".join(lines)
        rows.append({"day": day, "stress": _number(_field(block, r"Average Stress"))})
    return rows


def parse_training_load(text: str) -> list[dict]:
    rows = []
    for day, lines in _blocks(text, _DATE_LINE):
        block = "\n".join(lines)
        rows.append(
            {
                "day": day,
                "short_load": _number(_field(block, r"Short[-\s]Term Load")),
                "long_load": _number(_field(block, r"Long[-\s]Term Load")),
                "ratio": _number(_field(block, r"Load Ratio")),
                "comment": _clean(_field(block, r"Comment")),
            }
        )
    return rows


def parse_recovery(text: str) -> dict:
    block = text or ""
    return {
        "recovery_pct": _number(_field(block, r"Recovery")),
        "level": _clean(_field(block, r"Level")),
        "full_recovery_s": parse_duration(_field(block, r"Estimated Full Recovery")),
    }


def parse_fitness(text: str) -> dict:
    block = text or ""
    vo2max = None
    match = re.search(r"VO\s*(?:2|₂)?\s*max\s*:\s*([^\n]+)", block, re.IGNORECASE)
    if match:
        vo2max = _number(match.group(1))

    predictions: dict[str, str] = {}
    for line in block.splitlines():
        if "Prediction" not in line or ":" not in line:
            continue
        label, _, value = line.partition(":")
        key = label.replace("Prediction", "").strip()
        cleaned = _clean(value)
        if key and cleaned is not None:
            predictions[key] = cleaned

    return {
        "vo2max": vo2max,
        "threshold_pace": _clean(_field(block, r"Threshold Pace")),
        "predictions": predictions,
    }


def _health_day(token: str) -> str:
    if len(token) == 8 and token.isdigit():
        return f"{token[0:4]}-{token[4:6]}-{token[6:8]}"
    return token


def parse_health(text: str) -> list[dict]:
    rows = []
    for token, lines in _blocks(text, _HEALTH_LINE):
        block = "\n".join(lines)

        def segment(label: str) -> str | None:
            match = re.search(rf"\b{label}\s*:\s*([^|\n]+)", block)
            return match.group(1).strip() if match else None

        rows.append(
            {
                "day": _health_day(token),
                "steps": _integer(segment(r"Steps")),
                "calories": _integer(segment(r"Calories")),
                "exercise_s": parse_duration(segment(r"Exercise")),
            }
        )
    return rows


_FIELD_PREFIXES = ("Plan ID:", "idInPlan:", "Distance:", "Estimated Time:", "Load:")


def _distance_m(value: str | None) -> float | None:
    text = _clean(value)
    if text is None:
        return None
    match = re.search(_NUMBER_RE, text)
    if not match:
        return None
    token = match.group(0)
    if "," in token and "." in token:
        token = token.replace(",", "")
    if "," in token and "." not in token:
        token = token.replace(",", ".")
    try:
        distance = Decimal(token)
    except InvalidOperation:
        return None
    if "km" in text.lower():
        distance *= 1000
    return float(distance)


def parse_schedule(text: str) -> list[dict]:
    rows = []
    for day, lines in _blocks(text, _DATE_LINE):
        block = "\n".join(lines)

        name = _clean(_field(block, r"Name"))
        if name is None:
            for line in lines[1:]:
                candidate = line.strip()
                if not candidate:
                    continue
                if not candidate.startswith(_FIELD_PREFIXES):
                    name = candidate
                break

        plan_id_text = _clean(_field(block, r"Plan ID"))
        id_in_plan_text = _clean(_field(block, r"idInPlan"))

        rows.append(
            {
                "day": day,
                "name": name,
                "plan_id": plan_id_text.split()[0] if plan_id_text else None,
                "id_in_plan": id_in_plan_text.split()[0] if id_in_plan_text else None,
                "distance_m": _distance_m(_field(block, r"Distance")),
                "duration_s": parse_duration(_field(block, r"Estimated Time")),
                "planned_load": _number(_field(block, r"Load")),
            }
        )
    return rows


def parse_plan_sports(text: str) -> dict[str, str]:
    sports: dict[str, str] = {}
    matches = list(re.finditer(rf"^Day \d+ - ({_DATE})\s*$", text or "", re.MULTILINE))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text or "")
        segment = (text or "")[match.end() : end]
        sport_match = re.search(r'\\?"sportType\\?"\s*:\s*(\d+)', segment)
        if sport_match:
            code = int(sport_match.group(1))
            sports[match.group(1)] = _SPORT_BY_TYPE.get(code, "Autre")
    return sports
