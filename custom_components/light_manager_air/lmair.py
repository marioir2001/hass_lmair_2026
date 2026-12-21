from __future__ import annotations

import json
import logging
import math
import re
from collections import deque
from contextlib import contextmanager
from html import unescape
import socket
import xml.etree.ElementTree as ET
from threading import Condition
from time import time
from typing import List, Optional
from urllib.parse import urlparse, parse_qsl

import requests
from requests import Response

_LOGGER = logging.getLogger(__name__)


class _LMConnector:
    """Handles the connection to the Light Manager, including discovery and code polling."""
    DEFAULT_TIMEOUT = 1000
    CONTROL_TIMEOUT = 3000
    COMMAND_KEY = "cmd"
    RECEIVE_IDENTIFIERS = ["rfhm,", "rfit,", "rffs,", "fske,", "rfke,"]  # List of valid identifiers
    DISCOVER_MESSAGE = "D"
    POLL_ENDPOINT = "/poll.htm"

    def __init__(self, url: str, username: str, password: str, adapter_ip: str = None):
        """
        :param url: URL for connecting to Light Manager, e.g., http://lmair
        :param username: LAN username
        :param password: LAN password
        :param adapter_ip: IP of the desired network adapter
        """
        self._lm_url = url
        self._adapter_ip: str | None = adapter_ip
        self._username: str = username
        self._password: str = password
        self._request_condition = Condition()
        self._request_active = False
        self._command_queue = deque()
        self._read_queue = deque()

    @contextmanager
    def _request_slot(self, is_command: bool):
        """Serialize requests, allowing queued commands to pass queued reads."""
        ticket = object()
        queue = self._command_queue if is_command else self._read_queue
        with self._request_condition:
            queue.append(ticket)
            try:
                self._request_condition.wait_for(
                    lambda: not self._request_active
                    and queue[0] is ticket
                    and (is_command or not self._command_queue)
                )
            except BaseException:
                queue.remove(ticket)
                self._request_condition.notify_all()
                raise
            queue.popleft()
            self._request_active = True
        try:
            yield
        finally:
            with self._request_condition:
                self._request_active = False
                self._request_condition.notify_all()

    def receive_radio_signals(self, timeout: int = None) -> list[dict[str, str]]:
        """Call the /poll.htm endpoint and returns any radio codes found.

        :return: List of received radio codes
        """
        signals = []

        response = self.send(self.POLL_ENDPOINT, check_response=False, timeout=timeout)

        if response.status_code not in (200, 204):
            raise ConnectionError(f"Radio polling failed with HTTP {response.status_code}")

        if response.status_code == 200:
            data = response.text.strip()
            if data:
                for line in data.splitlines():
                    line = line.strip()
                    if not line:
                        continue

                    # Log only bounded protocol-like lines, and only at DEBUG level.
                    if re.fullmatch(r"[A-Za-z0-9_,+.: -]{1,160}", line):
                        _LOGGER.debug("Radio polling response: %s", line)

                    for identifier in self.RECEIVE_IDENTIFIERS:
                        if line.startswith(identifier):
                            signal = line.split(",")
                            if signal[1].strip():
                                signals.append({"signal_type": signal[0], "signal_code": signal[1]})
                            break

        return signals

    @staticmethod
    def discover(wait_duration: int = None, discover_adapter_ip: str = None, discover_port: int = None) -> dict:
        """
        Discovers all devices in the local network.

        :param wait_duration: Optional. Duration in seconds of waiting for response.
        :param discover_adapter_ip: Optional. IP of the desired network adapter.
        :param discover_port: Optional. Broadcast port.
        :return: Returns a dict with IP addresses as keys and device info as value.
        """

        wait_duration = wait_duration or 3
        discover_port = discover_port or 30303

        adapter_ip = discover_adapter_ip or _LMConnector._get_default_adapter_ip()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)

        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind((adapter_ip, discover_port))
            sock.sendto(_LMConnector.DISCOVER_MESSAGE.encode(), ("255.255.255.255", discover_port))
            sock.settimeout(1)

            devices = {}
            start_time = time()

            while (time() - start_time) < wait_duration:
                try:
                    data, info = sock.recvfrom(1024)
                    if data:
                        [host, _] = info
                        devices[host] = data.decode()
                except socket.timeout:
                    continue
                except OSError:
                    continue

            return devices
        except Exception as e:
            raise ConnectionError("Unable to auto discover light manager air") from e
        finally:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def send(self, path: str, cmd: [str, str] = None, retry: bool = False, check_response: bool = True,
             timeout: int = None) -> Response:
        """Sends a command to the Light Manager.

        :param retry: if true it tries to retry the command once
        :param timeout: timeout in ms
        :param check_response: If true, the response is checked.
        :param path: Destination path.
        :param cmd: Command list of tuple.
        :return: Returns the response.
        """

        auth = None
        if self._username or self._password:
            auth = (self._username, self._password)

        is_command = cmd is not None
        # The Air can acknowledge a control request more slowly than a poll.
        # A read timeout after POST is ambiguous and must never replay it.
        default_timeout = self.CONTROL_TIMEOUT if is_command else self.DEFAULT_TIMEOUT
        timeout_seconds = (timeout or default_timeout) / 1000

        # A request already in progress cannot be interrupted. Pending commands
        # take precedence over reads and retain their relative order.
        with self._request_slot(is_command):
            for attempt in range(2 if retry else 1):
                try:
                    if is_command:
                        # Redirects (307/308) could repeat a physical command.
                        response = requests.post(
                            self._lm_url + path, data=cmd, auth=auth,
                            timeout=timeout_seconds, allow_redirects=False,
                        )
                    else:
                        response = requests.get(
                            self._lm_url + path, auth=auth, timeout=timeout_seconds,
                        )
                    break
                except requests.exceptions.RequestException as err:
                    if retry and attempt == 0 and (
                        not is_command or isinstance(err, requests.exceptions.ConnectTimeout)
                    ):
                        continue
                    raise ConnectionError(
                        f"No answer from light manager air ({type(err).__name__})"
                    ) from err

        if response.status_code == 401:
            raise ConnectionError("Wrong username or password!")

        if check_response and not 200 <= response.status_code < 300:
            raise ConnectionError(f"Request was not successful! (HTTP {response.status_code})")

        return response

    @staticmethod
    def _get_default_adapter_ip():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # Use Google's public DNS server to determine the default interface IP
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
        return ip

    def load_config(self) -> ET.Element:
        """Loads the config XML from the Light Manager."""
        config_response = self.send("/config.xml")
        try:
            return ET.fromstring(config_response.content.decode())
        except Exception as e:
            raise ConnectionError("Unable to load config") from e

    def load_params(self) -> dict[str, str]:
        """Loads the params from the Light Manager."""
        param_json = self.send("/params.json")
        try:
            params = json.loads(param_json.content.decode())
            if not isinstance(params, dict):
                raise ValueError("Expected a JSON object")
            return params
        except Exception as e:
            raise ConnectionError("Unable to load params") from e

    def load_weather(self) -> dict:
        """Loads the weather data from the Light Manager.

        :return: Weather data from weather.json
        """
        weather_response = self.send("/weather.json")
        try:
            weather = json.loads(weather_response.content.decode())
            if not isinstance(weather, dict):
                raise ValueError("Expected a JSON object")
            return weather
        except Exception as e:
            raise ConnectionError("Unable to load weather") from e

    def load_marker_states(self) -> str:
        """Updates the marker states from params.json."""
        params = self.load_params()
        states = params.get("marker state", "")
        if not isinstance(states, str):
            raise ConnectionError("Invalid marker state in params.json")
        return states

    def load_marker_names(self) -> dict[int, str]:
        """Load marker names from the local Light Manager WebIF.

        The dashboard exposes markers as elements like::

            <div class="mk" id="m0">Heizung Auto</div>

        WebIF marker IDs are zero-based (m0..m127), matching the marker IDs
        used internally by the integration.
        """
        html_text = None

        # Current Light Manager Air firmware serves the dashboard on the root
        # path. Keep /index.htm as a compatibility fallback for older firmware.
        for path in ("/", "/index.htm"):
            try:
                response = self.send(path, check_response=False)
            except ConnectionError:
                continue

            if response.status_code != 200:
                continue

            candidate = response.content.decode("utf-8", errors="replace")
            if 'id="m' in candidate or "id='m" in candidate:
                html_text = candidate
                break

        if not html_text:
            return {}

        marker_names: dict[int, str] = {}
        pattern = re.compile(
            r'<div\b[^>]*\bid=["\']m(\d+)["\'][^>]*>(.*?)</div>',
            re.IGNORECASE | re.DOTALL,
        )

        for marker_id_text, inner_html in pattern.findall(html_text):
            # Marker names are plain text in the current WebIF. Strip any
            # unexpected nested tags as a defensive fallback.
            name = re.sub(r"<[^>]+>", "", inner_html)
            name = unescape(name).strip()
            if name:
                marker_names[int(marker_id_text)] = name

        return marker_names

    @property
    def marker_states(self) -> str:
        """
        :return: Current marker states string
        """
        return self._marker_states


