from datetime import datetime, timedelta, timezone

import pytest

from wbmbot.config_loader import ConfigLoader
from wbmbot.flat import Flat
from wbmbot.stats import Stats, summarize, week_key
from wbmbot.user import User

BASE_CONFIG = """
email: test@example.com
first_name: Gustav
last_name: Test
max_rent: '1500'
net_income: '4000'
wbs: 'no'
min_rooms: '2'
"""


def make_user(**extra):
    config = {"email": "a@b.de", "first_name": "A", "last_name": "B", "max_rent": "2000",
              "net_income": "4000", "wbs": "no"}
    config.update(extra)
    return User(config)


def make_flat(floor=None):
    return Flat({"title": "3-Zimmer-Wohnung", "total_rent": "900", "size": "70", "rooms": "3",
                 "zip_code": "10115 Berlin", "property_attrs": [], "floor": floor})


@pytest.mark.parametrize("raw, expected", [
    ("2", 2.0), ("Etage 3", 3.0), ("3. OG", 3.0), ("EG", 0.0), ("Erdgeschoss", 0.0),
    ("Hochparterre", 0.0), ("UG", -1.0), ("Souterrain", -1.0), ("DG", Flat.TOP_FLOOR),
    ("Dachgeschoss", Flat.TOP_FLOOR), ("", None), (None, None), ("k.A.", None),
])
def test_parse_floor(raw, expected):
    assert Flat.parse_floor(raw) == expected


@pytest.mark.parametrize("floor, expected", [
    ("EG", "floor_min"), ("1", "floor_min"), ("2", None), ("5", None), ("DG", None), (None, None),
])
def test_min_floor(floor, expected):
    assert make_flat(floor).mismatch_reason(make_user(min_floor=2)) == expected


@pytest.mark.parametrize("floor, expected", [("1", None), ("3", "floor_max"), ("DG", "floor_max"), (None, None)])
def test_max_floor(floor, expected):
    assert make_flat(floor).mismatch_reason(make_user(max_floor=2)) == expected


def test_floor_from_detail_page_excludes_flat():
    flat, user = make_flat(), make_user(min_floor=2)
    assert flat.matches_criteria(user)
    flat.update_details({"floor": "1"})
    assert flat.floor_label == "1"
    assert flat.mismatch_reason(user) == "floor_min"


def test_room_limits_reasons():
    assert make_flat().mismatch_reason(make_user(max_rooms=2)) == "rooms_max"
    assert make_flat().mismatch_reason(make_user(min_rooms=4)) == "rooms_min"


def test_no_floor_settings_keep_old_behaviour():
    assert make_flat("EG").matches_criteria(make_user())


def test_overrides_merge_onto_user_config(monkeypatch):
    monkeypatch.setenv("USER_CONFIG", BASE_CONFIG)
    monkeypatch.setenv("CONFIG_OVERRIDES", "min_floor: 2\nmin_rooms: 3\nnickname: Max")
    user = User(ConfigLoader().load_user_data())
    assert (user.min_floor, user.min_rooms, user.nickname, user.first_name) == (2.0, 3.0, "Max", "Gustav")


def test_empty_overrides_are_ignored(monkeypatch):
    monkeypatch.setenv("USER_CONFIG", BASE_CONFIG)
    monkeypatch.setenv("CONFIG_OVERRIDES", "")
    user = User(ConfigLoader().load_user_data())
    assert user.min_floor is None and user.nickname == "Gustav"


@pytest.mark.parametrize("raw", ["- 2", "email: x@y.de", "min_floor: [2"])
def test_invalid_overrides_rejected(monkeypatch, raw):
    monkeypatch.setenv("USER_CONFIG", BASE_CONFIG)
    monkeypatch.setenv("CONFIG_OVERRIDES", raw)
    with pytest.raises(ValueError):
        ConfigLoader().load_user_data()


def test_extract_floor(mocker):
    from wbmbot.scraper import FlatScraper
    scraper = FlatScraper(mocker.Mock(), "https://example.com")
    items = [mocker.Mock(**{"get_attribute.return_value": t})
             for t in ["Anzahl der Zimmer: 3", "\n Etage: \n DG \n", "WBS erforderlich: Nein"]]
    scraper.driver.find_elements.return_value = items
    assert scraper._extract_floor() == "DG"
    scraper.driver.find_elements.return_value = []
    assert scraper._extract_floor() == ""


NOW = datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc)  # Monday: summarises the previous week
LAST_WEEK = NOW - timedelta(days=3)


def test_stats_record_and_summary(tmp_path):
    path = tmp_path / "stats.json"
    stats = Stats(path, now=LAST_WEEK)
    for flat_hash, outcome in [("a", "floor_min"), ("b", "floor_min"), ("c", "floor_min"),
                               ("d", "applied"), ("e", "wbs"), ("f", "already_applied")]:
        stats.record_flat(flat_hash, outcome)
    stats.record_flat("d", "unavailable")  # an application stays final
    stats.save()

    runs = {"total": 1200, "failed": 2, "last_run": NOW - timedelta(minutes=5)}
    text, stale = summarize(Stats(path), Flat.REASONS, "Max", runs=runs, now=NOW)
    assert not stale
    assert f"Max ({week_key(LAST_WEEK)})" in text
    assert "Runs: 1200 (2 failed)" in text
    assert "New flats checked: 5" in text
    assert "Applications sent: 1" in text
    assert "3 × below minimum floor" in text
    assert "1 × WBS requirement does not match" in text


def test_summary_warns_when_runs_stopped(tmp_path):
    runs = {"total": 0, "failed": 0, "last_run": NOW - timedelta(days=2)}
    text, stale = summarize(Stats(tmp_path / "none.json"), Flat.REASONS, runs=runs, now=NOW)
    assert stale and "No run since" in text


def test_stats_keep_recent_weeks_only(tmp_path):
    path = tmp_path / "stats.json"
    for week in range(12):
        stats = Stats(path, now=NOW + timedelta(weeks=week))
        stats.record_flat(f"h{week}", "rent")
        stats.save()
    assert len(Stats(path).data["weeks"]) == 8


def test_recent_runs_uses_total_count(monkeypatch, mocker):
    import main
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    responses = [
        {"total_count": 3360, "workflow_runs": [{"created_at": "2026-12-06T23:58:00Z"}]},
        {"total_count": 4, "workflow_runs": []},
    ]
    get = mocker.patch.object(main.requests, "get")
    get.return_value.json.side_effect = responses
    runs = main.recent_runs()
    assert runs["total"] == 3360 and runs["failed"] == 4
    assert runs["last_run"] == datetime(2026, 12, 6, 23, 58, tzinfo=timezone.utc)
