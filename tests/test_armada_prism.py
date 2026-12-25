"""Ensure optional PRISM mounts and the game wrapper stay scoped."""
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'scripts/lib/rootfs-config.sh'
GAME = ROOT / 'scripts/armada/anland/armada-prism.sh'
INPUT = '/dev/input:/dev/input:ro'
IPC = '/data/local/anland-prism:/run/anland-prism:ro'


class PrismTest(unittest.TestCase):
    def mounts(self, target='ArmadaOS', backend='anland-wayland', gpu='true', desktop='kde'):
        text = subprocess.check_output([
            'bash', '-c', 'source "$1" && write_rootfs_config /dev/stdout "$2" "$3" none false "$4" false "$5"',
            'config', CONFIG, desktop, backend, gpu, target], text=True)
        return [s.split('=', 1)[1] for s in text.splitlines() if s.startswith('bind_mounts=')]

    def test_one_key(self):
        self.assertEqual(self.mounts(), [','.join((INPUT, IPC))])

    def test_other_flavours(self):
        self.assertEqual(self.mounts(gpu='false'), [INPUT])
        self.assertEqual(self.mounts(backend='x11'), [INPUT])
        self.assertEqual(self.mounts(target='Fedora-44'), [])
        self.assertEqual(self.mounts(target='Fedora-44', desktop='anland-next'), ['/data/local/tmp/awl:/run/anland'])

    def test_game(self):
        def run(**kw):
            env = dict(PATH=os.defpath, PRISMD_SOCKET=sock, PRISM_SR_MODEL=str(model), **kw)
            text = subprocess.check_output(['bash', GAME, 'env'], env=env, text=True)
            return dict(s.split('=', 1) for s in text.splitlines() if '=' in s)
        with tempfile.TemporaryDirectory() as root, socket.socket(socket.AF_UNIX) as listener:
            sock = root + '/prismd.sock'
            model = Path(root) / 'test.bin'
            self.assertEqual(run()['PRISM_NPU'], '0')
            self.assertNotIn('PRISM_NN_SR', run())
            listener.bind(sock)
            model.touch()
            self.assertEqual(run()['PRISM_NPU'], '1')
            # The K1 model lifts shadows across the frame, which reads as a glow
            # over the game: it has to be opted into, not defaulted on.
            self.assertEqual(run()['PRISM_NN_SR'], '0')
            self.assertEqual(run(PRISM_NN_SR='1')['PRISM_NN_SR'], '1')
            self.assertNotIn('CHROMAPRISM_FG', run())
            override = run(PRISM_NPU='0', PRISM_NN_SR='0', CHROMAPRISM='1080p')
            self.assertEqual([override[k] for k in ('PRISM_NPU', 'PRISM_NN_SR', 'CHROMAPRISM')], ['0', '0', '1080p'])
            self.assertEqual(subprocess.run(['bash', GAME], capture_output=True).returncode, 64)