class _LMFixture:
    """Base class for all Light Manager fixtures."""

    def __init__(self, name: str):
        """
        :param name: Name of the fixture.
        """
        self._name = name

    @property
    def name(self):
        """
        :return: Name of the fixture.
        """
        return self._name

    def __str__(self) -> str:
        return f"{self.__class__.__name__} ({self._name})"


class _LMCommandContainer(_LMFixture):
    """Base class for objects that contain commands."""

    def __init__(self, name: str, connector: _LMConnector):
        """Initialize the command container.
        
        :param name: Name of the container
        :param connector: Light Manager connector
        """
        super().__init__(name)
        self._connector = connector
        self._commands: List[LMCommand] = []

    @property
    def commands(self) -> List[LMCommand]:
        """
        :return: List of all commands.
        """
        return self._commands


class LMCommand(_LMFixture):
    """Describes a callable command."""

    def __init__(self, connector: _LMConnector,
                 name: Optional[str] = None,
                 cmd: Optional[str] = None,
                 config: Optional[ET.Element] = None):
        """
        :param connector: Light Manager connector.
        :param name: Name of the command.
        :param cmd: Command of the command as tuple or string (e.g., [("cmd", "typ,it,did,0996,aid,215,acmd,0,seq,6")]).
        :param config: Command part of the config.xml (Optional. Only if name and param are None).
        """
        super().__init__(name or config.findtext("./name"))
        self._connector = connector
        if cmd is not None:
            self._cmd = (_LMConnector.COMMAND_KEY, cmd)
        else:
            self._cmd = config.findtext("./param")
            # replace old command with new scene command
            self._cmd = self._cmd.replace("scene=0&scene=", "cmd=idx,")
            self._cmd = parse_qsl(self._cmd)

    @property
    def name(self) -> str:
        """
        :return: Name of the command.
        """
        return self._name

    @property
    def cmd(self) -> [str, str]:
        """
        :return: Param data of the command.
        """
        return self._cmd

    def call(self) -> None:
        """
        Starts the command on the Light Manager.
        """
        # Convert the cmd parameter to a dict if it's a tuple
        if isinstance(self._cmd, tuple):
            cmd_dict = {self._cmd[0]: self._cmd[1]}
        else:
            cmd_dict = dict(self._cmd)

        _LOGGER.debug("Sending Light Manager command: %s", self._name)
        try:
            self._connector.send("/control", cmd=cmd_dict, retry=True)
        except ConnectionError as err:
            _LOGGER.warning(
                "Light Manager command failed: %s (%s)",
                self._name,
                type(err.__cause__ or err).__name__,
            )
            raise
        _LOGGER.debug("Light Manager acknowledged command: %s", self._name)


