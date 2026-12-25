"""API client behavior: User-Agent, retry/backoff, malformed responses."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
import requests

from ge500.api.client import MalformedResponseError, WikiApiError, WikiClient
from ge500.ingest.timestamps import from_unix
from tests.conftest import load_fixture


class FakeResponse:
    def __init__(self, status_code=200, body=b"{}"):
        self.status_code = status_code
        self.content = body
        self.text = body.decode("utf-8", "replace")


class FakeSession:
    """Yields scripted outcomes; an exception instance is raised, a response returned."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.headers = {}
        self.requests = []

    def get(self, url, params=None, timeout=None):
        self.requests.append((url, params, timeout))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_client(config, outcomes):
    sleeps = []
    session = FakeSession(outcomes)
    client = WikiClient(config, session=session, sleep=sleeps.append)
    return client, session, sleeps


def test_user_agent_contains_app_and_contact(config):
    client, session, _ = make_client(config, [])
    assert "ge500-collector" in session.headers["User-Agent"]
    assert "test-suite@example.invalid" in session.headers["User-Agent"]


def test_missing_contact_refuses_to_construct_client(config):
    from ge500.config import ConfigError

    with pytest.raises(ConfigError):
        WikiClient(replace(config, contact=None), session=FakeSession([]))


def test_retries_timeouts_then_succeeds_with_backoff(config):
    body = json.dumps({"data": {"2": {}}}).encode()
    client, session, sleeps = make_client(
        replace(config, backoff_base=1.5), [requests.Timeout(), requests.ConnectionError(), FakeResponse(200, body)])
    data, raw = client.latest()
    assert "2" in data and raw == body
    assert len(session.requests) == 3
    assert sleeps == [1.5, 3.0]


def test_retries_5xx_and_429(config):
    body = json.dumps({"data": {"2": {}}}).encode()
    client, _, _ = make_client(
        config, [FakeResponse(503), FakeResponse(429), FakeResponse(200, body)])
    data, _ = client.latest()
    assert "2" in data


def test_gives_up_after_max_retries(config):
    outcomes = [requests.Timeout() for _ in range(config.max_retries + 1)]
    client, session, _ = make_client(config, outcomes)
    with pytest.raises(WikiApiError):
        client.latest()
    assert len(session.requests) == config.max_retries + 1


def test_non_retryable_4xx_raises_immediately(config):
    client, session, _ = make_client(config, [FakeResponse(404, b"not found")])
    with pytest.raises(WikiApiError):
        client.latest()
    assert len(session.requests) == 1


def test_non_json_response_is_malformed(config):
    client, _, _ = make_client(config, [FakeResponse(200, b"<html>maintenance</html>")])
    with pytest.raises(MalformedResponseError):
        client.latest()


def test_wrong_shape_is_malformed(config):
    client, _, _ = make_client(config, [FakeResponse(200, b'{"unexpected": true}')])
    with pytest.raises(MalformedResponseError):
        client.latest()


def test_hour_parses_source_interval_and_passes_explicit_timestamp(config):
    parsed, raw = load_fixture("hourly_sample.json")
    client, session, _ = make_client(config, [FakeResponse(200, raw)])
    requested = from_unix(1788897600)
    resp = client.hour(requested)
    assert resp.interval_start == requested
    assert session.requests[0][1] == {"timestamp": 1788897600}
    assert resp.data["102"]["avgHighPrice"] == 1750000


def test_hour_trusts_source_timestamp_on_mismatch(config):
    parsed, raw = load_fixture("hourly_sample.json")
    client, _, _ = make_client(config, [FakeResponse(200, raw)])
    resp = client.hour(from_unix(1788894000))  # ask for an hour the source ignores
    assert resp.interval_start == from_unix(1788897600)  # source label wins


def test_v2_decimal_averages_are_parsed_exactly(config):
    # v2 serves averages with up to two decimals; binary floats would turn
    # 4.56 gp into 4.5599999...; Decimal keeps the source's value exactly.
    body = (b'{"data": {"554": {"avgHighPrice": 4.56, "highPriceVolume": 1200, '
            b'"avgLowPrice": 4.1, "lowPriceVolume": 900}}, "timestamp": 1788897600}')
    client, _, _ = make_client(config, [FakeResponse(200, body)])
    resp = client.hour(from_unix(1788897600))
    from decimal import Decimal

    assert resp.data["554"]["avgHighPrice"] == Decimal("4.56")
    assert resp.data["554"]["highPriceVolume"] == 1200


def test_timeseries_asks_for_a_lookback_and_reports_the_step(config):
    body = json.dumps({"data": [], "itemId": 4151, "startTimestamp": 1, "endTimestamp": 2,
                       "timestep": 86400}).encode()
    client, session, _ = make_client(config, [FakeResponse(200, body)])
    series = client.timeseries(4151, lookback="1y")
    assert session.requests[0][1] == {"lookback": "1y", "id": 4151}
    assert series.timestep == 86400


def test_default_api_base_is_v2():
    from ge500.config import DEFAULT_API_BASE

    assert DEFAULT_API_BASE.endswith("/api/v2/osrs")
