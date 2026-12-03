#!/usr/bin/env python3
"""Check release prerequisites without building or launching the application."""

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def command(*args, env=None):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=60, env=env).strip()


def preflight(output, work):
    if sys.version_info < (3, 10):
        raise RuntimeError('expected Python >=3.10; observed ' + sys.version.split()[0])
    tools = ('flatpak', 'flatpak-builder', 'ostree', 'git', 'eu-strip', 'Xvfb', 'xauth', 'dbus-daemon',
             'dbus-monitor', 'gdbus', 'xwd', 'convert')
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        raise RuntimeError('expected release/QA tools; missing: ' + ', '.join(missing))
    for module in ('websocket', 'Xlib'):
        if importlib.util.find_spec(module) is None:
            raise RuntimeError('expected Python QA module; missing: ' + module)
    for tool, minimum in (('flatpak', (1, 12)), ('flatpak-builder', (1, 2))):
        version = command(tool, '--version')
        match = re.search(r'(\d+)\.(\d+)', version)
        if not match or tuple(map(int, match.groups())) < minimum:
            raise RuntimeError(f'expected {tool} >= {minimum[0]}.{minimum[1]}; observed {version}')
    if not Path('/run/dbus/system_bus_socket').is_socket():
        raise RuntimeError('expected a usable system D-Bus socket for Flatpak security checks')
    manifests = [json.loads(command('flatpak-builder', '--show-manifest', str(ROOT / name)))
                 for name in ('io.github.specarchitect.speckitten.yml', 'io.github.specarchitect.speckitten.vanilla.yml')]
    for manifest in manifests:
        expected = ('org.gnome.Sdk', '49', {'org.freedesktop.Sdk.Extension.node24',
                                          'org.freedesktop.Sdk.Extension.rust-stable'})
        observed = (manifest.get('sdk'), manifest.get('runtime-version'), set(manifest.get('sdk-extensions', [])))
        if observed != expected or manifest.get('runtime') != expected[0]:
            raise RuntimeError(f'expected SDK/toolchain {expected}; observed {observed}')
    for path in (output, work):
        if path.is_symlink() or path.resolve().is_relative_to(ROOT):
            raise RuntimeError('expected owned output/scratch outside the source checkout: ' + str(path))
        path.mkdir(parents=True, exist_ok=True)
        if path.stat().st_uid != os.getuid():
            raise RuntimeError('expected current-user ownership: ' + str(path))
        with tempfile.TemporaryDirectory(prefix='release-preflight-', dir=path):
            pass
    # This executes the actual SDK sandbox and mounted compilers, not the app.
    probe = 'set -eu; test "$(node --version | cut -d. -f1)" = v24; node --version; rustc --version; cargo --version'
    observed = command('flatpak', 'run', '--user', '--command=sh',
                       '--env=PATH=/usr/lib/sdk/node24/bin:/usr/lib/sdk/rust-stable/bin:/usr/bin:/bin',
                       'org.gnome.Sdk//49', '-ec', probe,
                       env={**os.environ, 'FLATPAK_ENABLE_SDK_EXT': 'node24,rust-stable'})
    print('Release preflight passed: ' + command('flatpak', '--version'))
    print(observed)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 3:
            raise RuntimeError('usage: release-preflight.py <output-directory> <scratch-directory>')
        preflight(*(Path(arg).absolute() for arg in sys.argv[1:]))
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as error:
        raise SystemExit('Release preflight failed: ' + str(error))
