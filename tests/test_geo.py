import pytest

from strava_forme import geo

GOOGLE_EXAMPLE = "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


def test_decode_polyline_google_example():
    points = geo.decode_polyline(GOOGLE_EXAMPLE)
    expected = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    assert len(points) == len(expected)
    for got, want in zip(points, expected):
        assert got == pytest.approx(want)


def test_decode_polyline_empty_is_empty():
    assert geo.decode_polyline("") == []


def test_decode_polyline_truncated_does_not_raise():
    assert isinstance(geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqN"), list)
    assert geo.decode_polyline("_") == []


def test_downsample_keeps_first_and_last_and_caps():
    points = [(45.0 + i * 1e-4, 5.0) for i in range(1000)]
    out = geo.downsample(points, 300)
    assert len(out) == 300
    assert out[0] == points[0]
    assert out[-1] == points[-1]
    assert geo.downsample(points, 2000) == points


def test_downsample_degenerate_is_empty():
    assert geo.downsample([(45.0, 5.0), (45.0, 5.0)]) == []
    assert geo.downsample([]) == []


def test_route_points_none_and_degenerate():
    assert geo.route_points(None) is None
    assert geo.route_points("") is None
    assert geo.route_points(GOOGLE_EXAMPLE) == [
        [38.5, -120.2],
        [40.7, -120.95],
        [43.252, -126.453],
    ]
