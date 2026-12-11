#!/usr/bin/env python3
"""Check release prerequisites without building or launching the application."""

import importlib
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
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=60, env=env,
                                   stderr=subprocess.STDOUT).strip()


def preflight(output, work):
    failures, blocked, versions = [], [], {}

    def probe(label, *args, env=None):
        try:
            return command(*args, env=env)
        except (OSError, subprocess.SubprocessError) as error:
            detail = getattr(error, 'output', None) or str(error)
            if isinstance(detail, bytes):
                detail = detail.decode(errors='replace')
            failures.append(label + ': ' + detail.strip()[-2000:])
            return None

    if sys.version_info < (3, 10):
        failures.append('expected Python >=3.10; observed ' + sys.version.split()[0])
    tools = ('flatpak', 'flatpak-builder', 'ostree', 'appstreamcli', 'debugedit', 'eu-strip',
             'git', 'patch', 'tar', 'gzip', 'bash', 'awk', 'cat', 'cmp', 'cut', 'date', 'env',
             'find', 'grep', 'head', 'install', 'mkdir', 'mktemp', 'python3', 'realpath', 'rm',
             'sha256sum', 'stat', 'tail', 'Xvfb', 'xauth', 'dbus-daemon', 'dbus-run-session',
             'dbus-monitor', 'gdbus', 'xwd', 'convert')
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        tools += ('gh',)
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        failures.append('expected release/QA tools; missing: ' + ', '.join(missing))
    for module in ('websocket', 'Xlib.display'):
        try:
            importlib.import_module(module)
        except Exception as error:
            failures.append(f'Python QA import {module}: {error}')
    for tool, minimum in (('flatpak', (1, 12, 4)), ('flatpak-builder', (1, 4, 0)),
                          ('appstreamcli', (0, 15, 0))):
        versions[tool] = False
        if tool in missing:
            blocked.append(tool + ' version: executable missing')
            continue
        version = probe(tool + ' version', tool, '--version')
        if version is not None:
            match = re.search(r'(\d+)\.(\d+)\.(\d+)', version)
            versions[tool] = bool(match and tuple(map(int, match.groups())) >= minimum)
            if not versions[tool]:
                failures.append(f'expected {tool} >= {".".join(map(str, minimum))}; observed {version}')
            else:
                print(version)
    if versions['appstreamcli']:
        probe('AppStream compose interface', 'appstreamcli', 'compose', '--help')
    else:
        blocked.append('AppStream compose interface: compatible appstreamcli unavailable')
    bus_ok = False
    if not Path('/run/dbus/system_bus_socket').is_socket():
        failures.append('expected system D-Bus socket /run/dbus/system_bus_socket')
        blocked.append('system D-Bus round-trip: socket unavailable')
    elif 'gdbus' in missing:
        blocked.append('system D-Bus round-trip: gdbus missing')
    else:
        bus_ok = probe('system D-Bus round-trip', 'gdbus', 'call', '--address',
                       'unix:path=/run/dbus/system_bus_socket', '--dest', 'org.freedesktop.DBus',
                       '--object-path', '/org/freedesktop/DBus',
                       '--method', 'org.freedesktop.DBus.GetId') is not None
    manifests_ok = versions['flatpak-builder']
    if manifests_ok:
        for name in ('io.github.specarchitect.speckitten.yml', 'io.github.specarchitect.speckitten.vanilla.yml'):
            text = probe(name + ' inspection', 'flatpak-builder', '--show-manifest', str(ROOT / name))
            if text is None:
                manifests_ok = False
                continue
            try:
                manifest = json.loads(text)
                if not isinstance(manifest, dict):
                    raise ValueError('expected a manifest object')
                expected = ('org.gnome.Sdk', '51', {'org.freedesktop.Sdk.Extension.node24',
                                                  'org.freedesktop.Sdk.Extension.rust-stable'})
                observed = (manifest.get('sdk'), manifest.get('runtime-version'), set(manifest.get('sdk-extensions', [])))
                if observed != expected or manifest.get('runtime') != expected[0]:
                    raise ValueError(f'expected SDK/toolchain {expected}; observed {observed}')
            except (ValueError, TypeError) as error:
                failures.append(name + ': ' + str(error))
                manifests_ok = False
    else:
        blocked.append('manifest inspection: compatible flatpak-builder unavailable')
    paths_ok = True
    for path in (output, work):
        try:
            resolved = path.resolve()
            if path.is_symlink() or resolved == ROOT or ROOT in resolved.parents:
                raise RuntimeError('expected owned output/scratch outside the source checkout: ' + str(path))
            path.mkdir(parents=True, exist_ok=True)
            if path.stat().st_uid != os.getuid():
                raise RuntimeError('expected current-user ownership: ' + str(path))
            with tempfile.TemporaryDirectory(prefix='release-preflight-', dir=path):
                pass
        except (RuntimeError, OSError) as error:
            failures.append(str(error))
            paths_ok = False
    # Execute only a prerequisite probe in the actual x86_64 SDK, never the app.
    if versions['flatpak'] and manifests_ok and bus_ok and paths_ok:
        sdk_probe = '''failed=0
for tool in sh cat node npm rustc cargo cc make autoreconf automake libtoolize pkg-config python3 git patch tar gzip; do
  if ! command -v "$tool" >/dev/null; then echo "missing SDK tool: $tool"; failed=1; fi
done
if command -v node >/dev/null; then
  version=$(node --version)
  case "$version" in v24.*) echo "$version";; *) echo "expected Node 24; observed $version"; failed=1;; esac
fi
for tool in npm cargo; do
  if command -v "$tool" >/dev/null; then "$tool" --version || failed=1; fi
done
if command -v pkg-config >/dev/null; then
  if ! pkg-config --modversion webkit2gtk-4.1; then
    echo "expected WebKitGTK 4.1 development ABI (webkit2gtk-4.1)"; failed=1
  fi
fi
if command -v python3 >/dev/null; then
  python3 - <<'PY' || failed=1
import ctypes
import re
import shutil
import subprocess
import sys

failures = []
if shutil.which('rustc'):
    try:
        version = subprocess.check_output(['rustc', '--version'], text=True, timeout=30,
                                          stderr=subprocess.STDOUT).strip()
        print(version)
        match = re.match(r'^rustc (\\d+)\\.(\\d+)\\.(\\d+)(?:\\s|$)', version)
        if not match or tuple(map(int, match.groups())) < (1, 95, 0):
            raise ValueError('expected Rust >=1.95.0 for oo7 0.7.3; observed ' + version)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        failures.append('Rust compiler: ' + str(error))
try:
    webkit = ctypes.CDLL('libwebkit2gtk-4.1.so.0')
    webkit.webkit_get_major_version.argtypes = []
    webkit.webkit_get_major_version.restype = ctypes.c_uint
    print('WebKitGTK 4.1 ABI loaded; major version ' + str(webkit.webkit_get_major_version()))
except (OSError, AttributeError) as error:
    failures.append('WebKitGTK 4.1 runtime ABI: ' + str(error))
for failure in failures:
    print(failure)
sys.exit(bool(failures))
PY
fi
exit "$failed"'''
        observed = probe('SDK toolchain/sandbox', 'flatpak', 'run', '--user', '--arch=x86_64', '--command=sh',
                         '--env=PATH=/usr/lib/sdk/node24/bin:/usr/lib/sdk/rust-stable/bin:/usr/bin:/bin',
                         'org.gnome.Sdk//51', '-c', sdk_probe,
                         env={**os.environ, 'FLATPAK_ENABLE_SDK_EXT': 'node24,rust-stable'})
        if observed is not None:
            print(observed)
    else:
        blocked.append('SDK toolchain/sandbox: Flatpak, manifest, system bus or owned paths failed')
    if blocked:
        print('Blocked probes:\n- ' + '\n- '.join(blocked))
    if failures:
        raise RuntimeError('prerequisite failures:\n- ' + '\n- '.join(failures))
    print('Release preflight passed')


if __name__ == '__main__':
    try:
        if len(sys.argv) != 3:
            raise RuntimeError('usage: release-preflight.py <output-directory> <scratch-directory>')
        preflight(*(Path(arg).absolute() for arg in sys.argv[1:]))
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as error:
        raise SystemExit('Release preflight failed: ' + str(error))
