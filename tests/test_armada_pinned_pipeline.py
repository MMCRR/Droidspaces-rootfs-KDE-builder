"""Offline replay of the Armada container patch pipeline on the pinned bundles.

The Dockerfile installs the pinned runtime and control bundles and then runs a
chain of adapters over them. Those adapters are exact-match patchers, so a
pinned refresh can silently break the build. This replay needs nothing from the
base image: the bundles carry the launcher, the control plugin and both profile
contracts, and the one base-image file the port also reads
(box64-profiles.json) is a minimal fixture here.
"""
import ast
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ROOT / 'scripts/armada/pinned-inputs'


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INSTALL = load('pipeline_pinned_install', 'scripts/armada/configure/install-pinned-armada.py')
PORT = load('pipeline_box64_port', 'scripts/armada/port-fex-to-box64.py')
TURNIP = load('pipeline_turnip', 'scripts/armada/configure/patch-armada-turnip-selection.py')
SOCKET = load('pipeline_socket', 'scripts/armada/configure/patch-armada-session-socket.py')
DESKTOP = load('pipeline_desktop', 'scripts/armada/anland/patch-armada-container-desktop-mode.py')

PLUGIN = 'usr/share/decky-plugins/armada-control'
LAUNCHER = 'usr/libexec/armada/armada-game-launch'
CONTROL = 'usr/libexec/armada/armada-control'
TWEAKS = PLUGIN + '/py_modules/armada_control/tweaks.py'
CONFIG = PLUGIN + '/py_modules/armada_control/config.py'
DIST = PLUGIN + '/dist/index.js'


class PinnedPipeline(unittest.TestCase):
    def setUp(self):
        cache = Path.home() / '.cache/armada-pinned-pipeline-tests'
        cache.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=cache)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'root'
        with contextlib.redirect_stdout(io.StringIO()):
            INSTALL.install(BUNDLES / 'runtime', self.root)
            INSTALL.install(BUNDLES / 'control', self.root)
        # box64-profiles.json ships in the base image, not in a bundle.
        profiles = self.root / 'usr/share/armada/box64-profiles.json'
        profiles.write_text(json.dumps({'profiles': {'default': {'config': {}}}}, indent=2) + '\n',
                            encoding='utf-8')

    def port(self):
        overrides = {
            'PLUGIN': self.root / PLUGIN,
            'TWEAKS': self.root / TWEAKS,
            'CONFIG': self.root / CONFIG,
            'DIST': self.root / DIST,
            'LAUNCH': self.root / LAUNCHER,
            'DEFAULTS': self.root / 'usr/share/armada/game-tweaks.json',
            'PROFILES': self.root / 'usr/share/armada/box64-profiles.json',
            'FEX_PROFILES': self.root / 'usr/share/armada/fex-profiles.json',
        }
        saved = {name: getattr(PORT, name) for name in overrides}
        for name, value in overrides.items():
            setattr(PORT, name, value)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return PORT.main()
        finally:
            for name, value in saved.items():
                setattr(PORT, name, value)

    def snapshot(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes()
                for path in self.root.rglob('*') if path.is_file()}

    def test_box64_port_applies_to_the_pinned_launcher_and_is_idempotent(self):
        self.assertEqual(self.port(), 0)
        launcher = (self.root / LAUNCHER).read_text(encoding='utf-8')
        ast.parse(launcher)
        self.assertIn('def apply_box64(', launcher)
        self.assertIn('def apply_fex(', launcher)
        self.assertIn('def load_box64_contract(', launcher)
        # The port replaces FEX plumbing with box64; the FEX contract stays so a
        # later FEX layer still resolves, and the new AppImage helpers survive.
        self.assertIn('armada_appimage', launcher)
        ast.parse((self.root / TWEAKS).read_text(encoding='utf-8'))
        ast.parse((self.root / CONFIG).read_text(encoding='utf-8'))
        json.loads((self.root / 'usr/share/armada/game-tweaks.json').read_text(encoding='utf-8'))
        json.loads((self.root / 'usr/share/armada/fex-profiles.json').read_text(encoding='utf-8'))

        before = self.snapshot()
        self.assertEqual(self.port(), 0)
        self.assertEqual(before, self.snapshot())

    def test_small_adapters_apply_after_the_port_and_stay_idempotent(self):
        self.assertEqual(self.port(), 0)
        with contextlib.redirect_stdout(io.StringIO()):
            TURNIP.patch(self.root / TWEAKS, self.root / LAUNCHER)
            self.assertEqual(SOCKET.main(['patch', str(self.root / CONTROL)]), 0)
            self.assertEqual(DESKTOP.main(['patch', str(self.root / CONTROL), 'Gold']), 0)
        control = (self.root / CONTROL).read_text(encoding='utf-8')
        ast.parse(control)
        self.assertIn('CONTAINER_SESSION_USER = "Gold"', control)
        ast.parse((self.root / TWEAKS).read_text(encoding='utf-8'))
        ast.parse((self.root / LAUNCHER).read_text(encoding='utf-8'))

        before = self.snapshot()
        with contextlib.redirect_stdout(io.StringIO()):
            TURNIP.patch(self.root / TWEAKS, self.root / LAUNCHER)
            self.assertEqual(SOCKET.main(['patch', str(self.root / CONTROL)]), 0)
            self.assertEqual(DESKTOP.main(['patch', str(self.root / CONTROL), 'Gold']), 0)
        self.assertEqual(before, self.snapshot())


if __name__ == '__main__':
    unittest.main()
