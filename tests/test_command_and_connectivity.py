import ast
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import requests

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'
spec = importlib.util.spec_from_file_location('lmair_test', root / 'lmair.py')
lmair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lmair)


def test_commands_are_not_repeated_after_read_timeout():
    connector = lmair._LMConnector('http://example.test', '', '', adapter_ip='127.0.0.1')
    with patch.object(lmair.requests, 'post', side_effect=requests.exceptions.ReadTimeout()) as post:
        try:
            connector.send('/control', cmd={'cmd': 'toggle'}, retry=True)
        except ConnectionError:
            pass
        else:
            raise AssertionError('Expected connection error')
        assert post.call_count == 1


def test_connect_timeout_retry_retains_timeout():
    connector = lmair._LMConnector('http://example.test', '', '', adapter_ip='127.0.0.1')
    response = Mock(status_code=200, reason='OK')
    with patch.object(lmair.requests, 'post', side_effect=[requests.exceptions.ConnectTimeout(), response]) as post:
        assert connector.send('/control', cmd={'cmd': 'x'}, retry=True, timeout=2500) is response
        assert [x.kwargs['timeout'] for x in post.call_args_list] == [2.5, 2.5]




def test_radio_http_failure_is_reported():
    connector = lmair._LMConnector('http://example.test', '', '', adapter_ip='127.0.0.1')
    with patch.object(connector, 'send', return_value=Mock(status_code=503)):
        try:
            connector.receive_radio_signals()
        except ConnectionError:
            pass
        else:
            raise AssertionError('Expected radio polling error')
    with patch.object(connector, 'send', return_value=Mock(status_code=204)):
        assert connector.receive_radio_signals() == []


def test_numeric_weather_values_including_zero_are_supported():
    manager = object.__new__(lmair.LMAir)
    manager._connector = SimpleNamespace(load_weather=lambda: {'channel0': {'temperature': 0, 'humidity': 0, 'wind': 0, 'direction': 0, 'rain': 0}})
    channels = manager.load_weather_channels()
    assert len(channels) == 1
    channel = channels[0]
    assert (channel.temperature, channel.humidity, channel.wind_speed, channel.wind_direction, channel.rain) == (0, 0, 0, 0, 0)
