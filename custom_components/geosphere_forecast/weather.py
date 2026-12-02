"""Weather-Entity mit stündlicher und täglicher Vorhersage."""

from __future__ import annotations

from typing import Any

from homeassistant.components.weather import (
    Forecast,
    SingleCoordinatorWeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.const import (
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfSpeed,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import ATTRIBUTION, CONF_TEMPERATURE_ENTITY, SYMBOL_TEXT
from .coordinator import GeoSphereConfigEntry, GeoSphereCoordinator
from .entity import GeoSphereEntity

# Interne Hilfsfelder, die nicht in die Vorhersage gehören. Alle übrigen
# Zusatzfelder (Strahlung, Schneefallgrenze, CAPE, Sonnenschein, Bandbreiten …)
# reicht HA unverändert durch – nutzbar über weather.get_forecasts.
_INTERNAL_KEYS = {"symbol", "hours_covered", "date"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GeoSphereConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([GeoSphereWeather(entry.runtime_data)])


class GeoSphereWeather(GeoSphereEntity, SingleCoordinatorWeatherEntity[GeoSphereCoordinator]):
    """GeoSphere Wetter (NWP 1 km + Nowcast)."""

    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_native_precipitation_unit = UnitOfPrecipitationDepth.MILLIMETERS
    _attr_supported_features = (
        WeatherEntityFeature.FORECAST_HOURLY
        | WeatherEntityFeature.FORECAST_DAILY
        | WeatherEntityFeature.FORECAST_TWICE_DAILY
    )

    def __init__(self, coordinator: GeoSphereCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_weather"
        self._temp_entity: str | None = coordinator.config_entry.options.get(
            CONF_TEMPERATURE_ENTITY
        ) or None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._temp_entity:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass, [self._temp_entity], self._on_temp_change
                )
            )

    @callback
    def _on_temp_change(self, event: Event[EventStateChangedData]) -> None:
        self.async_write_ha_state()

    def _own_temperature(self) -> float | None:
        """Temperatur des eigenen Sensors in °C, None wenn nicht verfügbar."""
        if not self._temp_entity or self.hass is None:
            return None
        state = self.hass.states.get(self._temp_entity)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = state.attributes.get("unit_of_measurement")
        if unit and unit != UnitOfTemperature.CELSIUS:
            try:
                value = TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS)
            except Exception:  # noqa: BLE001 - unbekannte Einheit
                return None
        return round(value, 1)

    @property
    def _cur(self) -> dict[str, Any]:
        return self.coordinator.data.current

    @property
    def condition(self) -> str | None:
        return self._cur.get("condition")

    @property
    def native_temperature(self) -> float | None:
        own = self._own_temperature()
        return own if own is not None else self._cur.get("temperature")

    @property
    def native_dew_point(self) -> float | None:
        return self._cur.get("dew_point")

    @property
    def humidity(self) -> float | None:
        return self._cur.get("humidity")

    @property
    def native_pressure(self) -> float | None:
        return self._cur.get("pressure")

    @property
    def native_wind_speed(self) -> float | None:
        return self._cur.get("wind_speed")

    @property
    def native_wind_gust_speed(self) -> float | None:
        return self._cur.get("wind_gust")

    @property
    def wind_bearing(self) -> float | None:
        return self._cur.get("wind_bearing")

    @property
    def cloud_coverage(self) -> float | None:
        return self._cur.get("cloud_coverage")

    @property
    def uv_index(self) -> float | None:
        return self._cur.get("uv_index")

    @property
    def attribution(self) -> str:
        if self.coordinator.use_extended:
            return f"{ATTRIBUTION}; Tage ab Modellende: Open-Meteo (CC BY 4.0)"
        return ATTRIBUTION

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sy = self._cur.get("symbol")
        ref = self.coordinator.data.nwp.reference_time
        return {
            "weather_symbol": int(sy) if sy is not None else None,
            "weather_text": SYMBOL_TEXT.get(int(sy)) if sy is not None else None,
            "model_run": ref.isoformat() if ref else None,
            "condition_source": self._cur.get("condition_source"),
            "temperature_source": (
                self._temp_entity
                if self._own_temperature() is not None
                else self._cur.get("temperature_source", "geosphere")
            ),
        }

    @callback
    def _async_forecast_hourly(self) -> list[Forecast] | None:
        return _clean(self.coordinator.data.hourly)

    @callback
    def _async_forecast_daily(self) -> list[Forecast] | None:
        return _clean(self.coordinator.data.daily)

    @callback
    def _async_forecast_twice_daily(self) -> list[Forecast] | None:
        return _clean(self.coordinator.data.twice_daily)


def _clean(items: list[dict[str, Any]]) -> list[Forecast]:
    return [
        Forecast(**{k: v for k, v in item.items() if k not in _INTERNAL_KEYS and v is not None})
        for item in items
    ]
