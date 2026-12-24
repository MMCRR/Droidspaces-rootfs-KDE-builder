"""Regression coverage for pinned image inputs, socket peers and game defaults."""
import ast
import contextlib
import errno
import importlib.util
import io
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import struct
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ROOT / "scripts/armada/pinned-inputs"

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

INSTALL = load("pinned", "scripts/armada/configure/install-pinned-armada.py")
SOCKET = load("session_patch", "scripts/armada/configure/patch-armada-session-socket.py")
STABILITY = load("stability", "scripts/armada/configure/configure-sts2-stability.py")

class PinnedInputsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="armada-input-test-", dir=Path.home() / ".cache")
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.root = self.work / "root"

    def install(self, name):
        with contextlib.redirect_stdout(io.StringIO()):
            return INSTALL.install(BUNDLES / name, self.root)

    def copy_bundle(self, name="runtime"):
        target = self.work / "bundle"
        shutil.copytree(BUNDLES / name, target)
        return target

    def test_every_pinned_file_is_covered(self):
        counts = {}
        for name in ("runtime", "control", "compat"):
            manifest, files = INSTALL.read_bundle(BUNDLES / name)
            counts[name] = len(files)
            self.assertEqual(files.keys(), manifest["files"].keys())
        self.assertEqual(counts, {"runtime": 16, "control": 44, "compat": 30})

    def test_runtime_launcher_imports_resolve(self):
        # The refreshed launcher imports armada_appimage and armada_launch_plugins
        # and shells out to armada-image-launch. Those are newer than the base
        # image, so the runtime bundle has to carry them or the launcher dies on
        # ImportError before it can start a game. armada_turnip stays base-image
        # only, exactly as it was before the refresh.
        _, files = INSTALL.read_bundle(BUNDLES / "runtime")
        manifest, _ = INSTALL.read_bundle(BUNDLES / "runtime")
        modules = {name.rsplit("/", 1)[-1][:-3] for name in files
                   if name.startswith("usr/lib/armada/") and name.endswith(".py")}
        launcher = files["usr/libexec/armada/armada-game-launch"].decode("utf-8")
        imported = {alias.name for node in ast.walk(ast.parse(launcher))
                    if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module for node in ast.walk(ast.parse(launcher))
                     if isinstance(node, ast.ImportFrom) and node.module}
        launcher_imports = {name for name in imported if name.startswith("armada_")}
        self.assertIn("armada_appimage", launcher_imports)
        self.assertEqual(launcher_imports - modules, {"armada_turnip"})
        self.assertIn("usr/libexec/armada/armada-image-launch", files)
        self.assertEqual(manifest["files"]["usr/libexec/armada/armada-image-launch"]["mode"], 0o755)
        for name in ("usr/lib/armada/armada_appimage.py", "usr/lib/armada/armada_launch_plugins.py"):
            self.assertEqual(manifest["files"][name]["mode"], 0o644)

    def test_runtime_install_is_repeatable(self):
        manifest = self.install("runtime")
        before = {p: (self.root / p).read_bytes() for p in manifest["files"]}
        self.install("runtime")
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in before})
        self.assertEqual((self.root / "usr/libexec/armada/armada-control").stat().st_mode & 0o777, 0o755)

    def test_plugin_install_removes_stale_files(self):
        target = self.root / "usr/share/decky-plugins/armada-control"
        target.mkdir(parents=True)
        (target / "obsolete.py").write_text("stale")
        manifest = self.install("control")
        self.assertFalse((target / "obsolete.py").exists())
        self.install("control")
        actual = {p.relative_to(self.root).as_posix() for p in target.rglob("*") if p.is_file()}
        self.assertEqual(actual, set(manifest["files"]))

    def old_plugin(self, name="control"):
        target = self.root / f"usr/share/decky-plugins/armada-{name}"
        target.mkdir(parents=True)
        old = target / "obsolete.py"
        old.write_bytes(b"old plugin")
        old.chmod(0o640)
        (target / "old-link").symlink_to("obsolete.py")
        return target

    def plugin_snapshot(self, target):
        return {p.relative_to(target).as_posix():
                ("symlink", os.readlink(p)) if p.is_symlink() else
                ("file", p.read_bytes(), p.stat().st_mode & 0o777)
                for p in target.rglob("*") if p.is_symlink() or p.is_file()}

    def overlay_rename(self, target, fail_stage=False):
        rename = Path.rename
        def invoke(source, destination):
            if source == target:
                raise OSError(errno.EXDEV, "Invalid cross-device link", str(source))
            if fail_stage and source.name == "new" and Path(destination) == target:
                raise OSError(errno.EIO, "injected stage rename failure")
            return rename(source, destination)
        return invoke

    def test_lower_layer_plugin_directory_is_replaced(self):
        for name in ("control", "compat"):
            with self.subTest(bundle=name):
                target = self.old_plugin(name)
                with patch.object(Path, "rename", self.overlay_rename(target)):
                    manifest = self.install(name)
                self.assertFalse((target / "obsolete.py").exists())
                self.assertFalse((target / "old-link").is_symlink())
                actual = {p.relative_to(self.root).as_posix() for p in target.rglob("*") if p.is_file()}
                self.assertEqual(actual, set(manifest["files"]))
                for relative, expected in manifest["files"].items():
                    self.assertEqual((self.root / relative).stat().st_mode & 0o777, expected["mode"])
                self.assertEqual(list(target.parent.glob(".armada-pinned-*")), [])

    def test_lower_layer_plugin_is_restored_if_stage_rename_fails(self):
        target = self.old_plugin()
        before = self.plugin_snapshot(target)
        with patch.object(Path, "rename", self.overlay_rename(target, fail_stage=True)):
            with self.assertRaisesRegex(OSError, "stage rename failure"):
                self.install("control")
        self.assertEqual(self.plugin_snapshot(target), before)
        self.assertEqual(list(target.parent.glob(".armada-pinned-*")), [])

    def test_failed_lower_layer_backup_keeps_original(self):
        target = self.old_plugin()
        before = self.plugin_snapshot(target)
        with patch.object(Path, "rename", self.overlay_rename(target)):
            with patch.object(INSTALL.shutil, "copytree", side_effect=OSError(errno.ENOSPC, "backup full")):
                with self.assertRaisesRegex(OSError, "backup full"):
                    self.install("control")
        self.assertEqual(self.plugin_snapshot(target), before)
        self.assertEqual(list(target.parent.glob(".armada-pinned-*")), [])

    def test_partial_lower_layer_removal_restores_original(self):
        target = self.old_plugin()
        before = self.plugin_snapshot(target)
        rmtree = shutil.rmtree
        injected = []
        def interrupted(path, *args, **kwargs):
            if Path(path) == target and not injected:
                injected.append(True)
                (target / "obsolete.py").unlink()
                raise OSError(errno.EIO, "injected removal failure")
            return rmtree(path, *args, **kwargs)
        with patch.object(Path, "rename", self.overlay_rename(target)):
            with patch.object(INSTALL.shutil, "rmtree", interrupted):
                with self.assertRaisesRegex(OSError, "removal failure"):
                    self.install("control")
        self.assertEqual(injected, [True])
        self.assertEqual(self.plugin_snapshot(target), before)
        self.assertEqual(list(target.parent.glob(".armada-pinned-*")), [])

    def test_non_exdev_backup_error_is_not_hidden(self):
        target = self.old_plugin()
        before = self.plugin_snapshot(target)
        rename = Path.rename
        def denied(source, destination):
            if source == target:
                raise PermissionError(errno.EACCES, "backup denied")
            return rename(source, destination)
        with patch.object(Path, "rename", denied):
            with self.assertRaisesRegex(PermissionError, "backup denied"):
                self.install("control")
        self.assertEqual(self.plugin_snapshot(target), before)

    def test_corrupt_archive_is_rejected_before_writes(self):
        bundle = self.copy_bundle()
        archive = bundle / "payload.zip"
        archive.write_bytes(archive.read_bytes() + b"corrupt")
        with self.assertRaisesRegex(ValueError, "archive SHA256 mismatch"):
            INSTALL.install(bundle, self.root)
        self.assertFalse(self.root.exists())

    def test_incorrect_file_digest_is_rejected_before_writes(self):
        bundle = self.copy_bundle()
        lock = bundle / "lock.json"
        manifest = json.loads(lock.read_text())
        next(iter(manifest["files"].values()))["sha256"] = "0" * 64
        lock.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            INSTALL.install(bundle, self.root)
        self.assertFalse(self.root.exists())

    def test_traversal_and_unexpected_destinations_are_rejected(self):
        for name in ("../escape", "/usr/lib/armada/escape", "etc/shadow", "usr/lib/armada/../escape",
                     "usr/lib/decky-loader/other-script", "usr/lib/decky-loader/armada-decky-sync.bak"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                INSTALL.safe_path(name)

    def test_symlink_destination_is_rejected(self):
        outside = self.work / "outside"
        outside.mkdir()
        self.root.mkdir()
        (self.root / "usr").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolic link destination"):
            self.install("runtime")
        self.assertEqual(list(outside.iterdir()), [])

    def raw_control(self):
        _, files = INSTALL.read_bundle(BUNDLES / "runtime")
        return files["usr/libexec/armada/armada-control"]

    def patched_control(self):
        target = self.work / "armada-control"
        target.write_bytes(self.raw_control())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SOCKET.main(["patch", str(target)]), 0)
        return target

    def test_socket_patch_repeated_and_partial_patch_rejected(self):
        target = self.patched_control()
        before = target.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SOCKET.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_bytes(), before)
        target.write_text(target.read_text().replace("uid != session_uid", "uid != -1"))
        bad = target.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(SOCKET.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_bytes(), bad)

    def test_socket_anchor_failure_does_not_partially_patch(self):
        target = self.work / "armada-control"
        bad = self.raw_control().replace(b"    if uid == 0:", b"    if uid < 1:")
        target.write_bytes(bad)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(SOCKET.main(["patch", str(target)]), 0)
        self.assertEqual(target.read_bytes(), bad)

    def session_handler(self):
        tree = ast.parse(self.patched_control().read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "handle_session")
        namespace = dict(os=os, pwd=pwd, socket=socket, struct=struct, PERF=types.SimpleNamespace(reapply=lambda: {"applied": True}))
        exec(compile(ast.Module(body=[node], type_ignores=[]), "handle_session", "exec"), namespace)
        return namespace["handle_session"]

    def test_real_peer_can_use_session_handler(self):
        handler = self.session_handler()
        user = pwd.getpwuid(os.getuid()).pw_name
        conn, peer = socket.socketpair()
        self.addCleanup(peer.close)
        with patch.dict(os.environ, {"ARMADA_SESSION_USER": user}), conn:
            if os.getuid() == 0:
                with self.assertRaises(ValueError):
                    handler({"action": "reapply_perf"}, conn)
            else:
                self.assertEqual(handler({"action": "reapply_perf"}, conn), {"applied": True})

    def test_root_and_other_uid_are_rejected(self):
        handler = self.session_handler()
        account = pwd.getpwuid(os.getuid())
        for uid in (0, account.pw_uid + 10000):
            conn = types.SimpleNamespace(getsockopt=lambda *_, uid=uid: struct.pack("3i", 123, uid, 123))
            with patch.dict(os.environ, {"ARMADA_SESSION_USER": account.pw_name}), self.assertRaisesRegex(ValueError, "session user"):
                handler({"action": "reapply_perf"}, conn)

    def game_config(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return path

    def test_stability_initialization_preserves_global_and_other_games(self):
        defaults = self.game_config("usr/share/armada/game-tweaks.json", {"global": {"box64Profile": "default"}})
        local = self.game_config("etc/armada/game-tweaks.json", {"global": {"box64Profile": "fast"}, "games": {"123": {"nice": 3}}})
        with contextlib.redirect_stdout(io.StringIO()):
            STABILITY.configure(self.root)
        data = json.loads(local.read_text())
        self.assertEqual(data["global"], {"box64Profile": "fast"})
        self.assertEqual(data["games"], {"123": {"nice": 3}, "2868840": {"box64Profile": "default"}})
        before = (defaults.read_bytes(), local.read_bytes())
        with contextlib.redirect_stdout(io.StringIO()):
            STABILITY.configure(self.root)
        self.assertEqual(before, (defaults.read_bytes(), local.read_bytes()))

    def test_stability_preserves_explicit_game_choice(self):
        self.game_config("usr/share/armada/game-tweaks.json", {"global": {}})
        local = self.game_config("etc/armada/game-tweaks.json", {"games": {"2868840": {"box64Profile": "compatible"}}})
        before = local.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            STABILITY.configure(self.root)
        self.assertEqual(before, local.read_bytes())

    def test_stability_invalid_local_does_not_modify_defaults(self):
        defaults = self.game_config("usr/share/armada/game-tweaks.json", {"global": {}})
        local = self.game_config("etc/armada/game-tweaks.json", {})
        local.write_text("broken json")
        before = defaults.read_bytes()
        with self.assertRaises(ValueError):
            STABILITY.configure(self.root)
        self.assertEqual(defaults.read_bytes(), before)

if __name__ == "__main__":
    unittest.main()