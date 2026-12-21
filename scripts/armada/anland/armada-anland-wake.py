#!/usr/bin/python3
"""Wake the Anland game session after the Android consumer re-attaches.

The Anland backend in gamescope opens a public session and waits for the
Android display consumer. When the consumer goes away (screen off, app in the
background) gamescope stops presenting: ``Is Paused: true`` and
``Total Presents Completed`` stops moving. Presentation resumes when the
consumer re-attaches, but when the re-attach lands and frames stay frozen the
session is left as a black screen with a frozen MangoHud row.

This daemon watches that transition. It does nothing while no consumer is
attached (nothing to wake) and it never restarts the session more than once
per COOLDOWN seconds.
"""
import argparse
import re
import subprocess
import sys
import time

GAMESCOPECTL = '/usr/bin/gamescopectl'
SERVICE = 'gamescope-session-plus@steam.service'
TICK = 5.0
GRACE = 12.0
COOLDOWN = 180.0
TAG = 'armada-anland-wake'
PRESENTS = re.compile(r'Total Presents Completed:\s*(\d+)')
PAUSED = re.compile(r'Is Paused:\s*(true|false)')


def log(message):
    print('%s: %s' % (TAG, message), flush=True)


def backend_info():
    """Return (presents, paused) or None when gamescope is not running."""
    try:
        proc = subprocess.run([GAMESCOPECTL, 'backend_info'], capture_output=True,
                              text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    # gamescopectl writes the convar dump to stderr, not stdout.
    out = proc.stdout + proc.stderr
    presents = PRESENTS.search(out)
    paused = PAUSED.search(out)
    if not presents or not paused:
        return None
    return int(presents.group(1)), paused.group(1) == 'true'


def consumer_inode(path='/proc/net/unix'):
    """Inode of the connected Anland consumer socket, or None."""
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            lines = handle.readlines()
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        if len(fields) < 8 or 'anland-' not in fields[7]:
            continue
        if fields[5] == '03':          # SS_CONNECTED
            return fields[6]
    return None


def decide(state, now, presents, paused, inode):
    """Advance the watchdog state and return 'idle', 'wait' or 'wake'."""
    if 'inode' not in state:
        state['inode'] = inode
    if presents > 0:
        state['presented'] = True
    if state.get('presents') != presents:
        state['presents'] = presents
        state['reconnect'] = None
        return 'idle'
    if not paused or inode is None:
        state['reconnect'] = None
        return 'idle'
    if inode != state.get('inode'):
        state['reconnect'] = now
        state['inode'] = inode
    reconnect = state.get('reconnect')
    if reconnect is None or now - reconnect < GRACE:
        return 'wait'
    # A session that never presented is only waiting for its first consumer;
    # restarting it would not give it one.
    if not state.get('presented'):
        return 'wait'
    if now - state.get('woke', -COOLDOWN) < COOLDOWN:
        return 'wait'
    state['woke'] = now
    state['reconnect'] = None
    return 'wake'


def wake():
    log('presentation frozen after the consumer re-attached; restarting %s' % SERVICE)
    result = subprocess.run(['/usr/bin/systemctl', '--user', 'restart', SERVICE],
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        log('restart failed: %s' % result.stderr.strip()[:200])
    return result.returncode == 0


def once():
    info = backend_info()
    if info is None:
        log('gamescope backend not reachable; nothing to do')
        return 0
    presents, paused = info
    inode = consumer_inode()
    state = {'presents': presents, 'inode': inode}
    log('presents=%d paused=%s consumer=%s' % (presents, paused, inode or 'none'))
    return 0


def watch():
    state = {}
    while True:
        info = backend_info()
        if info is not None:
            presents, paused = info
            verdict = decide(state, time.monotonic(), presents, paused, consumer_inode())
            if verdict == 'wake':
                wake()
        time.sleep(TICK)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true',
                        help='report the current Anland presentation state and exit')
    args = parser.parse_args()
    if args.once:
        return once()
    try:
        watch()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
