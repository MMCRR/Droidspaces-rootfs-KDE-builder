"""Tests for scripts/armada/container-state/armada-container-state.py."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock
from pathlib import Path

MODULE_PATH = (Path(__file__).resolve().parents[1]
               / 'scripts/armada/container-state/armada-container-state.py')
spec = importlib.util.spec_from_file_location('armada_container_state', MODULE_PATH)
STATE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(STATE)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ContainerStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / 'source'
        self.source.mkdir()
        self.out = self.base / 'bundles'
        STATE.PROFILES['test'] = [str(self.source)]
        self.addCleanup(STATE.PROFILES.pop, 'test', None)

    def export(self, *extra):
        argv = ['export', '--out', str(self.out), '--profile', 'test',
                '--user', 'tester', '--no-compress', *extra]
        self.assertEqual(STATE.main(argv), 0)
        bundles = sorted(p for p in self.out.iterdir() if p.is_dir())
        self.assertTrue(bundles)
        return bundles[-1]

    def write(self, relative, data, mode=0o644):
        target = self.source / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data)
        target.chmod(mode)
        return target

    def test_roundtrip_restores_content_mode_and_symlink(self):
        self.write('decky/plugin/plugin.json', '{"name": "demo"}\n')
        self.write('decky/run.sh', '#!/bin/sh\nexit 0\n', mode=0o755)
        os.symlink('run.sh', self.source / 'decky/link.sh')
        bundle = self.export()
        manifest = STATE.verify_bundle(bundle)
        self.assertEqual(manifest['totals']['files'], 2)
        self.assertEqual(manifest['totals']['symlinks'], 1)
        target = self.base / 'restore'
        target.mkdir()
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(target)]), 0)
        restored = target / str(self.source).lstrip('/') / 'decky'
        self.assertEqual((restored / 'plugin/plugin.json').read_text(), '{"name": "demo"}\n')
        self.assertEqual((restored / 'run.sh').stat().st_mode & 0o777, 0o755)
        self.assertTrue((restored / 'link.sh').is_symlink())
        self.assertEqual(os.readlink(restored / 'link.sh'), 'run.sh')

    def test_import_is_idempotent_and_reports_unchanged(self):
        self.write('a/b.txt', 'same\n')
        bundle = self.export()
        target = self.base / 'restore'
        target.mkdir()
        STATE.main(['import', str(bundle), '--root', str(target)])
        before = sha256(target / str(self.source).lstrip('/') / 'a/b.txt')
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(target)]), 0)
        after = sha256(target / str(self.source).lstrip('/') / 'a/b.txt')
        self.assertEqual(before, after)

    def test_restore_hands_created_parents_to_the_entry_owner(self):
        source_file = self.write('deep/nested/file.txt', 'x\n')
        bundle = self.export()
        entry = STATE.load_manifest(bundle)['entries'][str(source_file)]
        target = self.base / 'restore'
        target.mkdir()
        calls = []
        def fake_chown(path, uid, gid, *args, **kwargs):
            calls.append((Path(path), uid, gid))
        with mock.patch.object(STATE.os, 'geteuid', lambda: 0), \
                mock.patch.object(STATE.os, 'chown', fake_chown):
            STATE.main(['import', str(bundle), '--root', str(target)])
        directories = {path for path, uid, gid in calls if path.is_dir()}
        restored = target / str(source_file).lstrip('/')
        self.assertIn(restored.parent.parent, directories, calls)
        self.assertIn(restored.parent, directories, calls)
        for path, uid, gid in calls:
            self.assertEqual((uid, gid), (entry['uid'], entry['gid']), path)
    def test_excludes_caches_logs_and_bytecode(self):
        self.write('keep.txt', 'keep\n')
        self.write('.cache/blob.bin', 'cache\n')
        self.write('logs/run.log', 'log\n')
        self.write('__pycache__/mod.cpython-314.pyc', 'pyc\n')
        bundle = self.export()
        manifest = STATE.load_manifest(bundle)
        names = sorted(manifest['entries'])
        self.assertEqual(names, [str(self.source / 'keep.txt')])

    def test_extra_exclude_glob(self):
        self.write('keep.txt', 'keep\n')
        self.write('drop.bin', 'drop\n')
        bundle = self.export('--exclude', '*.bin')
        manifest = STATE.load_manifest(bundle)
        self.assertEqual(sorted(manifest['entries']), [str(self.source / 'keep.txt')])
    def test_workspace_profile_covers_the_builder_repo(self):
        self.assertIn('/home/{user}/Droidspaces-rootfs-KDE-builder', STATE.PROFILES['workspace'])
        self.assertIn('workspace', STATE.PART_ORDER)
        self.assertIn('workspace', STATE.PART_INFO)
        self.assertIn('workspace', STATE.PROFILES['all'])
    def test_workspace_repo_keeps_refs_but_drops_git_objects(self):
        self.write('README.md', 'hi\n')
        self.write('.git/HEAD', 'ref: refs/heads/main\n')
        self.write('.git/objects/ab/cdef', 'blob\n')
        manifest = STATE.load_manifest(self.export())
        names = sorted(manifest['entries'])
        self.assertIn(str(self.source / 'README.md'), names)
        self.assertTrue(any(name.endswith('/.git/HEAD') for name in names), names)
        self.assertFalse(any('/.git/objects/' in name for name in names), names)

    def test_dry_run_does_not_write(self):
        self.write('a.txt', 'data\n')
        bundle = self.export()
        target = self.base / 'restore'
        target.mkdir()
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(target),
                                     '--dry-run']), 0)
        self.assertEqual(list(target.iterdir()), [])

    def test_overwrite_keep_leaves_existing_file(self):
        self.write('a.txt', 'new\n')
        bundle = self.export()
        target = self.base / 'restore'
        existing = target / str(self.source).lstrip('/') / 'a.txt'
        existing.parent.mkdir(parents=True)
        existing.write_text('old\n')
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(target),
                                     '--overwrite', 'keep']), 0)
        self.assertEqual(existing.read_text(), 'old\n')

    def test_tampered_payload_is_rejected(self):
        self.write('a.txt', 'data\n')
        bundle = self.export()
        manifest = STATE.load_manifest(bundle)
        payload = bundle / manifest['payload']['file']
        payload.write_bytes(payload.read_bytes() + b'tamper')
        with self.assertRaises(STATE.StateError):
            STATE.verify_bundle(bundle)

    def test_manifest_traversal_path_is_rejected(self):
        self.write('a.txt', 'data\n')
        bundle = self.export()
        manifest = STATE.load_manifest(bundle)
        manifest['entries']['/../../etc/passwd'] = {'type': 'file', 'mode': 0o644,
                                                    'uid': 0, 'gid': 0,
                                                    'size': 1, 'sha256': 'x'}
        (bundle / 'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaises(STATE.StateError):
            STATE.load_manifest(bundle)

    def test_payload_member_traversal_is_rejected(self):
        bundle = self.out / 'armada-state-evil'
        bundle.mkdir(parents=True)
        payload = bundle / 'payload.tar.gz'
        with tarfile.open(payload, 'w:gz') as tar:
            info = tarfile.TarInfo('../evil.txt')
            data = b'x'
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        manifest = {
            'schema': 1, 'tool': STATE.TOOL, 'version': STATE.VERSION,
            'created': '2026-01-01T00:00:00+00:00',
            'source': {'hostname': 'h', 'kernel': 'k', 'machine': 'm', 'user': 'u',
                       'os_release': {}},
            'profiles': ['test'], 'roots': [str(self.source)], 'excludes': [],
            'payload': {'file': 'payload.tar.gz', 'sha256': sha256(payload),
                        'size': payload.stat().st_size, 'compression': 'gzip'},
            'entries': {'/safe.txt': {'type': 'file', 'mode': 0o644, 'uid': 0,
                                      'gid': 0, 'size': 1, 'sha256': 'x'}},
            'totals': {'entries': 1, 'files': 1, 'symlinks': 0, 'bytes': 1},
        }
        (bundle / 'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaises(STATE.StateError):
            STATE.verify_bundle(bundle)

    def test_unsupported_schema_is_rejected(self):
        self.write('a.txt', 'data\n')
        bundle = self.export()
        manifest = STATE.load_manifest(bundle)
        manifest['schema'] = 2
        (bundle / 'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaises(STATE.StateError):
            STATE.load_manifest(bundle)

    def test_profiles_expand_recursively(self):
        roots = STATE.resolve_profiles(['default'], 'tester')
        self.assertIn('/home/tester/homebrew', roots)
        self.assertIn('/etc/armada', roots)
        self.assertIn('/usr/local', roots)
        with self.assertRaises(STATE.StateError):
            STATE.resolve_profiles(['nope'], 'tester')

    def test_empty_export_is_refused(self):
        argv = ['export', '--out', str(self.out), '--profile', 'test',
                '--user', 'tester', '--no-compress']
        with self.assertRaises(STATE.StateError):
            STATE.cmd_export(STATE.build_parser().parse_args(argv))


ROOT = Path(__file__).resolve().parents[1]
DESKTOP_DIR = ROOT / 'scripts/armada/container-state'


class DesktopIntegrationTest(unittest.TestCase):
    def test_gui_wrapper_is_valid_bash(self):
        result = subprocess.run(['bash', '-n', str(DESKTOP_DIR / 'armada-container-state-gui.sh')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_host_helper_is_valid_sh(self):
        result = subprocess.run(['sh', '-n', str(DESKTOP_DIR / 'host-transfer.sh')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_desktop_entry_launches_the_wrapper(self):
        text = (DESKTOP_DIR / 'armada-container-state.desktop').read_text()
        fields = {}
        for line in text.splitlines():
            if '=' in line and not line.startswith('#'):
                key, _, value = line.partition('=')
                fields.setdefault(key, value)
        self.assertEqual(fields['Type'], 'Application')
        self.assertTrue(fields['Name'])
        self.assertEqual(fields['Exec'], '/usr/local/bin/armada-container-state-gui')
        self.assertEqual(fields['TryExec'], '/usr/local/bin/armada-container-state-gui')
        self.assertEqual(fields['Terminal'], 'false')
        self.assertIn('Categories', fields)

    def test_gui_wrapper_selftest_runs_without_display(self):
        env = dict(os.environ)
        env['ARMADA_STAGE'] = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, env['ARMADA_STAGE'], True)
        result = subprocess.run(['bash', str(DESKTOP_DIR / 'armada-container-state-gui.sh'), '--selftest'],
                                capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('no bundles', result.stdout)

    def test_dockerfile_installs_and_launches_the_tool(self):
        dockerfile = (ROOT / 'ArmadaOS.Dockerfile').read_text()
        for name in ('armada-container-state.py', 'armada-container-state-gui.sh',
                     'host-transfer.sh', 'armada-container-state.desktop'):
            self.assertIn(f'scripts/armada/container-state/{name}', dockerfile)
        self.assertIn('for entry in armada-return-to-gamemode armada-container-poweroff '
                      'armada-container-setup armada-container-state; do', dockerfile)


class SteamProfileTest(unittest.TestCase):
    """Steam login state: resolved root, secret marking and locked-down modes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.out = self.base / 'bundles'
        self.steam = self.base / 'Steam'
        (self.steam / 'config').mkdir(parents=True)
        (self.steam / 'userdata' / '123' / 'config').mkdir(parents=True)
        (self.steam / 'local.vdf').write_text('"MachineUserConfigStore"\n')
        (self.steam / 'config' / 'loginusers.vdf').write_text('"users"\n')
        (self.steam / 'config' / 'config.vdf').write_text('"InstallConfigStore"\n')
        (self.steam / 'userdata' / '123' / 'config' / 'localconfig.vdf').write_text('"cfg"\n')

    def test_steam_root_prefers_environment(self):
        with mock.patch.dict(os.environ, {'STEAM_ROOT': str(self.steam)}):
            self.assertEqual(STATE.steam_root(), self.steam)

    def test_steam_profile_without_root_is_refused(self):
        with self.assertRaises(STATE.StateError):
            STATE.resolve_profiles(['steam'], 'tester', None)

    def test_steam_profile_expands_to_login_files(self):
        roots = STATE.resolve_profiles(['steam'], 'tester', self.steam)
        self.assertIn(f'{self.steam}/local.vdf', roots)
        self.assertIn(f'{self.steam}/config/loginusers.vdf', roots)
        self.assertIn(f'{self.steam}/userdata/*/config/localconfig.vdf', roots)

    def test_steam_export_marks_secrets_and_locks_modes(self):
        with mock.patch.dict(os.environ, {'STEAM_ROOT': str(self.steam)}):
            argv = ['export', '--out', str(self.out), '--profile', 'steam',
                    '--user', 'tester', '--no-compress']
            self.assertEqual(STATE.main(argv), 0)
        bundle = sorted(p for p in self.out.iterdir() if p.is_dir())[-1]
        manifest = STATE.load_manifest(bundle)
        self.assertTrue(manifest['contains_secrets'])
        self.assertEqual(bundle.stat().st_mode & 0o777, 0o700)
        for name in ('manifest.json', 'SHA256SUMS', manifest['payload']['file']):
            self.assertEqual((bundle / name).stat().st_mode & 0o777, 0o600)
        self.assertIn(str(self.steam / 'local.vdf'), manifest['entries'])
        self.assertEqual(STATE.verify_bundle(bundle, quiet=True)['totals']['files'], 4)

    def test_default_profile_excludes_steam(self):
        roots = STATE.resolve_profiles(['default'], 'tester', None)
        self.assertFalse([root for root in roots if 'Steam' in root])