class LMActuator(_LMCommandContainer):
    """Describes an actuator."""

    def __init__(self, config: ET.Element, connector: _LMConnector):
        """
        :param config: Actuator part of the config.xml.
        :param connector: Light Manager connector.
        """
        super().__init__(config.findtext("./name"), connector)
        self._type = config.findtext("./type")
        self._commands = [LMCommand(connector, config=command) for command in config.findall("./commandlist/command")]

    @property
    def type(self) -> str:
        """
        :return: Type of the actuator.
        """
        return self._type


class LMMarker(_LMCommandContainer):
    """Describes a marker."""

    def __init__(self, marker_id: int, state: bool, connector: _LMConnector, name: str = None):
        """
        :param marker_id: Zero-based ID of the marker
        :param state: Current marker state
        :param connector: Light Manager connector
        :param name: Optional marker name from the Light Manager WebIF
        """
        super().__init__(name or f"Marker {marker_id + 1}", connector)
        self._marker_id = marker_id
        self._state = state
        self._commands = [
            LMCommand(connector, "on", f"typ,smk,{marker_id},1"),
            LMCommand(connector, "toggle", f"typ,smk,{marker_id},2"),
            LMCommand(connector, "off", f"typ,smk,{marker_id},0"),
        ]

    @property
    def marker_id(self) -> int:
        """
        :return: ID of the marker.
        """
        return self._marker_id

    @property
    def state(self) -> bool:
        """
        :return: Current state of the marker.
        """
        return self._state


