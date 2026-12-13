"""Decode and normalise GPS tracks (pure functions, no I/O).

Strava exposes activity routes as an encoded polyline (Google's algorithm).
:func:`route_points` turns that string into a small JSON-friendly list of
``[lat, lon]`` pairs ready for the detail endpoint.
"""

from __future__ import annotations

_INV_FACTOR = 1e5


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    """Decode a Google-encoded polyline into ``(lat, lon)`` points.

    Truncated input (a block cut short at the end of the string) yields the
    points decoded so far instead of raising.
    """
    points: list[tuple[float, float]] = []
    index = 0
    lat = 0
    lon = 0
    length = len(encoded)

    while index < length:
        result = 0
        shift = 0
        while True:
            if index >= length:
                return points
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        lat += ~(result >> 1) if result & 1 else result >> 1

        result = 0
        shift = 0
        while True:
            if index >= length:
                return points
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        lon += ~(result >> 1) if result & 1 else result >> 1

        points.append((lat / _INV_FACTOR, lon / _INV_FACTOR))

    return points


def downsample(
    points: list[tuple[float, float]], limit: int = 300
) -> list[tuple[float, float]]:
    """Thin out ``points`` to at most ``limit`` while keeping both ends.

    Returns ``[]`` when the trace has fewer than two distinct points.
    """
    if len(set(points)) < 2:
        return []
    if len(points) <= limit:
        return list(points)
    step = (len(points) - 1) / (limit - 1)
    picked = [points[round(i * step)] for i in range(limit)]
    picked[-1] = points[-1]
    return picked


def route_points(encoded: str | None, limit: int = 300) -> list[list[float]] | None:
    """Decode and downsample a polyline into ``[[lat, lon], ...]``.

    Returns ``None`` for missing or degenerate traces.
    """
    if not encoded:
        return None
    points = downsample(decode_polyline(encoded), limit)
    if not points:
        return None
    return [[lat, lon] for lat, lon in points]
