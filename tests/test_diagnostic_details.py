import asyncio
from types import SimpleNamespace
from unittest.mock import Mock, patch
import test_health_and_polling as helpers
import test_command_and_connectivity as sdk


def test_poll_diagnostics_track_failure_recovery_and_count():
    async def run():
        names = helpers.load_classes()
        failed = [True]
        def markers():
            if failed[0]:
                try:
                    raise TimeoutError('private')
                except TimeoutError as cause:
                    raise ConnectionError('failed') from cause
            return [1, 2]
        c = helpers.make_coordinator(names, SimpleNamespace(load_markers=markers))
        handler = c._update_handlers['markers']
        await handler._handle_update()
        assert (handler.attempts, handler.successes, handler.failures) == (1, 0, 1)
        assert handler.last_failure_type == 'TimeoutError' and handler.last_failure
        failed[0] = False
        await handler._handle_update()
        assert (handler.attempts, handler.successes, handler.failures) == (2, 1, 1)
        assert handler.last_success and handler.last_result_count == 2
    asyncio.run(run())


def test_failed_command_is_logged_and_not_swallowed():
    connector = SimpleNamespace(send=Mock(side_effect=ConnectionError('failed')))
    command = sdk.lmair.LMCommand(connector, name='test command', cmd='private-payload')
    with patch.object(sdk.lmair._LOGGER, 'warning') as warning, patch.object(sdk.lmair._LOGGER, 'debug') as debug:
        try:
            command.call()
        except ConnectionError:
            pass
        else:
            raise AssertionError('Expected error')
    warning.assert_called_once()
    assert 'private-payload' not in repr(warning.call_args_list)
    assert 'private-payload' not in repr(debug.call_args_list)