class LMWeatherChannel(_LMFixture):
    """Describes a weather channel."""

    def __init__(self, channel_id: int, data: dict):
        """
        :param channel_id: ID of the channel
        :param data: Weather data for this channel
        """
        super().__init__(f"Weather Channel {channel_id}")
        self._channel_id = channel_id
        self._temperature = data.get("temperature")
        self._humidity = data.get("humidity")
        self._wind_speed = data.get("wind")
        self._wind_direction = data.get("direction")
        self._rain = data.get("rain")
        self._weather_id = data.get("weather id")
        self._weather_id = self._number(self._weather_id, int)

    @staticmethod
    def _number(value, convert):
        """Return a finite numeric value or None for absent/invalid data."""
        if isinstance(value, bool):
            return None
        try:
            number = convert(value)
            return number if math.isfinite(number) else None
        except (TypeError, ValueError, OverflowError):
            return None

    @property
    def channel_id(self) -> int:
        """Return the channel ID."""
        return self._channel_id

    @property
    def temperature(self) -> Optional[float]:
        """Return the temperature in °C."""
        return self._number(self._temperature, float)

    @property
    def humidity(self) -> Optional[int]:
        """Return the humidity in %."""
        return self._number(self._humidity, int)

    @property
    def wind_speed(self) -> Optional[float]:
        """Return the wind speed in km/h."""
        return self._number(self._wind_speed, float)

    @property
    def wind_direction(self) -> Optional[int]:
        """Return the wind direction in degrees."""
        return self._number(self._wind_direction, int)

    @property
    def rain(self) -> Optional[float]:
        """Return the rain amount in mm."""
        return self._number(self._rain, float)

    @property
    def weather_id(self) -> Optional[int]:
        """Return the weather ID."""
        return self._weather_id


class LMZone(_LMFixture):
    """Describes a group of actuators."""

    def __init__(self, config: ET.Element, connector: _LMConnector):
        """
        :param config: Zone part of the config.xml.
        :param connector: Light Manager connector.
        """
        super().__init__(config.findtext("./zonename"))
        self._actuators = []
        for actuator in config.findall("./actuators/actuator"):
            new_actuator = LMActuator(actuator, connector)
            if len(new_actuator.commands) > 0:
                self._actuators.append(new_actuator)

    @property
    def name(self) -> str:
        """
        :return: Name of the zone.
        """
        return self._name

    @property
    def actuators(self) -> List[LMActuator]:
        """
        :return: List of all included actuators.
        """
        return self._actuators


