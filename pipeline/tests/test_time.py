from datetime import date, datetime

import pytest

from pipestory.timeutil import Clock, Tz, parse_day_start, parse_utc, utc_to_webkit, webkit_to_utc


def test_webkit_epoch_conversion():
    # 13_000_000_000_000_000 µs after 1601-01-01 = Unix 1355526400 = 2012-12-14T23:06:40Z
    assert webkit_to_utc(0) == datetime(1601, 1, 1)
    assert webkit_to_utc(13_000_000_000_000_000) == datetime(2012, 12, 14, 23, 6, 40)
    assert webkit_to_utc(11_644_473_600_000_000) == datetime(1970, 1, 1)  # Unix epoch
    t = datetime(2026, 11, 27, 2, 3, 4, 567891)
    assert webkit_to_utc(utc_to_webkit(t)) == t


def test_parse_utc():
    assert parse_utc("2026-11-27T02:00:00Z") == datetime(2026, 11, 27, 2)
    assert parse_utc("2026-11-27T09:00:00+07:00") == datetime(2026, 11, 27, 2)


def test_story_date_and_bounds():
    c = Clock(Tz.parse("+07:00"), parse_day_start("04:00"))
    assert c.story_date(datetime(2026, 11, 27, 19, 0)) == date(2026, 11, 27)  # 02:00 local on 28th
    assert c.story_date(datetime(2026, 11, 27, 21, 0)) == date(2026, 11, 28)  # 04:00 local on 28th
    assert c.bounds(date(2026, 11, 27)) == (datetime(2026, 11, 26, 21), datetime(2026, 11, 27, 21))


def test_tz_parse():
    assert Tz.parse("system").offset is None
    assert Tz.parse("UTC").label() == "+00:00"
    assert Tz.parse("-05:30").label() == "-05:30"
    with pytest.raises(ValueError):
        Tz.parse("Asia/Jakarta")
    with pytest.raises(ValueError):
        parse_day_start("4am")
