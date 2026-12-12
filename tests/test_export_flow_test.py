"""export_flow_test.py --now: a fixed instant instead of the wall clock."""

import argparse
import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load():
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(
            "export_flow_test", SCRIPTS / "export_flow_test.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


MODULE = load()
MANILA = timezone(timedelta(hours=8))


def test_now_with_manila_offset_is_kept():
    got = MODULE.parse_now("2026-11-20T09:00:00+08:00")
    assert got == datetime(2026, 11, 20, 9, 0, tzinfo=MANILA)
    assert got.utcoffset() == timedelta(hours=8)


def test_now_in_another_offset_becomes_manila():
    got = MODULE.parse_now("2026-11-20T01:00:00Z")
    assert got.utcoffset() == timedelta(hours=8)
    assert (got.hour, got.day) == (9, 20)


@pytest.mark.parametrize(
    "text",
    ["2026-11-20T09:00:00", "2026-11-20", "yesterday", "2026-13-01T00:00:00+08:00"],
)
def test_now_without_offset_time_or_valid_date_is_refused(text):
    with pytest.raises(argparse.ArgumentTypeError):
        MODULE.parse_now(text)
