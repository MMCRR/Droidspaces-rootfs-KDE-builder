#!/usr/bin/python3
"""Wake the Anland game session when the consumer returns but frames stay frozen.

How Anland works (Droidspaces src/android/anland/display_daemon.c): a broker
daemon on the Android side listens on a per-container socket that is bind
mounted into the container as /run/display.sock. The compositor inside the
container connects as the *producer*, the Anland app connects as the
*consumer* and hands over its buffer fds, and the broker relays that handshake.

With no consumer there are no fds to render into, so gamescope stops
presenting (``Is Paused: true`` and ``Total Presents Completed`` frozen, the
phone keeps the last frame). When the consumer comes back the broker delivers
the fds again and the producer logs ``Anland: session reconnected``.

This daemon counts those reconnect lines from the session journal and, if the
present counter is still frozen GRACE seconds after a reconnect, restarts the
gamescope session so the handshake starts over. A session that never presented
is never touched (there is nothing to wake), and a restart is rate limited to
one per COOLDOWN seconds.
"""
import argparse
import re
import subprocess
import sys
import threading
import time

GAMESCOPECTL = '/usr/bin/gamescopectl'
SERVICE = 'gamescope-session-plus@steam.service'
RECONNECT = 'Anland: session reconnected'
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


class JournalWatcher(threading.Thread):
    """Count ``Anland: session reconnected`` lines as they appear."""

    def __init__(self):
        super().__init__(daemon=True)
        self.count = 0

    def run(self):
        while True:
            try:
                # The container has no per-user journal: the session logs land
                # in the system journal with _SYSTEMD_USER_UNIT set.
                proc = subprocess.Popen(
                    ['/usr/bin/journalctl', '-b', '-n', '0', '-f', '-o', 'cat',
                     '_SYSTEMD_USER_UNIT=' + SERVICE],
                    stdout=subprocess.PIPE, text=True, errors='replace')
            except OSError:
                time.sleep(TICK)
                continue
            for line in proc.stdout:
                if RECONNECT in line:
                    self.count += 1
            time.sleep(TICK)


def decide(state, now, presents, paused, reconnects):
    """Advance the watchdog state and return 'idle', 'wait' or 'wake'."""
    if 'reconnects' not in state:
        # First observation: record the baseline, never act on it.
        state['reconnects'] = reconnects
        state['presents'] = presents
        if presents > 0:
            state['presented'] = True
        return 'idle'
    if presents > 0:
        state['presented'] = True
    if state.get('presents') != presents:
        state['presents'] = presents
        return 'idle'
    if not paused:
        return 'idle'
    if reconnects != state['reconnects']:
        state['reconnects'] = reconnects
        state['reconnect_at'] = now
    at = state.get('reconnect_at')
    if at is None or now - at < GRACE:
        return 'wait'
    if not state.get('presented'):
        return 'wait'
    if now - state.get('woke', -COOLDOWN) < COOLDOWN:
        return 'wait'
    state['woke'] = now
    state['reconnect_at'] = None
    return 'wake'


def wake():
    log('presentation frozen after a consumer reconnect; restarting %s' % SERVICE)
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
    log('presents=%d paused=%s' % (presents, paused))
    return 0


def watch():
    watcher = JournalWatcher()
    watcher.start()
    state = {}
    while True:
        info = backend_info()
        if info is not None:
            presents, paused = info
            verdict = decide(state, time.monotonic(), presents, paused,
                             watcher.count)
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
