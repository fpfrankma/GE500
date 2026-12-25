"""HTTP client for the OSRS Wiki Real-time Prices API (prices.runescape.wiki).

API v2 (verified against the live API on 2026-10-18; v1 contract was verified
2026-09-08 and v1 is still served but "may be removed in the future"):

  GET /mapping                  -> JSON array of item metadata objects
                                   {id, name, examine, members, lowalch, highalch,
                                    limit, value, icon}
  GET /latest                   -> {"data": {"<id>": {high, highTime, low, lowTime}}}
                                   Values nullable; integer prices; unix-second timestamps.
  GET /5m|/1h?timestamp=<unix>  -> {"data": {"<id>": {avgHighPrice, highPriceVolume,
                                    avgLowPrice, lowPriceVolume}}, "timestamp": <unix>}
                                   timestamp = start of the averaging window.
  GET /24h?timestamp=<unix>     -> same shape; window starts at UTC midnight. Not listed
                                   on the v2 docs page but served by v2 (checked 2026-10-18).
  GET /timeseries?lookback=<lb>&id=<id>
                                -> {"data": [{timestamp, avgHighPrice, avgLowPrice,
                                    highPriceVolume, lowPriceVolume}], "itemId": <id>,
                                    "startTimestamp", "endTimestamp", "timestep": <seconds>}
                                   lookback in 6h/24h/7d/30d/6m/1y. The timestep is NOT
                                   guaranteed by the source, so callers must check it.

Semantics notes:
  * "high" fields are averages of INSTANT-BUY transactions and "low" fields averages
    of INSTANT-SELL transactions, as defined by the wiki API. They are not an
    order-book bid/ask and must not be labeled as such.
  * Calling /1h or /24h WITHOUT a timestamp returns whatever interval the source
    has cached, which we observed lagging by hours/days. Always pass an explicit
    interval timestamp.
  * v2 averages carry up to two decimal places (v1 rounds them to whole gp, which
    is up to 10% on a 5 gp rune). JSON floats are parsed as Decimal so those
    decimals reach the numeric columns exactly. Prices can exceed 32-bit range.
  * The data behind the API changed on 2026-09-30: RuneLite clients only before,
    Jagex (all game clients) after. See ge500/source_panels.py.

Usage policy: descriptive User-Agent with contact (enforced), modest call rates,
bulk endpoints preferred. No website scraping.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import requests

from ge500.config import Config
from ge500.ingest.timestamps import from_unix, to_unix

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# Including a connection that drops while the body is being read.
RETRYABLE_ERRORS = (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError,
                    requests.exceptions.ContentDecodingError)


class WikiApiError(Exception):
    """The API could not be reached or kept failing after retries."""


class MalformedResponseError(WikiApiError):
    """The API responded, but not in the shape our contract expects."""


@dataclass
class IntervalPrices:
    """Parsed /1h or /24h response."""

    interval_start: datetime  # source-reported start of the averaging window
    data: dict[str, dict]     # item_id (str) -> price/volume fields
    raw: bytes


@dataclass
class Timeseries:
    item_id: int
    points: list[dict]
    raw: bytes
    timestep: int | None = None  # seconds between points, as the source reports it


class WikiClient:
    def __init__(self, config: Config, session: requests.Session | None = None, sleep=time.sleep):
        self._config = config
        self._session = session or requests.Session()
        self._session.headers["User-Agent"] = config.user_agent
        self._sleep = sleep

    def _get(self, path: str, params: dict | None = None) -> tuple[object, bytes]:
        """GET with timeout + exponential backoff. Returns (parsed_json, raw_bytes)."""
        url = f"{self._config.api_base}{path}"
        last_error: Exception | None = None
        for attempt in range(self._config.max_retries + 1):
            if attempt:
                delay = self._config.backoff_base * (2 ** (attempt - 1))
                log.warning("retrying %s (attempt %d/%d) in %.1fs: %s",
                            path, attempt + 1, self._config.max_retries + 1, delay, last_error)
                self._sleep(delay)
            try:
                resp = self._session.get(url, params=params, timeout=self._config.http_timeout)
            except RETRYABLE_ERRORS as exc:
                last_error = exc
                continue
            if resp.status_code in RETRYABLE_STATUS:
                last_error = WikiApiError(f"HTTP {resp.status_code} from {path}")
                continue
            if resp.status_code != 200:
                raise WikiApiError(f"HTTP {resp.status_code} from {path}: {resp.text[:200]}")
            raw = resp.content
            try:
                return json.loads(raw, parse_float=Decimal), raw
            except ValueError as exc:
                raise MalformedResponseError(f"non-JSON response from {path}") from exc
        raise WikiApiError(f"giving up on {path} after {self._config.max_retries + 1} attempts: {last_error}")

    # ---- typed endpoint wrappers -------------------------------------------------

    def mapping(self) -> tuple[list[dict], bytes]:
        parsed, raw = self._get("/mapping")
        if not isinstance(parsed, list) or not parsed:
            raise MalformedResponseError("/mapping did not return a non-empty JSON array")
        return parsed, raw

    def latest(self) -> tuple[dict[str, dict], bytes]:
        parsed, raw = self._get("/latest")
        data = parsed.get("data") if isinstance(parsed, dict) else None
        if not isinstance(data, dict) or not data:
            raise MalformedResponseError("/latest did not return a non-empty data object")
        return data, raw

    def _interval_endpoint(self, path: str, interval_start: datetime) -> IntervalPrices:
        parsed, raw = self._get(path, params={"timestamp": to_unix(interval_start)})
        if not isinstance(parsed, dict):
            raise MalformedResponseError(f"{path} did not return a JSON object")
        data, ts = parsed.get("data"), parsed.get("timestamp")
        if not isinstance(data, dict) or not isinstance(ts, int):
            raise MalformedResponseError(f"{path} missing 'data' object or 'timestamp'")
        actual = from_unix(ts)
        if actual != interval_start:
            # Trust the source's own interval label; the caller decides what to do.
            log.warning("%s returned interval %s instead of requested %s", path, actual, interval_start)
        return IntervalPrices(interval_start=actual, data=data, raw=raw)

    def five_min(self, interval_start: datetime) -> IntervalPrices:
        return self._interval_endpoint("/5m", interval_start)

    def hour(self, interval_start: datetime) -> IntervalPrices:
        return self._interval_endpoint("/1h", interval_start)

    def day(self, interval_start: datetime) -> IntervalPrices:
        return self._interval_endpoint("/24h", interval_start)

    def timeseries(self, item_id: int, lookback: str = "1y") -> Timeseries:
        parsed, raw = self._get("/timeseries", params={"lookback": lookback, "id": item_id})
        points = parsed.get("data") if isinstance(parsed, dict) else None
        if not isinstance(points, list):
            raise MalformedResponseError("/timeseries missing 'data' array")
        step = parsed.get("timestep")
        return Timeseries(item_id=item_id, points=points, raw=raw,
                          timestep=step if isinstance(step, int) else None)
