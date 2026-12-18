#!/usr/bin/env python3
"""Export and restore the curated Droidspaces ArmadaOS container environment.

The container rootfs is a single directory on the Android data partition, so
rebuilding or rolling the container destroys everything arranged by hand. This
tool captures that curated delta into a verifiable bundle and restores it later.

Conventions borrowed from armadaos-freedom:
  * schema-1 manifests with strict validation (updates/decky_transaction.py)
  * streaming SHA-256 per file plus one digest for the whole payload
  * atomic writes (temp file in the target directory + os.replace + fsync)
  * persistent state under /var/lib/armada, machine config under /etc/armada

Bundle layout:
  armada-state-<stamp>/
    manifest.json      schema, provenance, every entry with mode/uid/gid/sha256
    payload.tar.zst    deterministic-ish tar of the recorded paths
    SHA256SUMS         sha256 of the two files above
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import glob
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

TOOL = 'armada-container-state'
SCHEMA = 1
VERSION = '1.0'
MANIFEST = 'manifest.json'
PAYLOAD_ZSTD = 'payload.tar.zst'
PAYLOAD_GZIP = 'payload.tar.gz'
SUMS = 'SHA256SUMS'

DEFAULT_EXCLUDES = [
    '**/.cache', '**/.cache/**',
    '**/cache', '**/cache/**', '**/Cache', '**/Cache/**',
    '**/.npm/_cacache/**', '**/node_modules/.cache/**',
    '**/logs/**', '**/log/**', '*.log', '**/*.log.*',
    '**/__pycache__/**', '**/*.pyc',
    '**/.git/objects/**', '**/.git/lfs/**',
    # Steam libraries stay out, but keep the tiny manifests that let Steam
    # re-detect installed games and prefixes (appmanifest_*.acf, version).
    '**/steamapps/common/**', '**/steamapps/downloading/**',
    '**/steamapps/shadercache/**', '**/steamapps/temp/**',
    '**/steamapps/workshop/**', '**/steamapps/compatdata/*/pfx/**',
    '**/.Trash/**',
]

PROFILES = {
    'decky': ['/home/{user}/homebrew'],
    'config': ['/etc/armada', '/var/lib/armada', '/etc/box64.box64rc'],
    'local': ['/usr/local'],
    'systemd': [
        '/etc/systemd/system/*.d',
        '/usr/lib/systemd/system/*.d',
        '/etc/systemd/user',
        '/home/{user}/.config/systemd/user',
    ],
    'user': ['/home/{user}/.config', '/home/{user}/.local/share'],
}
PROFILES['steam'] = [
    '{steam}/local.vdf',
    '{steam}/registry.vdf',
    '{steam}/ssfn*',
    '{steam}/config/config.vdf',
    '{steam}/config/loginusers.vdf',
    '{steam}/config/libraryfolders.vdf',
    '{steam}/userdata/*/config/localconfig.vdf',
    '{steam}/userdata/*/config/shortcuts.vdf',
    '{steam}/userdata/*/config/compat.vdf',
    '{steam}/steamapps/*.acf',
    '{steam}/steamapps/compatdata/*/version',
]
PROFILES['default'] = ['decky', 'config', 'local', 'systemd', 'user']

# Wider surface: system-wide overrides, home dotfiles, keys and Steam cloud saves.
PROFILES['etc-system'] = [
    '/etc/xdg',
    '/etc/environment.d',
    '/etc/udev/rules.d',
    '/etc/sysctl.d',
    '/etc/security/limits.d',
    '/etc/modprobe.d',
    '/etc/systemd/system',
    '/etc/pipewire',
    '/etc/wireplumber',
    '/etc/dconf',
]
PROFILES['dotfiles'] = [
    '/home/{user}/.bashrc',
    '/home/{user}/.bash_profile',
    '/home/{user}/.bash_logout',
    '/home/{user}/.profile',
    '/home/{user}/.gitconfig',
    '/home/{user}/.local/bin',
    '/home/{user}/.var',
]
PROFILES['keys'] = [
    '/home/{user}/.ssh',
    '/home/{user}/.gnupg',
    '/home/{user}/.mozilla',
]
PROFILES['gamesaves'] = [
    '{steam}/userdata/*/*/remote',
]
# Source checkouts kept in the container home. The global rules drop
# .git/objects, so this captures working trees and refs rather than history.
PROFILES['workspace'] = [
    '/home/{user}/Droidspaces-rootfs-KDE-builder',
    '/home/{user}/Droidspaces-rootfs-KDE-builder-main',
    '/home/{user}/armadaos-freedom',
    '/home/{user}/freedom-control',
    '/home/{user}/armada-compat',
]
# Profiles that carry credentials: the Steam refresh token lives in local.vdf
# (MachineUserConfigStore/ConnectCache) and loginusers.vdf records auto-login.
SECRET_PROFILES = {'steam', 'keys'}
PROFILES['all'] = ['default', 'etc-system', 'dotfiles', 'keys', 'gamesaves', 'steam', 'workspace']

# Labels for the interactive picker; keep them next to the profile definitions.
PART_INFO = {
    'decky': ('Decky 加载器与插件', 'homebrew：services/plugins/data/settings'),
    'config': ('Armada 配置', '/etc/armada、/var/lib/armada、box64rc'),
    'etc-system': ('系统覆盖', '/etc/xdg、udev/sysctl/limits/modprobe、systemd unit、pipewire'),
    'local': ('/usr/local', '自编译工具、FEX/box64、脚本'),
    'systemd': ('systemd drop-in', '服务覆盖片段'),
    'user': ('用户配置', '~/.config 与 ~/.local/share'),
    'workspace': ('工作区仓库', '构建仓库与上游克隆工作树（不含 git objects）'),
    'dotfiles': ('家目录配置', '.bashrc/.gitconfig/.local/bin/.var'),
    'keys': ('密钥', '~/.ssh、~/.gnupg、~/.mozilla（敏感）'),
    'gamesaves': ('游戏存档', 'Steam 云存档 userdata/*/*/remote'),
    'steam': ('Steam 登录', 'local.vdf 令牌、loginusers.vdf、库清单（敏感）'),
}
PART_ORDER = ('decky', 'config', 'etc-system', 'local', 'systemd', 'user',
              'workspace', 'dotfiles', 'keys', 'gamesaves', 'steam')


class StateError(RuntimeError):
    """Invalid bundle, unsafe path or unusable target."""


def sha256_stream(stream, chunk=1 << 20):
    digest = hashlib.sha256()
    while True:
        block = stream.read(chunk)
        if not block:
            break
        digest.update(block)
    return digest.hexdigest()


def sha256_file(path):
    with open(path, 'rb') as handle:
        return sha256_stream(handle)


def fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, data, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.state-', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    fsync_dir(path.parent)


def os_release():
    values = {}
    try:
        for line in Path('/etc/os-release').read_text(encoding='utf-8').splitlines():
            if '=' in line:
                key, _, raw = line.partition('=')
                values[key.strip()] = raw.strip().strip('"')
    except OSError:
        pass
    return {key: values.get(key, '') for key in ('NAME', 'VERSION_ID', 'VARIANT_ID', 'IMAGE_VERSION')}


def steam_root():
    """Locate the Steam installation whose credentials belong to this user."""
    env = os.environ.get('STEAM_ROOT', '').strip()
    if env and Path(env).is_dir():
        return Path(env)
    for candidate in (Path.home() / '.steam' / 'steam',
                      Path.home() / '.local' / 'share' / 'Steam'):
        try:
            if candidate.is_dir():
                return candidate.resolve()
        except OSError:
            continue
    return None


def resolve_profiles(names, user, steam=None):
    """Expand profile names into concrete path patterns (recursively)."""
    patterns = []
    seen = set()

    def add(name):
        if name in seen:
            return
        seen.add(name)
        if name not in PROFILES:
            raise StateError(f'unknown profile: {name}')
        for item in PROFILES[name]:
            if item in PROFILES:
                add(item)
            else:
                if '{steam}' in item and not steam:
                    raise StateError('Steam installation not found; set STEAM_ROOT')
                patterns.append(item.format(user=user, steam=steam or ''))

    for name in names:
        add(name)
    return patterns


def profile_names(names):
    """Expand profile names transitively (used to detect credential profiles)."""
    seen = set()

    def add(name):
        if name in seen:
            return
        if name not in PROFILES:
            raise StateError(f'unknown profile: {name}')
        seen.add(name)
        for item in PROFILES[name]:
            if item in PROFILES:
                add(item)

    for name in names:
        add(name)
    return seen


def carries_secrets(names):
    return bool(profile_names(names) & SECRET_PROFILES)


def excluded(path, excludes):
    text = str(path)
    name = os.path.basename(text)
    for pattern in excludes:
        if fnmatch.fnmatchcase(text, pattern) or fnmatch.fnmatchcase(name, pattern):
            return True
        if pattern.startswith('**/') and fnmatch.fnmatchcase(text, pattern[3:]):
            return True
    return False


def collect(roots, excludes, digest=True):
    """Walk every root and record files and symlinks with hashes and metadata."""
    entries = {}
    missing = []
    skipped = 0

    def record(path, st):
        key = str(path)
        mode = stat.S_IMODE(st.st_mode)
        if stat.S_ISLNK(st.st_mode):
            entries[key] = {
                'type': 'symlink', 'mode': mode, 'uid': st.st_uid, 'gid': st.st_gid,
                'target': os.readlink(path),
            }
            return
        item = {
            'type': 'file', 'mode': mode, 'uid': st.st_uid, 'gid': st.st_gid,
            'size': st.st_size, 'mtime': int(st.st_mtime),
        }
        if digest:
            with open(path, 'rb') as handle:
                item['sha256'] = sha256_stream(handle)
        entries[key] = item

    def walk(path):
        nonlocal skipped
        if excluded(path, excludes):
            skipped += 1
            return
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(st.st_mode) or stat.S_ISREG(st.st_mode):
            record(path, st)
            return
        if not stat.S_ISDIR(st.st_mode):
            skipped += 1
            return
        try:
            with os.scandir(path) as it:
                names = sorted(entry.name for entry in it)
        except PermissionError:
            skipped += 1
            return
        for name in names:
            walk(os.path.join(path, name))

    for pattern in roots:
        matches = [Path(p) for p in glob.glob(pattern, recursive=True)] if any(
            ch in pattern for ch in '*?[') else [Path(pattern)]
        for match in matches:
            if not os.path.lexists(match):
                missing.append(str(match))
                continue
            walk(str(match))
    return entries, missing, skipped


def write_payload(entries, destination, compress=True):
    """Stream a tar of the recorded entries into zstd (or gzip) and hash it."""
    destination = Path(destination)
    zstd = None
    if compress:
        zstd = shutil_which('zstd')
    if compress and zstd:
        proc = subprocess.Popen(
            [zstd, '-12', '-T0', '-q', '-o', str(destination), '-f'],
            stdin=subprocess.PIPE,
        )
        stream = proc.stdin
        tar_stream = stream
    else:
        stream = open(destination, 'wb')
        tar_stream = stream
        proc = None
    class HashingWriter:
        def write(self, data):
            return tar_stream.write(data)

        def flush(self):
            return tar_stream.flush()

    writer = HashingWriter()
    mode = 'w|' if proc is not None else 'w|gz'
    with tarfile.open(fileobj=writer, mode=mode, format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(entries):
            item = entries[path]
            info = tarfile.TarInfo(path.lstrip('/'))
            info.mode = item['mode']
            info.uid = item['uid']
            info.gid = item['gid']
            info.mtime = item.get('mtime', 0)
            info.uname = ''
            info.gname = ''
            if item['type'] == 'symlink':
                info.type = tarfile.SYMTYPE
                info.linkname = item['target']
                tar.addfile(info)
            else:
                info.type = tarfile.REGTYPE
                info.size = item['size']
                with open(path, 'rb') as handle:
                    tar.addfile(info, handle)
    if proc is not None:
        stream.close()
        if proc.wait() != 0:
            raise StateError('zstd compression failed')
        compression = 'zstd'
    else:
        stream.close()
        compression = 'gzip'
    # The manifest must describe the stored file, not the tar stream inside it.
    os.chmod(destination, 0o600)
    digest = sha256_file(destination)
    size = destination.stat().st_size
    return compression, digest, size


def shutil_which(name):
    for base in os.environ.get('PATH', '/usr/bin:/bin').split(':'):
        candidate = os.path.join(base, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def safe_relative(name):
    """Return the payload member as a safe relative posix path."""
    if not name or name.startswith('/'):
        raise StateError(f'unsafe payload member: {name!r}')
    pure = PurePosixPath(name)
    if '..' in pure.parts or str(pure) != name:
        raise StateError(f'unsafe payload member: {name!r}')
    return pure


def load_manifest(bundle):
    bundle = Path(bundle)
    path = bundle / MANIFEST
    if not path.is_file():
        raise StateError(f'not a state bundle (no {MANIFEST}): {bundle}')
    try:
        manifest = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise StateError(f'unreadable {MANIFEST}: {error}') from error
    required = {'schema', 'tool', 'version', 'created', 'source', 'profiles',
                'roots', 'excludes', 'payload', 'entries', 'totals'}
    missing = required - set(manifest)
    if missing:
        raise StateError(f'{MANIFEST} missing keys: {sorted(missing)}')
    if type(manifest['schema']) is not int or manifest['schema'] != SCHEMA:
        raise StateError(f'unsupported manifest schema: {manifest["schema"]!r}')
    if manifest['tool'] != TOOL:
        raise StateError(f'unexpected bundle tool: {manifest["tool"]!r}')
    payload = manifest['payload']
    if set(payload) < {'file', 'sha256', 'size', 'compression'}:
        raise StateError('payload section is incomplete')
    if payload['file'] not in (PAYLOAD_ZSTD, PAYLOAD_GZIP):
        raise StateError(f'unsupported payload name: {payload["file"]!r}')
    entries = manifest['entries']
    if not isinstance(entries, dict) or not entries:
        raise StateError('manifest records no entries')
    for key, item in entries.items():
        if not key.startswith('/') or '..' in PurePosixPath(key).parts:
            raise StateError(f'unsafe manifest path: {key!r}')
        if item.get('type') not in ('file', 'symlink'):
            raise StateError(f'unsupported entry type for {key}: {item.get("type")!r}')
        if type(item.get('mode')) is not int or type(item.get('uid')) is not int or type(item.get('gid')) is not int:
            raise StateError(f'incomplete metadata for {key}')
        if item['type'] == 'file' and not item.get('sha256'):
            raise StateError(f'missing sha256 for {key}')
        if item['type'] == 'symlink' and not item.get('target'):
            raise StateError(f'missing symlink target for {key}')
    return manifest


def verify_bundle(bundle, quiet=False):
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    payload = manifest['payload']
    archive = bundle / payload['file']
    if not archive.is_file():
        raise StateError(f'missing payload: {archive}')
    size = archive.stat().st_size
    if size != payload['size']:
        raise StateError(f'payload size mismatch: {size} != {payload["size"]}')
    digest = sha256_file(archive)
    if digest != payload['sha256']:
        raise StateError('payload SHA256 mismatch')
    entries = manifest['entries']
    seen = set()
    files = 0
    with tarfile.open(archive, 'r|*') as tar:
        for member in tar:
            relative = safe_relative(member.name)
            key = '/' + str(relative)
            item = entries.get(key)
            if item is None:
                raise StateError(f'payload member not in manifest: {key}')
            seen.add(key)
            if item['type'] == 'symlink':
                if member.issym() and member.linkname == item['target']:
                    continue
                raise StateError(f'symlink mismatch: {key}')
            handle = tar.extractfile(member)
            if handle is None:
                raise StateError(f'unreadable payload member: {key}')
            if sha256_stream(handle) != item['sha256']:
                raise StateError(f'content mismatch: {key}')
            files += 1
    absent = set(entries) - seen
    if absent:
        raise StateError(f'manifest entries missing from payload: {sorted(absent)[:5]}')
    if not quiet:
        print(f'ok  {bundle.name}: {len(entries)} entries verified '
              f'({files} files, {len(entries) - files} symlinks)')
    return manifest


def cmd_export(args):
    user = args.user or os.environ.get('USER') or Path.home().name
    secrets = carries_secrets(args.profile)
    roots = resolve_profiles(args.profile, user, steam_root()) + list(args.include)
    excludes = list(DEFAULT_EXCLUDES) + list(args.exclude)
    print(f'scanning {len(roots)} root(s) as user {user}')
    entries, missing, skipped = collect(roots, excludes)
    if not entries:
        raise StateError('nothing to export: every root was empty or excluded')
    total = sum(item.get('size', 0) for item in entries.values())
    files = sum(1 for item in entries.values() if item['type'] == 'file')
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    name = f'armada-state-{args.label or "default"}-{stamp}'
    staging = out / (name + '.partial')
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    # Bundles can carry credentials, so keep them private by default.
    os.chmod(staging, 0o700)
    compress = not args.no_compress
    payload_name = PAYLOAD_ZSTD if (compress and shutil_which('zstd')) else PAYLOAD_GZIP
    compression, digest, size = write_payload(entries, staging / payload_name, compress=compress)
    manifest = {
        'schema': SCHEMA,
        'tool': TOOL,
        'version': VERSION,
        'created': dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        'source': {
            'hostname': os.uname().nodename,
            'kernel': os.uname().release,
            'machine': os.uname().machine,
            'user': user,
            'os_release': os_release(),
        },
        'profiles': list(args.profile),
        'contains_secrets': secrets,
        'roots': roots,
        'excludes': excludes,
        'payload': {
            'file': payload_name,
            'sha256': digest,
            'size': size,
            'compression': compression,
        },
        'entries': entries,
        'totals': {'entries': len(entries), 'files': files,
                   'symlinks': len(entries) - files, 'bytes': total},
    }
    atomic_write(staging / MANIFEST,
                 json.dumps(manifest, indent=2, sort_keys=True).encode('utf-8') + b'\n',
                 mode=0o600)
    sums = (f'{digest}  {payload_name}\n'
            f'{sha256_file(staging / MANIFEST)}  {MANIFEST}\n')
    atomic_write(staging / SUMS, sums.encode('utf-8'), mode=0o600)
    final = out / name
    if final.exists():
        shutil.rmtree(final)
    os.replace(staging, final)
    fsync_dir(out)
    if missing:
        print(f'note: {len(missing)} root(s) absent and skipped: {missing[:3]}')
    print(f'ok  {final}')
    if secrets:
        print('    WARNING: this bundle contains Steam credentials '
              '(local.vdf ConnectCache token, loginusers.vdf auto-login); keep it private')
    print(f'    {len(entries)} entries ({files} files, {len(entries) - files} symlinks), '
          f'{total / 1048576:.1f} MiB raw -> {size / 1048576:.1f} MiB {compression}')
    if skipped:
        print(f'    {skipped} path(s) skipped (excluded, unreadable or special)')
    return 0


def selected_by_only(key, only):
    if not only:
        return True
    return any(key == prefix or key.startswith(prefix.rstrip('/') + '/') for prefix in only)


def ensure_parents(path, item):
    """Create the missing parents of a restored entry and give them its owner.

    The manifest records files and symlinks only, so the directories between
    them are recreated here. os.makedirs would leave them owned by whoever runs
    the restore - root in practice - and the restored user could not write next
    to its own files. That is how a restored Slay the Spire 2 lost its user://
    directory and quit on startup.
    """
    missing = []
    current = path
    while not current.exists() and current.parent != current:
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        directory.mkdir()
        if os.geteuid() == 0:
            os.chown(directory, item['uid'], item['gid'])


def cmd_import(args):
    bundle = Path(args.bundle).expanduser()
    manifest = verify_bundle(bundle, quiet=True)
    entries = manifest['entries']
    root = Path(args.root).expanduser()
    if not root.is_dir():
        raise StateError(f'target root is not a directory: {root}')
    root_resolved = root.resolve()
    plan = []
    conflicts = []
    unwritable = []
    for key in sorted(entries):
        if not selected_by_only(key, args.only):
            continue
        item = entries[key]
        target = root / key.lstrip('/')
        # Validate the parent only: the entry itself may be a symlink whose
        # target is an absolute path (systemd wants=/ aliases look like that),
        # and os.replace() replaces the link, never the file it points at.
        try:
            target.parent.resolve().relative_to(root_resolved)
        except ValueError:
            raise StateError(f'target escapes the restore root: {target.parent}')
        action = 'create'
        if os.path.lexists(target):
            if item['type'] == 'symlink':
                same = os.path.islink(target) and os.readlink(target) == item['target']
            else:
                same = (os.path.isfile(target) and not os.path.islink(target)
                        and sha256_file(target) == item['sha256'])
            if same:
                action = 'unchanged'
            elif args.overwrite == 'keep':
                action = 'keep'
            else:
                action = 'replace'
                conflicts.append(key)
        if action in ('create', 'replace'):
            probe = target.parent
            while not probe.exists() and probe != root:
                probe = probe.parent
            if not os.access(probe, os.W_OK):
                unwritable.append(key)
        plan.append((key, target, item, action))
    counts = {}
    for _, _, _, action in plan:
        counts[action] = counts.get(action, 0) + 1
    if args.dry_run:
        print(f'plan for {bundle.name} -> {root}')
        for action in ('create', 'replace', 'unchanged', 'keep'):
            if counts.get(action):
                print(f'  {action:9} {counts[action]}')
        if unwritable:
            print(f'  needs root: {len(unwritable)} path(s), e.g. {unwritable[:3]}')
        return 0
    if unwritable and not args.skip_unwritable:
        raise StateError(
            f'{len(unwritable)} path(s) need root, e.g. {unwritable[:3]}; '
            're-run with sudo, or pass --skip-unwritable')
    wanted = {key for key, _, _, action in plan
              if action in ('create', 'replace') and key not in unwritable}
    applied = 0
    archive = bundle / manifest['payload']['file']
    with tarfile.open(archive, 'r|*') as tar:
        for member in tar:
            key = '/' + str(safe_relative(member.name))
            if key not in wanted:
                continue
            item = entries[key]
            target = root / key.lstrip('/')
            ensure_parents(target.parent, item)
            if item['type'] == 'symlink':
                tmp = target.parent / f'.state-{os.getpid()}.lnk'
                if os.path.lexists(tmp):
                    os.unlink(tmp)
                os.symlink(item['target'], tmp)
                os.replace(tmp, target)
                applied += 1
                continue
            handle = tar.extractfile(member)
            if handle is None:
                raise StateError(f'unreadable payload member: {key}')
            fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix='.state-')
            digest = hashlib.sha256()
            with os.fdopen(fd, 'wb') as out:
                while True:
                    block = handle.read(1 << 20)
                    if not block:
                        break
                    digest.update(block)
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
            if digest.hexdigest() != item['sha256']:
                os.unlink(tmp)
                raise StateError(f'content mismatch while restoring: {key}')
            os.chmod(tmp, item['mode'])
            if os.geteuid() == 0:
                os.chown(tmp, item['uid'], item['gid'])
            try:
                os.utime(tmp, (item.get('mtime', 0), item.get('mtime', 0)))
            except OSError:
                pass
            os.replace(tmp, target)
            applied += 1
    fsync_dir(root)
    print(f'ok  restored {applied} entr(y/ies) into {root}')
    for action in ('unchanged', 'keep'):
        if counts.get(action):
            print(f'    {counts[action]} {action}')
    if unwritable:
        print(f'    {len(unwritable)} skipped (needed root)')
    if conflicts and args.overwrite != 'keep':
        print(f'    {len(conflicts)} existing path(s) replaced')
    return 0


def cmd_verify(args):
    verify_bundle(Path(args.bundle).expanduser())
    return 0


def cmd_inspect(args):
    manifest = load_manifest(Path(args.bundle).expanduser())
    totals = manifest['totals']
    source = manifest['source']
    print(f'bundle     {manifest["tool"]} {manifest["version"]} (schema {manifest["schema"]})')
    print(f'created    {manifest["created"]}')
    print(f'source     {source.get("hostname")} {source.get("machine")} '
          f'{source.get("os_release", {}).get("NAME", "")} '
          f'{source.get("os_release", {}).get("VERSION_ID", "")}')
    print(f'user       {source.get("user")}')
    print(f'profiles   {", ".join(manifest["profiles"])}')
    print(f'payload    {manifest["payload"]["file"]} '
          f'{manifest["payload"]["size"] / 1048576:.1f} MiB '
          f'{manifest["payload"]["compression"]}')
    print(f'entries    {totals["entries"]} ({totals["files"]} files, '
          f'{totals["symlinks"]} symlinks, {totals["bytes"] / 1048576:.1f} MiB raw)')
    for root in manifest['roots']:
        print(f'root       {root}')
    if args.paths:
        for key in sorted(manifest['entries']):
            print(f'  {manifest["entries"][key]["type"][:4]} {key}')
    return 0


def cmd_parts(args):
    """Print one line per selectable part: name, label, description, size, entries."""
    user = args.user or os.environ.get('USER') or Path.home().name
    steam = steam_root()
    for name in PART_ORDER:
        label, description = PART_INFO[name]
        size = count = 0
        state = 'ok'
        try:
            roots = resolve_profiles([name], user, steam)
            entries, _missing, _skipped = collect(roots, DEFAULT_EXCLUDES, digest=False)
            size = sum(item.get('size', 0) for item in entries.values())
            count = len(entries)
        except StateError as error:
            state = str(error)
        secret = 'yes' if name in SECRET_PROFILES else 'no'
        print('\t'.join((name, label, description, str(size), str(count), secret, state)))
    return 0


def cmd_expand(args):
    """Expand aggregate names (all/default) into the concrete selectable parts."""
    names = profile_names(args.names) & set(PART_ORDER)
    print(' '.join(name for name in PART_ORDER if name in names))
    return 0


def cmd_profiles(args):
    for name in sorted(PROFILES):
        print(f'{name}:')
        for item in PROFILES[name]:
            marker = '  (profile) ' if item in PROFILES else '  '
            print(f'{marker}{item}')
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog=TOOL,
        description='Export and restore the curated Droidspaces ArmadaOS container environment.')
    parser.add_argument('--version', action='version', version=f'{TOOL} {VERSION}')
    sub = parser.add_subparsers(dest='command', required=True)

    export = sub.add_parser('export', help='capture the curated environment into a bundle')
    export.add_argument('--out', required=True, help='directory that receives the bundle')
    export.add_argument('--profile', action='append', default=None,
                        help='profile to export (repeatable, default: default)')
    export.add_argument('--include', action='append', default=[],
                        help='extra absolute path or glob (repeatable)')
    export.add_argument('--exclude', action='append', default=[],
                        help='extra exclude glob (repeatable)')
    export.add_argument('--user', default=None, help='home directory owner (default: $USER)')
    export.add_argument('--label', default=None, help='label used in the bundle name')
    export.add_argument('--no-compress', action='store_true', help='write gzip instead of zstd')
    export.set_defaults(func=cmd_export)

    verify = sub.add_parser('verify', help='validate a bundle against its manifest')
    verify.add_argument('bundle')
    verify.set_defaults(func=cmd_verify)

    restore = sub.add_parser('import', help='restore a bundle into a target root')
    restore.add_argument('bundle')
    restore.add_argument('--root', default='/', help='restore root (default: /)')
    restore.add_argument('--dry-run', action='store_true', help='show the plan only')
    restore.add_argument('--overwrite', choices=('replace', 'keep'), default='replace',
                         help='policy for existing, differing paths (default: replace)')
    restore.add_argument('--only', action='append', default=[],
                         help='restore only paths under this prefix (repeatable)')
    restore.add_argument('--skip-unwritable', action='store_true',
                         help='skip paths that need root instead of failing')
    restore.set_defaults(func=cmd_import)

    inspect = sub.add_parser('inspect', help='print bundle metadata without touching the system')
    inspect.add_argument('bundle')
    inspect.add_argument('--paths', action='store_true', help='also list every recorded path')
    inspect.set_defaults(func=cmd_inspect)

    profiles = sub.add_parser('profiles', help='list available profiles')
    profiles.set_defaults(func=cmd_profiles)

    parts = sub.add_parser('parts', help='list selectable parts with sizes (TSV)')
    parts.add_argument('--user', default=None, help='home directory owner (default: $USER)')
    parts.set_defaults(func=cmd_parts)

    expand = sub.add_parser('expand', help='expand aggregate profile names into parts')
    expand.add_argument('names', nargs='+', help='profile names, e.g. all default steam')
    expand.set_defaults(func=cmd_expand)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, 'profile', None) is None and args.command == 'export':
        args.profile = ['default']
    try:
        return args.func(args)
    except StateError as error:
        print(f'{TOOL}: {error}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(f'{TOOL}: interrupted', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())
