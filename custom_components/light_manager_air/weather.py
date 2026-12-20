"""Weather platform for Light Manager Air."""
import logging
from typing import Any

from homeassistant.components.weather import (
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    UnitOfTemperature,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfPrecipitationDepth,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    WEATHER_CHANNEL_NAME_TEMPLATE,
    HA_CONDITION_MAP,
)
from .coordinator import DATA_UPDATE_EVENT, LightManagerAirCoordinator
from .base_entity import LightManagerAirBaseEntity

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Light Manager Air weather entities."""
    coordinator: LightManagerAirCoordinator = hass.data[DOMAIN][entry.entry_id]

    added_channels: set[int] = set()

    @callback
    def async_add_weather_entities(event=None):
        """Add channels when weather data becomes available."""
        if event is not None and event.data.get("device_id") != coordinator.device_id:
            return
        new_entities = []
        for channel in coordinator.weather_channels:
            if channel.weather_id and channel.channel_id not in added_channels:
                new_entities.append(LightManagerAirWeather(coordinator, channel))
                added_channels.add(channel.channel_id)
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(hass.bus.async_listen(DATA_UPDATE_EVENT, async_add_weather_entities))
    async_add_weather_entities()

class WeatherChannelMixin:
    """Mixin to handle weather channel access."""

    def _get_weather_channel(self):
        """Get the weather channel for this entity.

        Returns:
            The weather channel object or None if not found.
        """
        for channel in self._coordinator.weather_channels:
            if channel.channel_id == self.weather_channel_id:
                return channel
        return None

class LightManagerAirWeather(LightManagerAirBaseEntity, WeatherChannelMixin, WeatherEntity):
    """Representation of a Light Manager Air weather entity."""

    def __init__(self, coordinator: LightManagerAirCoordinator, channel) -> None:
        """Initialize the weather entity."""
        self.weather_channel_id = channel.channel_id

        super().__init__(
            coordinator=coordinator,
            command_container=channel,
            unique_id_suffix=f"weather_{channel.channel_id}"
        )

        self._attr_name = WEATHER_CHANNEL_NAME_TEMPLATE.format(channel.channel_id)
        self._attr_native_temperature_unit = UnitOfTemperature.CELSIUS
        self._attr_native_pressure_unit = UnitOfPressure.HPA
        self._attr_native_wind_speed_unit = UnitOfSpeed.KILOMETERS_PER_HOUR
        self._attr_native_precipitation_unit = UnitOfPrecipitationDepth.MILLIMETERS

    @property
    def condition(self) -> str | None:
        """Return the condition from the latest weather channel data."""
        channel = self._get_weather_channel()
        return HA_CONDITION_MAP.get(channel.weather_id) if channel else None

    @property
    def native_temperature(self) -> float | None:
        """Return the current temperature."""
        channel = self._get_weather_channel()
        return channel.temperature if channel else None

    @property
    def humidity(self) -> int | None:
        """Return the current humidity."""
        channel = self._get_weather_channel()
        return channel.humidity if channel else None

    @property
    def native_wind_speed(self) -> float | None:
        """Return the current wind speed."""
        channel = self._get_weather_channel()
        return channel.wind_speed if channel else None

    @property
    def wind_bearing(self) -> float | None:
        """Return the current wind bearing in degrees."""
        channel = self._get_weather_channel()
        return channel.wind_direction if channel else None

    @property
    def native_precipitation(self) -> float | None:
        """Return the current precipitation amount in mm."""
        channel = self._get_weather_channel()
        return channel.rain if channel else None