class HostHelperTest(unittest.TestCase):
    def setUp(self):
        self.text = (DESKTOP_DIR / 'host-transfer.sh').read_text()

    def test_defaults_to_private_backup_directory(self):
        self.assertIn('/data/local/Droidspaces/backups', self.text)
        self.assertNotIn('/sdcard/Download/armada-container-state', self.text)

    def test_hands_bundles_to_the_container_user(self):
        self.assertIn('ARMADA_OWNER', self.text)
        self.assertIn('chmod -R u+rwX,go-rwx', self.text)
        self.assertNotIn('chmod -R a+rX', self.text)

    def test_pull_captures_container_config(self):
        self.assertIn('CONTAINER_CONFIG', self.text)
        self.assertIn('host/container.config', self.text)
        self.assertIn('/container.config', self.text)


class PartPickerTest(unittest.TestCase):
    """The GUI picker is fed by `parts`; keep that contract stable."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.steam = Path(self.tmp.name) / 'Steam'
        (self.steam / 'config').mkdir(parents=True)
        (self.steam / 'local.vdf').write_text('token\n')
        (self.steam / 'config' / 'loginusers.vdf').write_text('users\n')

    def test_parts_prints_one_row_per_part(self):
        buffer = io.StringIO()
        with mock.patch.dict(os.environ, {'STEAM_ROOT': str(self.steam)}), \
                contextlib.redirect_stdout(buffer):
            self.assertEqual(STATE.cmd_parts(STATE.build_parser().parse_args(['parts'])), 0)
        rows = [line.split('\t') for line in buffer.getvalue().splitlines() if line.strip()]
        self.assertEqual([row[0] for row in rows], list(STATE.PART_ORDER))
        for row in rows:
            self.assertEqual(len(row), 7, row)
            self.assertIn(row[5], ('yes', 'no'))
            int(row[3])
            int(row[4])
        steam = [row for row in rows if row[0] == 'steam'][0]
        self.assertEqual(steam[5], 'yes')
        self.assertEqual(steam[6], 'ok')

    def test_steam_part_reports_missing_installation(self):
        buffer = io.StringIO()
        with mock.patch.dict(os.environ, {'STEAM_ROOT': ''}), \
                mock.patch.object(STATE, 'steam_root', lambda: None), \
                contextlib.redirect_stdout(buffer):
            STATE.cmd_parts(STATE.build_parser().parse_args(['parts']))
        steam = [line.split('\t') for line in buffer.getvalue().splitlines()
                 if line.startswith('steam')][0]
        self.assertNotEqual(steam[6], 'ok')

    def test_expand_maps_aggregates_to_concrete_parts(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            STATE.cmd_expand(STATE.build_parser().parse_args(['expand', 'all']))
        self.assertEqual(buffer.getvalue().split(), list(STATE.PART_ORDER))
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            STATE.cmd_expand(STATE.build_parser().parse_args(['expand', 'default', 'steam']))
        self.assertEqual(buffer.getvalue().split(),
                         ['decky', 'config', 'local', 'systemd', 'user', 'steam'])

    def test_secret_profiles_are_detected_transitively(self):
        self.assertTrue(STATE.carries_secrets(['all']))
        self.assertTrue(STATE.carries_secrets(['steam']))
        self.assertTrue(STATE.carries_secrets(['keys']))
        self.assertFalse(STATE.carries_secrets(['default']))
        # `all` is the widest selectable set: it must expand to every profile.
        self.assertEqual(STATE.profile_names(['all']), set(STATE.PROFILES))


class RestoreSafetyTest(unittest.TestCase):
    """Regression cover for the containment check and absolute symlink entries."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / 'source'
        self.source.mkdir()
        self.out = self.base / 'bundles'
        self.target = self.base / 'target'
        self.target.mkdir()
        STATE.PROFILES['test'] = [str(self.source)]
        self.addCleanup(STATE.PROFILES.pop, 'test', None)

    def export(self):
        argv = ['export', '--out', str(self.out), '--profile', 'test',
                '--user', 'tester', '--no-compress']
        self.assertEqual(STATE.main(argv), 0)
        return sorted(p for p in self.out.iterdir() if p.is_dir())[-1]

    def test_absolute_symlink_entry_is_restored_not_rejected(self):
        # systemd wants=/aliases and similar entries are absolute symlinks; the
        # containment check must look at the parent, not the link target.
        os.symlink('/usr/lib/systemd/user/example.service',
                   self.source / 'alias.service')
        (self.source / 'plain.txt').write_text('data\n')
        bundle = self.export()
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(self.target)]), 0)
        restored = self.target / str(self.source).lstrip('/') / 'alias.service'
        self.assertTrue(restored.is_symlink())
        self.assertEqual(os.readlink(restored), '/usr/lib/systemd/user/example.service')

    def test_symlinked_parent_escaping_the_root_is_rejected(self):
        (self.source / 'sub').mkdir()
        (self.source / 'sub' / 'file.txt').write_text('data\n')
        bundle = self.export()
        outside = self.base / 'outside'
        outside.mkdir()
        staged = self.target / str(self.source).lstrip('/')
        staged.mkdir(parents=True)
        os.symlink(str(outside), staged / 'sub')
        # main() converts StateError into exit code 2; nothing may be written.
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(self.target)]), 2)
        self.assertFalse((outside / 'file.txt').exists())

    def test_restore_repairs_deleted_and_modified_entries(self):
        (self.source / 'a.txt').write_text('one\n')
        (self.source / 'b.txt').write_text('two\n')
        bundle = self.export()
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(self.target)]), 0)
        staged = self.target / str(self.source).lstrip('/')
        (staged / 'a.txt').unlink()
        (staged / 'b.txt').write_text('tampered\n')
        self.assertEqual(STATE.main(['import', str(bundle), '--root', str(self.target)]), 0)
        self.assertEqual((staged / 'a.txt').read_text(), 'one\n')
        self.assertEqual((staged / 'b.txt').read_text(), 'two\n')


if __name__ == '__main__':
    unittest.main()
