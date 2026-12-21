"""Regression tests for transport contention, safe errors and malformed responses."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
import test_command_and_connectivity as sdk

lmair = sdk.lmair


def connector():
    return lmair._LMConnector("http://example.test", "", "", adapter_ip="127.0.0.1")


def wait_for(predicate):
    deadline = monotonic() + 2
    while not predicate():
        if monotonic() >= deadline:
            raise AssertionError("Timed out waiting for queued request")
        sleep(0.001)


def test_same_connector_serializes_requests_and_prioritizes_commands_fifo():
    c = connector()
    started, release = Event(), Event()
    calls = []

    def get(url, **kwargs):
        calls.append(url.rsplit("/", 1)[-1])
        if url.endswith("/poll.htm"):
            started.set()
            assert release.wait(5)
        return Mock(status_code=200)

    def post(url, **kwargs):
        calls.append(kwargs["data"]["cmd"])
        return Mock(status_code=200)

    with patch.object(lmair.requests, "get", side_effect=get), patch.object(
        lmair.requests, "post", side_effect=post
    ), ThreadPoolExecutor(max_workers=4) as pool:
        try:
            active = pool.submit(c.send, "/poll.htm")
            assert started.wait(2)
            waiting_read = pool.submit(c.send, "/params.json")
            wait_for(lambda: len(c._read_queue) == 1)
            first_command = pool.submit(c.send, "/control", {"cmd": "open"})
            wait_for(lambda: len(c._command_queue) == 1)
            second_command = pool.submit(c.send, "/control", {"cmd": "stop"})
            wait_for(lambda: len(c._command_queue) == 2)
            assert calls == ["poll.htm"]
        finally:
            release.set()
        for job in (active, waiting_read, first_command, second_command):
            job.result(timeout=3)
    assert calls == ["poll.htm", "open", "stop", "params.json"]


def test_control_timeout_is_longer_than_poll_and_override_is_respected():
    c = connector()
    with patch.object(lmair.requests, "post", return_value=Mock(status_code=200)) as post, patch.object(
        lmair.requests, "get", return_value=Mock(status_code=200)
    ) as get:
        c.send("/control", {"cmd": "up"})
        assert post.call_args.kwargs["timeout"] == 3.0
        c.send("/params.json")
        assert get.call_args.kwargs["timeout"] == 1.0
        c.send("/control", {"cmd": "up"}, timeout=4500)
        assert post.call_args.kwargs["timeout"] == 4.5


def test_read_timeout_never_replays_control_command():
    c = connector()
    with patch.object(lmair.requests, "post", side_effect=requests.exceptions.ReadTimeout()) as post:
        try:
            c.send("/control", {"cmd": "up"}, retry=True)
        except ConnectionError as err:
            assert "ReadTimeout" in str(err)
        else:
            raise AssertionError("Expected read timeout")
    post.assert_called_once()


def test_request_slot_is_released_after_timeout():
    c = connector()
    with patch.object(lmair.requests, "post", side_effect=requests.exceptions.ReadTimeout()), patch.object(
        lmair.requests, "get", return_value=Mock(status_code=200)
    ) as get:
        try:
            c.send("/control", {"cmd": "stop"}, retry=True)
        except ConnectionError:
            pass
        else:
            raise AssertionError("Expected timeout")
        assert c.send("/params.json").status_code == 200
        get.assert_called_once()


def test_http_status_not_reason_and_no_body_leak():
    c = connector()
    with patch.object(lmair.requests, "get", return_value=Mock(status_code=200, reason="")):
        assert c.send("/params.json").status_code == 200
    with patch.object(lmair.requests, "get", return_value=Mock(
        status_code=503, reason="OK", content=b"private credentials"
    )):
        try:
            c.send("/params.json")
        except ConnectionError as err:
            assert "HTTP 503" in str(err)
            assert "private" not in str(err)
        else:
            raise AssertionError("HTTP 503 was accepted")


def test_post_redirect_is_never_followed_or_retried():
    c = connector()
    for status in (307, 308):
        with patch.object(lmair.requests, "post", return_value=Mock(status_code=status)) as post:
            try:
                c.send("/control", {"cmd": "toggle"}, retry=True)
            except ConnectionError as err:
                assert f"HTTP {status}" in str(err)
            else:
                raise AssertionError("Unexpected redirect accepted")
            post.assert_called_once()
            assert post.call_args.kwargs["allow_redirects"] is False


def test_valid_non_200_successful_command_acknowledgement():
    c = connector()
    with patch.object(lmair.requests, "post", return_value=Mock(status_code=204)) as post:
        c.send("/control", {"cmd": "stop"}, retry=True)
    post.assert_called_once()


def test_invalid_json_shapes_are_connection_errors():
    c = connector()
    for read in (c.load_params, c.load_weather):
        for data in (b"[]", b"null", b"<html>"):
            with patch.object(c, "send", return_value=Mock(content=data)):
                try:
                    read()
                except ConnectionError:
                    pass
                else:
                    raise AssertionError("Invalid response accepted")
    with patch.object(c, "load_params", return_value={"marker state": 123}):
        try:
            c.load_marker_states()
        except ConnectionError:
            pass
        else:
            raise AssertionError("Invalid marker state accepted")


def test_weather_keeps_valid_channels_and_ignores_invalid_numbers():
    manager = object.__new__(lmair.LMAir)
    manager._connector = SimpleNamespace(load_weather=lambda: {
        "channel1": {"temperature": "bad"},
        "channel2": {"temperature": "nan"},
        "channel3": None,
        "channelX": {"temperature": 42},
        "channel4": {"temperature": 0, "humidity": "n/a", "wind": "inf", "rain": "bad"},
        "channel5": {"temperature": "20.5", "humidity": 70, "wind": "3"},
    })
    channels = manager.load_weather_channels()
    assert [c.channel_id for c in channels] == [4, 5]
    assert channels[0].temperature == 0
    assert (channels[0].humidity, channels[0].wind_speed, channels[0].rain) == (None, None, None)
    assert (channels[1].temperature, channels[1].humidity, channels[1].wind_speed) == (20.5, 70, 3)


def test_radio_accepts_lf_and_crlf_and_ignores_empty_codes():
    c = connector()
    with patch.object(c, "send", return_value=Mock(
        status_code=200, text="rfhm,111\r\nrfit,\nrffs,222\nrfke,333\r"
    )):
        assert c.receive_radio_signals() == [
            {"signal_type": "rfhm", "signal_code": "111"},
            {"signal_type": "rffs", "signal_code": "222"},
            {"signal_type": "rfke", "signal_code": "333"},
        ]


def test_endpoint_preserves_port_and_ipv6_brackets():
    params = {"mac addr": "test", "firmware ver": "12.0"}
    for url, expected in (
        ("air.test:8080", "http://air.test:8080"),
        ("https://air.test:8443", "https://air.test:8443"),
        ("http://[2001:db8::1]:8080", "http://[2001:db8::1]:8080"),
    ):
        with patch.object(lmair._LMConnector, "load_params", return_value=params):
            manager = lmair.LMAir(url, adapter_ip="127.0.0.1")
        assert manager.url == expected
        assert manager._connector._lm_url == expected


def test_incomplete_identity_is_retriable_setup_error():
    with patch.object(lmair._LMConnector, "load_params", return_value={"ssid": "test"}):
        try:
            lmair.LMAir("air.test", adapter_ip="127.0.0.1")
        except ConnectionError:
            pass
        else:
            raise AssertionError("Incomplete identity accepted")


def test_well_formed_empty_config_is_currently_interpreted_as_empty_fixtures():
    """Record that well-formed XML does not prove a complete device response."""
    import xml.etree.ElementTree as ET

    manager = object.__new__(lmair.LMAir)
    manager._config = None
    manager._connector = SimpleNamespace(load_config=lambda: ET.fromstring("<config/>"))
    assert manager.load_fixtures(force_reload=True) == ([], [])


def test_cleanup_configuration_confirmation_requires_two_matching_plausible_reads():
    import xml.etree.ElementTree as ET

    manager = object.__new__(lmair.LMAir)
    xml = '<config><zone><zonename>Living</zonename><actuators/></zone></config>'
    manager._config = ET.fromstring(xml)
    manager._connector = SimpleNamespace(load_config=Mock(return_value=ET.fromstring(xml)))
    assert manager.configuration_matches_fresh_snapshot()
    manager._connector.load_config.assert_called_once()
    manager._connector.load_config.return_value = ET.fromstring('<config/>')
    assert not manager.configuration_matches_fresh_snapshot()
    manager._config = ET.fromstring('<config/>')
    assert not manager.configuration_matches_fresh_snapshot()
    manager._config = ET.fromstring('<config><zone><zonename>Living</zonename></zone></config>')
    assert not manager.configuration_matches_fresh_snapshot()


def test_direct_connection_does_not_require_a_default_discovery_route():
    with patch.object(lmair._LMConnector, "_get_default_adapter_ip", side_effect=OSError("no default route")) as discover:
        c = lmair._LMConnector("http://air.test", "", "")
        with patch.object(lmair.requests, "get", return_value=Mock(status_code=200)):
            c.send("/params.json")
    discover.assert_not_called()


def test_ambiguous_connection_reset_or_http_failure_does_not_replay_command():
    c = connector()
    for failure in (requests.exceptions.ConnectionError("reset"), Mock(status_code=503)):
        with patch.object(lmair.requests, "post") as post:
            if isinstance(failure, Exception):
                post.side_effect = failure
            else:
                post.return_value = failure
            try:
                c.send("/control", {"cmd": "toggle"}, retry=True)
            except ConnectionError:
                pass
            else:
                raise AssertionError("Expected failure")
            post.assert_called_once()
