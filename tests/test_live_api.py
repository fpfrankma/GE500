"""OPTIONAL live integration test against prices.runescape.wiki.

Excluded by default (see pytest addopts). Run explicitly with:
    pytest -m live
Requires GE500_CONTACT to be set; makes 3 modest requests.
"""

from __future__ import annotations

import os

import pytest

from ge500.api.client import WikiClient
from ge500.config import load_config
from ge500.ingest.timestamps import prev_completed_hour

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def live_client():
    config = load_config()
    if not config.contact:
        pytest.skip("GE500_CONTACT not set")
    return WikiClient(config)


def test_live_mapping_shape(live_client):
    entries, raw = live_client.mapping()
    assert len(entries) > 3000
    sample = entries[0]
    assert {"id", "name"} <= set(sample)


def test_live_hourly_prev_completed_hour(live_client):
    interval = prev_completed_hour()
    resp = live_client.hour(interval)
    assert resp.interval_start == interval
    assert len(resp.data) > 1000


def test_live_latest_shape(live_client):
    data, raw = live_client.latest()
    assert len(data) > 1000
    sample = next(iter(data.values()))
    assert {"high", "highTime", "low", "lowTime"} <= set(sample)
