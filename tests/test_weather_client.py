from datetime import date

import requests

from weather_client import WeatherClient

TODAY = date(2026, 8, 2)

HOUSTON_RESULT = {
    "name": "Houston", "admin1": "Texas", "country": "United States",
    "latitude": 29.76, "longitude": -95.37,
}


class FakeResponse:
    def __init__(self, json_data, ok=True):
        self._json = json_data
        self._ok = ok

    def raise_for_status(self):
        if not self._ok:
            raise requests.RequestException("boom")

    def json(self):
        return self._json


class FakeSession:
    """Returns geocoding then forecast payloads in order; counts calls."""

    def __init__(self, geo_response, forecast_response):
        self.geo_response = geo_response
        self.forecast_response = forecast_response
        self.calls = 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        if "geocoding" in url:
            return self.geo_response
        return self.forecast_response


def test_get_forecast_returns_condition_and_temps():
    geo = FakeResponse({"results": [HOUSTON_RESULT]})
    forecast = FakeResponse({
        "daily": {
            "time": ["2026-08-02"],
            "weathercode": [0],
            "temperature_2m_max": [95.0],
            "temperature_2m_min": [75.0],
        }
    })
    session = FakeSession(geo, forecast)
    client = WeatherClient(session=session)

    result = client.get_forecast("Houston, Texas", TODAY)
    assert result == {"condition": "clear", "temp_min": 75.0, "temp_max": 95.0}


def test_repeated_calls_use_cache_not_new_requests():
    geo = FakeResponse({"results": [HOUSTON_RESULT]})
    forecast = FakeResponse({
        "daily": {"time": ["2026-08-02"], "weathercode": [1],
                  "temperature_2m_max": [90.0], "temperature_2m_min": [70.0]}
    })
    session = FakeSession(geo, forecast)
    client = WeatherClient(session=session)

    client.get_forecast("Houston, Texas", TODAY)
    client.get_forecast("Houston, Texas", TODAY)
    assert session.calls == 2  # one geocode + one forecast call, not four


def test_unknown_city_returns_none():
    geo = FakeResponse({"results": []})
    forecast = FakeResponse({})
    session = FakeSession(geo, forecast)
    client = WeatherClient(session=session)
    assert client.get_forecast("Nowhereville", TODAY) is None


def test_network_failure_returns_none_gracefully():
    geo = FakeResponse({}, ok=False)
    forecast = FakeResponse({})
    session = FakeSession(geo, forecast)
    client = WeatherClient(session=session)
    assert client.get_forecast("Houston, Texas", TODAY) is None


def test_search_cities_returns_formatted_candidates():
    geo = FakeResponse({"results": [
        HOUSTON_RESULT,
        {"name": "Houston", "admin1": "British Columbia", "country": "Canada",
         "latitude": 49.15, "longitude": -122.75},
    ]})
    session = FakeSession(geo, FakeResponse({}))
    client = WeatherClient(session=session)

    candidates = client.search_cities("Houston")
    assert len(candidates) == 2
    assert WeatherClient.format_city_label(candidates[0]) == "Houston, Texas, United States"
    assert WeatherClient.format_city_label(candidates[1]) == "Houston, British Columbia, Canada"


def test_search_cities_empty_query_returns_empty_without_a_request():
    session = FakeSession(FakeResponse({}), FakeResponse({}))
    client = WeatherClient(session=session)
    assert client.search_cities("   ") == []
    assert session.calls == 0


def test_get_forecast_by_coords_skips_geocoding():
    forecast = FakeResponse({
        "daily": {"time": ["2026-08-02"], "weathercode": [2],
                  "temperature_2m_max": [88.0], "temperature_2m_min": [72.0]}
    })
    session = FakeSession(FakeResponse({"results": []}), forecast)
    client = WeatherClient(session=session)

    result = client.get_forecast_by_coords(29.76, -95.37, TODAY)
    assert result == {"condition": "partly cloudy", "temp_min": 72.0, "temp_max": 88.0}
    assert session.calls == 1  # no geocoding call needed