class LMAir(_LMFixture):
    """Handles communication with the JB Media Light Manager Air."""

    def __init__(self, url: str, username: str = None, password: str = None, adapter_ip: str = None):
        """
        Initiates a new LMAir instance with given data. Only url is mandatory.
        If username, password, or info is not given, it will be loaded from the device.

        :param url: URL for connecting to Light Manager, e.g., http://lmair.
        :param username: Optional. LAN username.
        :param password: Optional. LAN password.
        :param adapter_ip: Optional. IP of the network adapter connected to Light Manager.
        """
        super().__init__("Light Manager Air")

        if not url:
            raise ValueError("URL must be given.")

        if "://" not in url:
            url = "http://" + url

        parsed_url = urlparse(url)

        if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname:
            raise ValueError("Invalid Light Manager Air URL")
        if parsed_url.username is not None or parsed_url.password is not None:
            raise ValueError("Use the separate username and password fields")
        self._lm_hostname = parsed_url.hostname
        authority = f"[{self._lm_hostname}]" if ":" in self._lm_hostname else self._lm_hostname
        if parsed_url.port is not None:
            authority += f":{parsed_url.port}"
        self._lm_url = f"{parsed_url.scheme}://{authority}"
        self._username = username
        self._password = password
        self._connector = _LMConnector(self._lm_url, self._username, self._password, adapter_ip=adapter_ip)
        self._config = None
        self._marker_names: dict[int, str] | None = None

        # Load initial params
        params = self._connector.load_params()
        self._mac_address = params.get("mac addr")
        self._fw_version = params.get("firmware ver")
        self._ssid = params.get("ssid", "")
        if not all(isinstance(value, str) and value.strip()
                   for value in (self._mac_address, self._fw_version)):
            raise ConnectionError("Incomplete Light Manager Air identity in params.json")

    @property
    def username(self):
        """
        :return: Username of the Light Manager.
        """
        return self._username

    @property
    def password(self):
        """
        :return: Password of the Light Manager.
        """
        return self._password

    @property
    def mac_address(self):
        """
        :return: Host of the Light Manager.
        """
        return self._mac_address

    @property
    def host(self):
        """
        :return: Host of the Light Manager.
        """
        return self._lm_hostname

    @property
    def url(self) -> str:
        """Return the endpoint including its scheme and any explicit port."""
        return self._lm_url

    @property
    def fw_version(self):
        """
        :return: Firmware version of the Light Manager.
        """
        return self._fw_version

    @property
    def ssid(self):
        """
        :return: Currently connected WLAN SSID.
        """
        return self._ssid

    @staticmethod
    def discover(wait_duration: int = None, discover_adapter_ip: str = None, discover_port: int = None) -> List[LMAir]:
        """
        Discovers all devices in the local network.

        :param wait_duration: Optional. Duration in seconds of waiting for response.
        :param discover_adapter_ip: Optional. IP of the desired network adapter.
        :param discover_port: Optional. Broadcast port.
        :return: List of LMAir instances.
        """

        devices = _LMConnector.discover(
            wait_duration=wait_duration,
            discover_adapter_ip=discover_adapter_ip,
            discover_port=discover_port
        )

        def get_info_value(info: str, key: str) -> Optional[str]:
            pattern = re.compile(rf"{key}[ :](.+?)\r\n")
            result = pattern.search(info)
            if not result:
                return None
            return result.group(1).strip()

        return [LMAir(
            host,
            username=get_info_value(info, "Login"),
            password=get_info_value(info, "Pass"),
            adapter_ip=discover_adapter_ip
        ) for host, info in devices.items()]

    def load_radio_signals(self, timeout: int = None) -> list[dict[str, str]]:
        """Polls the /poll.htm endpoint once and returns any radio codes found.

        :return: List of received radio codes
        """
        return self._connector.receive_radio_signals(timeout)

    def send_raw_command(self, payload: str) -> None:
        """Send a raw /control command payload to the Light Manager Air.

        The payload is the value of the ``cmd`` field, for example
        ``typ,it,did,0996,aid,215,acmd,0,seq,6``.
        """
        command = LMCommand(self._connector, name="raw", cmd=payload)
        command.call()

    def load_config_xml_text(self, force_reload: bool = True) -> str:
        """Load and return the raw config.xml text from the Light Manager Air.

        When force_reload is true, the cached parsed XML is refreshed from the
        same raw text so that diagnostics and parsed fixtures use the same
        source data.
        """
        response = self._connector.send("/config.xml")
        xml_text = response.content.decode()
        if force_reload:
            self._config = ET.fromstring(xml_text)
        return xml_text

    def load_fixtures(self, force_reload: bool = False) -> (List[LMZone], List[LMCommand]):
        """Loads all fixtures (zones, actuators, and scenes).

        :param force_reload: If true, reloads config.xml from device even when cached.
        :return: Tuple with list of zones and list of scenes.
        """
        if force_reload or not self._config:
            self._config = self._connector.load_config()

        zones = [LMZone(zone, self._connector) for zone in self._config.findall("./zone")]
        scenes = [LMCommand(self._connector, config=scene) for scene in self._config.findall("./lightscenes/scene")]
        return zones, scenes

    def configuration_matches_fresh_snapshot(self) -> bool:
        """Require matching independent, structurally plausible XML before cleanup."""
        current = self._config
        if current is None:
            return False
        zones = current.findall("./zone")
        if not zones or any(not zone.findtext("./zonename") or zone.find("./actuators") is None for zone in zones):
            return False
        fresh = self._connector.load_config()
        return ET.tostring(current, encoding="utf-8") == ET.tostring(fresh, encoding="utf-8")

    def load_marker_names(self, force_reload: bool = False) -> dict[int, str]:
        """Return cached marker names, refreshing them from the WebIF when requested.

        Marker names are intentionally not fetched during every marker-state poll.
        They are loaded once per Light Manager instance (which also means after a
        Home Assistant integration reload/synchronization) and then cached.
        """
        if force_reload or self._marker_names is None:
            try:
                self._marker_names = self._connector.load_marker_names()
            except Exception as exc:  # Names are optional; marker states must keep working.
                _LOGGER.warning("Unable to load Light Manager marker names from WebIF: %s", exc)
                self._marker_names = {}

            if self._marker_names:
                _LOGGER.debug(
                    "Loaded %s marker names from Light Manager WebIF",
                    len(self._marker_names),
                )
            else:
                _LOGGER.debug("No marker names found in Light Manager WebIF; using fallback names")

        return self._marker_names

    def load_markers(self) -> List[LMMarker]:
        """Load all markers with current states and cached WebIF names.

        :return: List of all markers
        """
        marker_states = self._connector.load_marker_states()
        marker_names = self.load_marker_names()

        markers = []
        if marker_states:
            for i, state in enumerate(marker_states):
                if state in ["0", "1"]:  # Ignore invalid states
                    markers.append(LMMarker(
                        marker_id=i,
                        state=state == "1",
                        connector=self._connector,
                        name=marker_names.get(i),
                    ))

        return markers

    def load_weather_channels(self) -> List[LMWeatherChannel]:
        """Loads all weather channels.

        :return: List of weather channels with data
        """
        weather_data = self._connector.load_weather()

        channels = []
        for key, data in weather_data.items():
            match = re.fullmatch(r"channel(\d+)", key)
            if not match or not isinstance(data, dict):
                continue
            channel = LMWeatherChannel(int(match.group(1)), data)
            if channel.temperature is not None:
                channels.append(channel)

        return channels

    def send_command(self, command: Optional[str]):
        """Sends a custom command.

        :param command: Command to send (e.g., 'typ,it,did,0996,aid,215,acmd,0,seq,6').
        """
        LMCommand(self._connector, name="custom_command", cmd=command).call()

