"""Regression tests for the container desktop-session switch.

Two failures are covered:

* ``container-action`` aborted the switch and rolled ``Session=`` back to the
game session because ``systemctl --user stop`` exits 5 as soon as one unit of
the *other* session mode is not loaded.
* The image build removed ``ostree-libs``, which cascaded through
flatpak-libs/krunner-bazaar and took plasma-desktop, plasma-workspace and
plasma-mobile with it, so /usr/bin/startplasma-wayland was missing and only
the gamescope session could start.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCKERFILE = REPO / 'ArmadaOS.Dockerfile'
SWITCH_UNITS = (
    'plasma-workspace-wayland.target',
    'graphical-session.target',
    'gamescope-session-plus@steam.service',
    'plasma-kwin_wayland.service',
    'plasma-plasmashell.service',
)


def heredoc(marker):
    body = []
    inside = False
    for line in DOCKERFILE.read_text(encoding='utf-8').splitlines():
        if line.startswith('COPY <<') and marker in line:
            inside = True
            continue
        if inside and line == marker:
            return '\n'.join(body) + '\n'
        if inside:
            body.append(line)
    raise AssertionError('heredoc %s not found' % marker)


class ContainerActionTests(unittest.TestCase):
    def setUp(self):
        self.script = heredoc('EOF_ACTION')

    def test_stop_loop_tolerates_unloaded_units(self):
        self.assertNotIn('timeout=25, check=True', self.script)
        for unit in SWITCH_UNITS:
            self.assertIn("'%s'" % unit, self.script)

    def test_failed_stop_still_fails_the_switch(self):
        self.assertIn("is-active', '--quiet', unit) == 0", self.script)
        self.assertIn("raise RuntimeError('could not stop ' + unit)", self.script)

    def test_script_compiles(self):
        script = self.script.replace('__DS_USER__', 'Gold')
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as handle:
            handle.write(script)
            path = handle.name
        result = subprocess.run(['python3', '-m', 'py_compile', path],
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode())


class ImageDesktopTests(unittest.TestCase):
    def setUp(self):
        self.text = DOCKERFILE.read_text(encoding='utf-8')

    def test_ostree_removal_keeps_the_libraries_plasma_needs(self):
        self.assertIn('for pkg in bootc rpm-ostree bootupd; do', self.text)
        self.assertNotIn('bootc rpm-ostree bootupd ostree-libs ostree', self.text)

    def test_build_asserts_the_desktop_entrypoints(self):
        self.assertIn('test -x /usr/bin/startplasma-wayland;', self.text)
        self.assertIn('test -x /usr/bin/plasmashell;', self.text)


if __name__ == '__main__':
    unittest.main()
