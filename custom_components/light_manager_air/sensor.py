"""Sensor platform for Light Manager Air."""
import logging
from collections import deque

from homeassistant.components.sensor import (
    SensorEntity,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfTemperature,
    PERCENTAGE,
    CONF_HOST,
    EntityCategory,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .base_entity import LightManagerAirBaseEntity
from .const import DOMAIN, WEATHER_CHANNEL_NAME_TEMPLATE
from .coordinator import DATA_UPDATE_EVENT, LightManagerAirCoordinator, RADIO_SIGNAL_EVENT
from .weather import WeatherChannelMixin

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Light Manager Air sensor entities."""
    coordinator: LightManagerAirCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities = [
        LightManagerAirLastRadioSignalSensor(coordinator),
        LightManagerAirIPAddressSensor(coordinator),
        LightManagerAirConnectionStatusSensor(coordinator),
        LightManagerAirCountSensor(coordinator, "zone_count", "zones", "mdi:folder-home", lambda c: len(c.zones)),
        LightManagerAirCountSensor(coordinator, "actuator_count", "actuators", "mdi:devices", lambda c: sum(len(zone.actuators) for zone in c.zones)),
        LightManagerAirCountSensor(coordinator, "scene_count", "scenes", "mdi:movie-open", lambda c: len(c.scenes)),
        LightManagerAirCountSensor(coordinator, "marker_count", "markers", "mdi:bookmark-check-outline", lambda c: len(c.markers)),
    ]

    async_add_entities(entities)
    added_channels: set[tuple[str, int]] = set()

    @callback
    def async_add_weather_sensors(event=None):
        """Add sensors when weather channels first become available."""
        if event is not None and event.data.get("device_id") != coordinator.device_id:
            return
        new_entities = []
        for channel in coordinator.weather_channels:
            if channel.weather_id:
                continue
            temperature_key = ("temperature", channel.channel_id)
            if channel.temperature != "" and temperature_key not in added_channels:
                new_entities.append(LightManagerAirTemperatureSensor(coordinator, channel))
                added_channels.add(temperature_key)
            humidity_key = ("humidity", channel.channel_id)
            if channel.humidity is not None and channel.humidity > 0 and humidity_key not in added_channels:
                new_entities.append(LightManagerAirHumiditySensor(coordinator, channel))
                added_channels.add(humidity_key)
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(hass.bus.async_listen(DATA_UPDATE_EVENT, async_add_weather_sensors))
    async_add_weather_sensors()

class LightManagerAirTemperatureSensor(LightManagerAirBaseEntity, WeatherChannelMixin, SensorEntity):
    """Temperature sensor for Light Manager Air."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator: LightManagerAirCoordinator, channel) -> None:
        """Initialize the sensor."""
        self.weather_channel_id = channel.channel_id
        
        name_suffix = WEATHER_CHANNEL_NAME_TEMPLATE.format(channel.channel_id)
        
        super().__init__(
            coordinator=coordinator,
            command_container=channel,
            unique_id_suffix=f"temperature_{channel.channel_id}"
        )
        
        self._attr_name = name_suffix

    @property
    def native_value(self) -> float | None:
        """Return the temperature."""
        channel = self._get_weather_channel()
        return channel.temperature if channel else None

class LightManagerAirHumiditySensor(LightManagerAirBaseEntity, WeatherChannelMixin, SensorEntity):
    """Humidity sensor for Light Manager Air."""

    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator: LightManagerAirCoordinator, channel) -> None:
        """Initialize the sensor."""
        self.weather_channel_id = channel.channel_id
        
        name_suffix = WEATHER_CHANNEL_NAME_TEMPLATE.format(channel.channel_id)
        
        super().__init__(
            coordinator=coordinator,
            command_container=channel,
            unique_id_suffix=f"humidity_{channel.channel_id}"
        )
        
        self._attr_name = name_suffix

    @property
    def native_value(self) -> int | None:
        """Return the humidity."""
        channel = self._get_weather_channel()
        return channel.humidity if channel else None 


