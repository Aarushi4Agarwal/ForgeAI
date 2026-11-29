"""Current weather via Open-Meteo (keyless public API).

Two calls: geocode the place name, then fetch current conditions. Network
problems and unknown places raise ``ToolError`` with a clear message. The
agent must report the failure, never invent weather.
"""

from __future__ import annotations

from typing import Annotated

import httpx
from pydantic import BaseModel, Field, StringConstraints

from app.services.tools.base import Tool, ToolContext, ToolError

# WMO weather interpretation codes (subset), https://open-meteo.com/en/docs
WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "depositing rime fog",
    51: "light drizzle", 53: "drizzle", 55: "dense drizzle", 61: "slight rain", 63: "rain", 65: "heavy rain",
    71: "slight snow", 73: "snow", 75: "heavy snow", 80: "rain showers", 81: "heavy rain showers",
    82: "violent rain showers", 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}


class WeatherInput(BaseModel):
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)] = Field(
        description="City or port name, e.g. 'Rotterdam'."
    )


class WeatherOutput(BaseModel):
    location: str
    country: str | None
    latitude: float
    longitude: float
    observed_at: str
    temperature_c: float
    wind_speed_kmh: float
    wind_direction_deg: float | None
    conditions: str
    source: str = "Open-Meteo"


class WeatherTool(Tool):
    tool_id = "weather"
    name = "Weather (Open-Meteo)"
    description = "Returns current weather conditions for a named place."
    input_model = WeatherInput
    output_model = WeatherOutput
    requires_network = True
    usage_restrictions = [
        "Only for questions about current weather. Not for forecasts, climate or historical data.",
        "State the observation time and that the source is Open-Meteo.",
        "If the call fails, say the weather service is unavailable. Never estimate weather.",
    ]

    def execute(self, arguments: WeatherInput, context: ToolContext) -> WeatherOutput:  # type: ignore[override]
        try:
            with httpx.Client(timeout=context.http_timeout_seconds, transport=context.http_transport) as client:
                geo = client.get(context.weather_geocoding_url, params={"name": arguments.location, "count": 1})
                geo.raise_for_status()
                places = geo.json().get("results") or []
                if not places:
                    raise ToolError(f"No place called '{arguments.location}' was found.")
                place = places[0]
                forecast = client.get(
                    context.weather_forecast_url,
                    params={
                        "latitude": place["latitude"],
                        "longitude": place["longitude"],
                        "current": "temperature_2m,wind_speed_10m,wind_direction_10m,weather_code",
                    },
                )
                forecast.raise_for_status()
                current = forecast.json()["current"]
        except httpx.HTTPError as exc:
            raise ToolError(f"The weather service is unavailable ({type(exc).__name__}).") from exc
        except (KeyError, ValueError, TypeError) as exc:
            raise ToolError("The weather service returned an unexpected response.") from exc

        return WeatherOutput(
            location=place.get("name", arguments.location),
            country=place.get("country"),
            latitude=place["latitude"],
            longitude=place["longitude"],
            observed_at=current["time"],
            temperature_c=current["temperature_2m"],
            wind_speed_kmh=current["wind_speed_10m"],
            wind_direction_deg=current.get("wind_direction_10m"),
            conditions=WEATHER_CODES.get(int(current.get("weather_code", -1)), "unknown"),
        )
