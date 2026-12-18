import pytest

from ttc_delay_pipeline.reference.stations import STATIONS, classify


@pytest.mark.parametrize(
    "raw, station, location_type",
    [
        ("KENNEDY BD STATION", "Kennedy", "station"),
        ("YONGE BD STATION", "Bloor-Yonge", "station"),  # platform tag decides the station
        ("YONGE SHP STATION", "Sheppard-Yonge", "station"),
        ("BLOOR STATION", "Bloor-Yonge", "station"),
        ("ST GEORGE YUS STATION", "St George", "station"),
        ("DUNDAS STATION", "TMU", "station"),  # renamed stations
        ("EGLINTON WEST STATION", "Cedarvale", "station"),
        ("DOWNSVIEW STATION", "Sheppard West", "station"),
        ("DUNDAS WEST STATION", "Dundas West", "station"),  # near-twins stay apart
        ("LAWRENCE WEST STATION", "Lawrence West", "station"),
        ("LAWRENCE EAST STATION", "Lawrence East", "station"),
        ("PIONEER VILLAGE STATIO", "Pioneer Village", "station"),  # cut off at 22 chars
        ("SCARB CTR STATION", "Scarborough Centre", "station"),
        ("UNION STATION TO KING", "Union", "between_stations"),
        ("GREENWOOD YARD", None, "facility"),
        ("YONGE UNIVERSITY LINE", None, "line_wide"),
        ("SOMEWHERE ELSE", None, "unknown"),
    ],
)
def test_classify(raw, station, location_type):
    name, loc, _ = classify(raw)
    assert (name, loc) == (station, location_type)


def test_every_alias_points_to_one_station():
    seen: dict[str, str] = {}
    for name, (_, aliases) in STATIONS.items():
        for alias in aliases:
            assert alias not in seen, f"{alias} used by {seen.get(alias)} and {name}"
            seen[alias] = name
    assert len(STATIONS) == 75
