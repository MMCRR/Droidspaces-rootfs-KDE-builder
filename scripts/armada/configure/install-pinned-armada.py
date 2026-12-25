#!/usr/bin/env python3
"""Install repository-pinned Armada inputs after verifying the complete bundle."""
import argparse
import errno
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

PLUGIN_DIRS = {
    "usr/share/decky-plugins/armada-control",
    "usr/share/decky-plugins/armada-compat",
}
RUNTIME_PREFIXES = ("usr/libexec/armada/", "usr/lib/armada/", "usr/share/armada/")
# PRISM neural weights consumed by the Mesa-Chromaos Vulkan driver. Only the
# driver's own model directory is writable through this installer.
PRISM_PREFIXES = ("usr/share/chromaos/prism/",)
RUNTIME_FILES = {"usr/lib/decky-loader/armada-decky-sync"}

def safe_path(name):
    path = PurePosixPath(name)
    if (not name or path.is_absolute() or ".." in path.parts
            or str(path) != name or chr(92) in name):
        raise ValueError(f"unsafe input path: {name}")
    if not (name in RUNTIME_FILES or name.startswith(RUNTIME_PREFIXES)
            or name.startswith(PRISM_PREFIXES)
            or any(name.startswith(p + "/") for p in PLUGIN_DIRS)):
        raise ValueError(f"unexpected input destination: {name}")
    return path

def read_bundle(bundle):
    manifest = json.loads((bundle / "lock.json").read_text(encoding="utf-8"))
    if manifest["schema"] != 1 or manifest["archive"] != "payload.zip":
        raise ValueError("unsupported pinned input manifest")
    content = (bundle / "payload.zip").read_bytes()
    if hashlib.sha256(content).hexdigest() != manifest["archiveSha256"]:
        raise ValueError("pinned input archive SHA256 mismatch")
    expected = manifest["files"]
    if not expected:
        raise ValueError("empty pinned input manifest")
    replacements = manifest.get("replaceDirectories", [])
    if len(set(replacements)) != len(replacements) or not set(replacements) <= PLUGIN_DIRS:
        raise ValueError("unexpected replacement directory")
    files = {}
    with zipfile.ZipFile(BytesIO(content)) as archive:
        for member in archive.infolist():
            name = member.filename
            safe_path(name)
            if name in files or name not in expected:
                raise ValueError(f"unexpected or duplicate archive member: {name}")
            if stat.S_IFMT(member.external_attr >> 16) != stat.S_IFREG:
                raise ValueError(f"non-regular archive member: {name}")
            entry = expected[name]
            if entry["mode"] not in (0o644, 0o755):
                raise ValueError(f"unexpected file mode: {name}")
            data = archive.read(member)
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError(f"pinned input checksum mismatch: {name}")
            files[name] = data
    if files.keys() != expected.keys():
        raise ValueError("pinned input manifest does not match archive members")
    for directory in replacements:
        if not any(n.startswith(directory + "/") for n in files):
            raise ValueError(f"empty replacement directory: {directory}")
    return manifest, files

def install(bundle, root):
    manifest, files = read_bundle(bundle)
    # Validate every destination before making any change.
    root = root.absolute()
    if root.is_symlink():
        raise ValueError(f"symbolic link root: {root}")
    for name in files:
        current = root
        for part in safe_path(name).parts:
            current /= part
            if current.is_symlink():
                raise ValueError(f"symbolic link destination: {current}")
    root.mkdir(parents=True, exist_ok=True)
    for directory in manifest.get("replaceDirectories", []):
        target = root / directory
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".armada-pinned-", dir=target.parent) as temporary:
            stage = Path(temporary) / "new"
            stage.mkdir(mode=0o755)
            for name, data in files.items():
                if not name.startswith(directory + "/"):
                    continue
                destination = stage / name[len(directory) + 1:]
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
                destination.write_bytes(data)
                destination.chmod(manifest["files"][name]["mode"])
            previous = Path(temporary) / "previous"
            copied_previous = False
            if target.exists():
                try:
                    target.rename(previous)
                except OSError as error:
                    if error.errno != errno.EXDEV:
                        raise
                    # OverlayFS lower/merged directories may not support rename.
                    # Finish the backup before removing any original content.
                    shutil.copytree(target, previous, symlinks=True)
                    copied_previous = True
            try:
                if copied_previous:
                    shutil.rmtree(target)
                stage.rename(target)
            except OSError:
                if previous.exists():
                    if target.exists():
                        shutil.rmtree(target)
                    previous.rename(target)
                raise
    for name, data in files.items():
        if any(name.startswith(p + "/") for p in manifest.get("replaceDirectories", [])):
            continue
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        with tempfile.NamedTemporaryFile(prefix=".armada-pinned-", dir=target.parent, delete=False) as output:
            pending = Path(output.name)
            try:
                output.write(data)
                output.flush()
                pending.chmod(manifest["files"][name]["mode"])
                os.replace(pending, target)
            finally:
                pending.unlink(missing_ok=True)
    print(f"armada: installed pinned {manifest['name']}: {len(files)} files")
    return manifest

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("/"))
    args = parser.parse_args()
    try:
        install(args.bundle, args.root)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"armada pinned inputs: {error}\n")

if __name__ == "__main__":
    main()