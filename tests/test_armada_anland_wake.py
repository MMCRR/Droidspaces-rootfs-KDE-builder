"""Tests for the Anland wake watchdog."""
import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'scripts/armada/anland/armada-anland-wake.py'
DOCKERFILE = REPO / 'ArmadaOS.Dockerfile'

spec = importlib.util.spec_from_file_location('anland_wake', SCRIPT)
wake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wake)


def primed(reconnects=0, presents=10):
    """State after the first observation (which only sets the baseline)."""
    state = {}
    wake.decide(state, 0.0, presents, False, reconnects)
    return state


class DecideTests(unittest.TestCase):
    def test_first_observation_only_sets_the_baseline(self):
        state = {}
        self.assertEqual(wake.decide(state, 100.0, 10, True, 3), 'idle')
        self.assertEqual(state['reconnects'], 3)

    def test_advancing_presents_is_healthy(self):
        state = primed()
        self.assertEqual(wake.decide(state, 100.0, 11, True, 0), 'idle')

    def test_unpaused_session_needs_no_wake(self):
        state = primed()
        self.assertEqual(wake.decide(state, 100.0, 10, False, 0), 'idle')

    def test_frozen_without_reconnect_only_waits(self):
        state = primed()
        for now in (100.0, 130.0, 400.0):
            self.assertEqual(wake.decide(state, now, 10, True, 0), 'wait')

    def test_reconnect_then_frozen_wakes_after_grace(self):
        state = primed()
        self.assertEqual(wake.decide(state, 100.0, 10, True, 1), 'wait')
        self.assertEqual(wake.decide(state, 105.0, 10, True, 1), 'wait')
        self.assertEqual(wake.decide(state, 120.0, 10, True, 1), 'wake')

    def test_reconnect_that_resumes_presentation_does_not_wake(self):
        state = primed()
        wake.decide(state, 100.0, 10, True, 1)
        self.assertEqual(wake.decide(state, 120.0, 40, True, 1), 'idle')

    def test_session_that_never_presented_is_not_restarted(self):
        state = primed(presents=0)
        self.assertEqual(wake.decide(state, 100.0, 0, True, 1), 'wait')
        self.assertEqual(wake.decide(state, 130.0, 0, True, 1), 'wait')

    def test_cooldown_blocks_a_second_restart(self):
        state = primed()
        wake.decide(state, 100.0, 10, True, 1)
        self.assertEqual(wake.decide(state, 120.0, 10, True, 1), 'wake')
        self.assertEqual(wake.decide(state, 130.0, 10, True, 2), 'wait')
        self.assertEqual(wake.decide(state, 150.0, 10, True, 2), 'wait')


class SignalTests(unittest.TestCase):
    def test_watchdog_uses_the_producer_reconnect_line(self):
        self.assertEqual(wake.RECONNECT, 'Anland: session reconnected')
        source = SCRIPT.read_text(encoding='utf-8')
        # The broker socket inode is the producer connection, not the consumer.
        self.assertNotIn('/proc/net/unix', source)

    def test_journal_filter_matches_the_container_layout(self):
        # journalctl --user has no files here; the session logs are in the
        # system journal tagged with _SYSTEMD_USER_UNIT.
        source = SCRIPT.read_text(encoding='utf-8')
        self.assertIn("'_SYSTEMD_USER_UNIT=' + SERVICE", source)
        self.assertNotIn("'--user', '-b'", source)

    def test_gamescopectl_output_is_read_from_stderr(self):
        source = SCRIPT.read_text(encoding='utf-8')
        self.assertIn('proc.stdout + proc.stderr', source)


class WiringTests(unittest.TestCase):
    def setUp(self):
        self.text = DOCKERFILE.read_text(encoding='utf-8')

    def test_script_and_unit_are_installed(self):
        self.assertIn('COPY scripts/armada/anland/armada-anland-wake.py '
                      '/usr/local/bin/armada-anland-wake', self.text)
        self.assertIn('/etc/systemd/user/armada-anland-wake.service', self.text)
        self.assertIn('default.target.wants/armada-anland-wake.service', self.text)

    def test_unit_restarts_with_the_game_session(self):
        self.assertIn('PartOf=gamescope-session-plus@steam.service', self.text)


if __name__ == '__main__':
    unittest.main()
