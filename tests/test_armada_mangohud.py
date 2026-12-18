"""Tests for the MangoHud level-4 preset and its version row helper."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PRESETS = REPO / 'scripts/armada/mangohud/presets.conf'
HELPER = REPO / 'scripts/armada/mangohud/mangohud-versions.sh'
DOCKERFILE = REPO / 'ArmadaOS.Dockerfile'
DXVK_STAMP = ' 6853015 dxvk (v3.1.1-47-g6853015)\n'
VKD3D_STAMP = ' 44cf7c2 vkd3d-proton (vkd3d-1.1-5641-g44cf7c2)\n'
ROW = 'DXVK v3.1.1-47-g6853015 | vkd3d-proton vkd3d-1.1-5641-g44cf7c2'
PGREP = '''#!/bin/sh
case "$*" in
    *box64*) [ "${FAKE_BOX64:-0}" = 1 ] && exit 0; exit 1 ;;
    *wineserver*) [ "${FAKE_WINE:-0}" = 1 ] && exit 0; exit 1 ;;
esac
exit 1
'''
BOX64 = '#!/bin/sh\necho "Box64 arm64 v0.4.5 nogit with Dynarec built on Dec 18 2026 14:19:38"\n'


def preset_block(level):
    lines = PRESETS.read_text(encoding='utf-8').splitlines()
    block, inside = [], False
    for line in lines:
        if line.strip() == f'[preset {level}]':
            inside = True
            continue
        if inside and line.startswith('['):
            break
        if inside:
            block.append(line.strip())
    return block


class PresetTest(unittest.TestCase):
    def test_every_level_has_a_section(self):
        for level in (1, 2, 3, 4):
            self.assertTrue(preset_block(level), level)

    def test_level4_shows_wine_and_runs_the_version_row(self):
        block = preset_block(4)
        self.assertIn('wine=1', block)
        self.assertNotIn('wine=0', block)
        self.assertIn('winesync=0', block)
        self.assertIn('exec=/usr/local/bin/armada-mangohud-versions', block)

    def test_level4_drops_the_empty_engine_version_row(self):
        # gamescope only sends the engine name to mangoapp, never its version,
        # so the built-in row would render 0.0; the exec row replaces it.
        self.assertIn('engine_version=0', preset_block(4))

    def test_dockerfile_installs_the_helper(self):
        text = DOCKERFILE.read_text(encoding='utf-8')
        self.assertIn('mangohud-versions.sh /usr/local/bin/armada-mangohud-versions', text)
        self.assertIn("grep -qx 'exec=/usr/local/bin/armada-mangohud-versions'", text)


class VersionRowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        self.write_fake('pgrep', PGREP)
        self.write_fake('box64', BOX64)
        stamps = self.base / 'compatibilitytools.d' / 'proton-test' / 'files' / 'lib' / 'wine'
        for name, text in (('dxvk', DXVK_STAMP), ('vkd3d-proton', VKD3D_STAMP)):
            (stamps / name).mkdir(parents=True)
            (stamps / name / 'version').write_text(text, encoding='utf-8')

    def write_fake(self, name, text):
        path = self.bin / name
        path.write_text(text, encoding='utf-8')
        path.chmod(0o755)

    def row(self, **env):
        environment = dict(os.environ)
        environment['PATH'] = f'{self.bin}:{environment["PATH"]}'
        environment['ARMADA_PROTON_GLOB'] = str(self.base / 'compatibilitytools.d' / 'proton-*')
        environment.update(env)
        result = subprocess.run(['sh', str(HELPER)], capture_output=True, text=True,
                                env=environment, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_native_session_prints_nothing(self):
        self.assertEqual(self.row(), '')

    def test_box64_build_is_reported(self):
        self.assertEqual(self.row(FAKE_BOX64='1'), 'box64 v0.4.5')

    def test_wine_session_reports_both_renderers(self):
        self.assertEqual(self.row(FAKE_WINE='1'), ROW)

    def test_box64_and_wine_share_one_row(self):
        self.assertEqual(self.row(FAKE_BOX64='1', FAKE_WINE='1'),
                         'box64 v0.4.5 | ' + ROW)

    def test_missing_proton_stamp_leaves_the_row_empty(self):
        for path in sorted((self.base / 'compatibilitytools.d').rglob('version')):
            path.unlink()
        self.assertEqual(self.row(FAKE_WINE='1'), '')
