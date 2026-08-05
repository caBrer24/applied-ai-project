from datetime import date

import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather codes -> human-readable condition, per Open-Meteo's docs.
WMO_CONDITIONS = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    71: "light snow", 73: "snow", 75: "heavy snow",
    80: "rain showers", 81: "rain showers", 82: "violent rain showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


class WeatherClient:
    """Looks up city matches and day forecasts via Open-Meteo (no API key required)."""

    def __init__(self, session=None, timeout: float = 5.0):
        self._session = session or requests
        self._timeout = timeout
        self._cache: dict[tuple, dict | None] = {}
        self._geocode_cache: dict[str, dict | None] = {}

    def search_cities(self, query: str, count: int = 5) -> list[dict]:
        """Return up to `count` matching cities {name, admin1, country, latitude, longitude}, or [] on failure."""
        if not query.strip():
            return []
        try:
            resp = self._session.get(
                GEOCODING_URL, params={"name": query, "count": count}, timeout=self._timeout
            )
            resp.raise_for_status()
            results = resp.json().get("results") or []
            return [
                {
                    "name": r["name"],
                    "admin1": r.get("admin1"),
                    "country": r.get("country"),
                    "latitude": r["latitude"],
                    "longitude": r["longitude"],
                }
                for r in results
            ]
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return []

    @staticmethod
    def format_city_label(city: dict) -> str:
        parts = [city["name"]]
        if city.get("admin1"):
            parts.append(city["admin1"])
        if city.get("country"):
            parts.append(city["country"])
        return ", ".join(parts)

    def get_forecast_by_coords(
        self, latitude: float, longitude: float, for_date: date, temperature_unit: str = "fahrenheit"
    ) -> dict | None:
        """Return {"condition", "temp_min", "temp_max"} for the coords/date, or None on any failure."""
        cache_key = (round(latitude, 2), round(longitude, 2), for_date.isoformat(), temperature_unit)
        if cache_key in self._cache:
            return self._cache[cache_key]

        forecast = self._fetch_forecast(latitude, longitude, for_date, temperature_unit)
        self._cache[cache_key] = forecast
        return forecast

    def get_forecast(self, city: str, for_date: date, temperature_unit: str = "fahrenheit") -> dict | None:
        """Convenience wrapper: geocode a city name (best match, cached) then fetch its forecast."""
        geocode_key = city.strip().lower()
        if geocode_key in self._geocode_cache:
            match = self._geocode_cache[geocode_key]
        else:
            matches = self.search_cities(city, count=1)
            match = matches[0] if matches else None
            self._geocode_cache[geocode_key] = match

        if not match:
            return None
        return self.get_forecast_by_coords(match["latitude"], match["longitude"], for_date, temperature_unit)

    def _fetch_forecast(self, latitude, longitude, for_date, temperature_unit) -> dict | None:
        try:
            resp = self._session.get(
                FORECAST_URL,
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "daily": "weathercode,temperature_2m_max,temperature_2m_min",
                    "temperature_unit": temperature_unit,
                    "timezone": "auto",
                    "start_date": for_date.isoformat(),
                    "end_date": for_date.isoformat(),
                },
                timeout=self._timeout,
            )
            resp.raise_for_status()
            daily = resp.json().get("daily")
            if not daily or not daily.get("time"):
                return None

            code = daily["weathercode"][0]
            return {
                "condition": WMO_CONDITIONS.get(code, "unknown"),
                "temp_min": daily["temperature_2m_min"][0],
                "temp_max": daily["temperature_2m_max"][0],
            }
        except (requests.RequestException, KeyError, IndexError, ValueError, TypeError):
            return None
