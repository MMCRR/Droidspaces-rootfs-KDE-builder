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


class DecideTests(unittest.TestCase):
    def test_advancing_presents_is_healthy(self):
        state = {'presents': 10, 'inode': '7'}
        self.assertEqual(wake.decide(state, 100.0, 11, True, '7'), 'idle')
        self.assertIsNone(state['reconnect'])

    def test_unpaused_session_needs_no_wake(self):
        state = {'presents': 10, 'inode': '7'}
        self.assertEqual(wake.decide(state, 100.0, 10, False, '7'), 'idle')

    def test_missing_consumer_means_nothing_to_wake(self):
        state = {'presents': 10, 'inode': '7'}
        self.assertEqual(wake.decide(state, 100.0, 10, True, None), 'idle')

    def test_frozen_without_reconnect_only_waits(self):
        state = {'presents': 10, 'inode': '7'}
        for now in (100.0, 120.0, 200.0):
            self.assertEqual(wake.decide(state, now, 10, True, '7'), 'wait')

    def test_session_that_never_presented_is_not_restarted(self):
        state = {'presents': 0, 'inode': '8'}
        self.assertEqual(wake.decide(state, 100.0, 0, True, '9'), 'wait')
        self.assertEqual(wake.decide(state, 130.0, 0, True, '9'), 'wait')

    def test_reconnect_then_frozen_wakes_after_grace(self):
        state = {'presents': 10, 'inode': '7', 'presented': True}
        self.assertEqual(wake.decide(state, 100.0, 10, True, '8'), 'wait')
        self.assertEqual(wake.decide(state, 105.0, 10, True, '8'), 'wait')
        self.assertEqual(wake.decide(state, 120.0, 10, True, '8'), 'wake')

    def test_reconnect_that_resumes_presentation_does_not_wake(self):
        state = {'presents': 10, 'inode': '7'}
        wake.decide(state, 100.0, 10, True, '8')
        self.assertEqual(wake.decide(state, 120.0, 40, True, '8'), 'idle')

    def test_cooldown_blocks_a_second_restart(self):
        state = {'presents': 10, 'inode': '7'}
        wake.decide(state, 100.0, 10, True, '8')
        self.assertEqual(wake.decide(state, 120.0, 10, True, '8'), 'wake')
        self.assertEqual(wake.decide(state, 130.0, 10, True, '9'), 'wait')
        self.assertEqual(wake.decide(state, 150.0, 10, True, '9'), 'wait')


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
