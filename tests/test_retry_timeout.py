"""Tests for request timeout handling on retries."""
import importlib.util
from pathlib import Path
from unittest.mock import Mock, patch

import requests

spec = importlib.util.spec_from_file_location(
    "lmair_under_test", Path(__file__).resolve().parents[1] / "custom_components" / "light_manager_air" / "lmair.py"
)
lmair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lmair)


def test_retry_preserves_configured_timeout():
    connector = lmair._LMConnector("http://example.test", "", "", adapter_ip="127.0.0.1")
    response = Mock(status_code=200, reason="OK")
    with patch.object(lmair.requests, "post", side_effect=[requests.exceptions.ConnectTimeout(), response]) as post:
        assert connector.send("/control", cmd={"cmd": "x"}, retry=True, timeout=2500) is response
    assert [call.kwargs["timeout"] for call in post.call_args_list] == [2.5, 2.5]


def test_retry_preserves_default_timeout():
    connector = lmair._LMConnector("http://example.test", "", "", adapter_ip="127.0.0.1")
    response = Mock(status_code=200, reason="OK")
    with patch.object(lmair.requests, "post", side_effect=[requests.exceptions.ConnectTimeout(), response]) as post:
        connector.send("/control", cmd={"cmd": "x"}, retry=True)
    assert [call.kwargs["timeout"] for call in post.call_args_list] == [3, 3]