class LightManagerAirDiagnosticSensor(SensorEntity):
    """Base class for Light Manager Air diagnostic sensors."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: LightManagerAirCoordinator, unique_suffix: str, translation_key: str, icon: str | None = None) -> None:
        """Initialize the diagnostic sensor."""
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.device_id}_{unique_suffix}"
        self._attr_device_info = coordinator.device_info
        self._attr_translation_key = translation_key
        if icon:
            self._attr_icon = icon


class LightManagerAirIPAddressSensor(LightManagerAirDiagnosticSensor):
    """Sensor exposing the configured Light Manager Air IP/host."""

    def __init__(self, coordinator: LightManagerAirCoordinator) -> None:
        """Initialize the IP address sensor."""
        super().__init__(coordinator, "ip_address", "ip_address", "mdi:ip-network")

    @property
    def native_value(self) -> str | None:
        """Return configured IP/host."""
        return self._coordinator.entry.data.get(CONF_HOST)


class LightManagerAirConnectionStatusSensor(LightManagerAirDiagnosticSensor):
    """Sensor exposing whether the coordinator currently considers the hub online."""

    def __init__(self, coordinator: LightManagerAirCoordinator) -> None:
        """Initialize the connection status sensor."""
        super().__init__(coordinator, "connection_status", "connection_status", "mdi:lan-connect")

    _attr_should_poll = False

    async def async_added_to_hass(self) -> None:
        """Subscribe to health checks and release the listener on removal."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._coordinator.async_add_listener(self.async_write_ha_state)
        )

    @property
    def extra_state_attributes(self):
        """Expose health-check diagnostics since the integration loaded."""
        return {
            "last_successful_check": self._coordinator.health_last_success,
            "failed_checks": self._coordinator.health_error_count,
            "consecutive_failed_checks": self._coordinator._health_failures,
            "polling": {
                name: {
                    "enabled": handler._unsubscribe is not None,
                    "attempts": handler.attempts,
                    "successes": handler.successes,
                    "failures": handler.failures,
                    "last_success": handler.last_success,
                    "last_failure": handler.last_failure,
                    "last_failure_type": handler.last_failure_type,
                    "last_result_count": handler.last_result_count,
                    "skipped_overlaps": handler.skipped_overlaps,
                    "skipped_backoff": handler.skipped_backoff,
                    "consecutive_failures": handler.consecutive_failures,
                    "discarded_updates": handler.discarded_updates,
                }
                for name, handler in self._coordinator._update_handlers.items()
            },
        }

    @property
    def native_value(self) -> str:
        """Return online/offline status."""
        if self._coordinator.light_manager and self._coordinator.last_update_success:
            return "online"
        return "offline"


class LightManagerAirCountSensor(LightManagerAirDiagnosticSensor):
    """Sensor exposing counts from the loaded Light Manager Air XML."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LightManagerAirCoordinator, unique_suffix: str, name: str, icon: str, value_fn) -> None:
        """Initialize the count sensor."""
        super().__init__(coordinator, unique_suffix, name, icon)
        self._value_fn = value_fn

    @property
    def native_value(self) -> int:
        """Return the current count."""
        return int(self._value_fn(self._coordinator))


class LightManagerAirLastRadioSignalSensor(SensorEntity):
    """Sensor exposing received Light Manager Air radio signal information."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_radio_signal"
    _attr_icon = "mdi:radio-tower"

    def __init__(self, coordinator: LightManagerAirCoordinator) -> None:
        """Initialize the last radio signal sensor."""
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.device_id}_last_radio_signal"
        self._attr_device_info = coordinator.device_info
        self._last_signal_data: dict | None = None
        self._last_received = None
        self._signal_count = 0
        self._repeat_count = 0
        self._history = deque(maxlen=20)

    @property
    def native_value(self) -> str | None:
        """Return the last received radio code."""
        if self._last_signal_data:
            return self._last_signal_data.get("code")
        return None

    @property
    def extra_state_attributes(self) -> dict:
        """Return additional information about the last received signal."""
        code = self.native_value
        protocol, raw_code = _parse_radio_code(code)

        attrs = {
            "code": code,
            "protocol": protocol,
            "raw_code": raw_code,
            "signal_count": self._signal_count,
            "repeat_count": self._repeat_count,
            "history": list(self._history),
        }

        if self._last_received is not None:
            received_at = self._last_received.isoformat()
            attrs["last_received"] = received_at
            # Keep the old attribute name for compatibility with existing automations.
            attrs["received_at"] = received_at

        # Keep any future payload fields from the event without overwriting the normalized fields above.
        for key, value in (self._last_signal_data or {}).items():
            attrs.setdefault(key, value)

        return attrs

    async def async_added_to_hass(self) -> None:
        """Register callbacks."""
        self.async_on_remove(
            self.hass.bus.async_listen(RADIO_SIGNAL_EVENT, self._handle_radio_signal)
        )

    @callback
    def _handle_radio_signal(self, event) -> None:
        """Handle a received radio signal event."""
        signal_data = dict(event.data or {})
        code = signal_data.get("code")
        now = dt_util.utcnow()
        protocol, raw_code = _parse_radio_code(code)

        if code and self.native_value == code:
            self._repeat_count += 1
        else:
            self._repeat_count = 1 if code else 0

        self._last_signal_data = signal_data
        self._last_received = now
        self._signal_count += 1

        self._history.appendleft(
            {
                "code": code,
                "protocol": protocol,
                "raw_code": raw_code,
                "received_at": now.isoformat(),
                "repeat_count": self._repeat_count,
            }
        )
        self.async_write_ha_state()


def _parse_radio_code(code: str | None) -> tuple[str | None, str | None]:
    """Split a Light Manager radio code into protocol and raw code parts."""
    if not isinstance(code, str) or not code:
        return None, None

    if "_" not in code:
        return None, code

    protocol, raw_code = code.split("_", 1)
    return protocol.upper(), raw_code

