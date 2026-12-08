#!/usr/bin/env python3
"""Credential-free smoke checks against an isolated, explicitly supplied bundle."""

from pathlib import Path
import configparser
import hashlib
import json
import os
import re
import secrets
import select
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request


APP = 'io.github.specarchitect.speckitten'
SERVICE = APP + '.SingleInstance'
SETTINGS = dict(search_shortcut='Ctrl+L', search_shortcut_enabled=False,
                launch_at_startup=False, settings_hotkey_enabled=False,
                filesystem_allowed_roots=[], filesystem_write_enabled=False, bash_enabled=False)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def login_ready(page):
    return (isinstance(page, dict) and page.get('url') == 'tauri://localhost/login.html'
            and page.get('title') == 'Sign in to specKitten' and page.get('ready') == 'complete'
            and page.get('sign_in_visible') is True and page.get('styles_loaded') is True)


def profile_paths_match(profile, appdata):
    return all(Path(profile[field]) in (appdata / field / APP, Path('/var') / field / APP)
               for field in ('config', 'data'))


def assert_isolated(run, token, env, work, runtime_base=None):
    assert run.resolve() == run and run.parent == work.resolve()
    assert run.name.startswith('flatpak-smoke-')
    assert run.stat().st_uid == os.getuid() and stat.S_IMODE(run.stat().st_mode) == 0o700
    assert (run / '.owner').read_text() == token
    for variable, relative in (('HOME', 'home'), ('XDG_DATA_HOME', 'data'),
            ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'),
            ('FLATPAK_USER_DIR', 'installation'), ('FLATPAK_SYSTEM_DIR', 'system'),
            ('FLATPAK_CONFIG_DIR', 'flatpak-config')):
        path = Path(env[variable])
        assert path == run / relative and path.resolve() == path, variable
        assert path.is_dir() and path.stat().st_uid == os.getuid(), variable
    runtime = Path(env['XDG_RUNTIME_DIR'])
    assert runtime.resolve() == runtime and (run / '.runtime-path').read_text() == str(runtime)
    assert runtime.name.startswith('lumo-') and runtime.parent == Path(runtime_base or tempfile.gettempdir()).resolve()
    assert runtime.stat().st_uid == os.getuid() and stat.S_IMODE(runtime.stat().st_mode) == 0o700
    assert (runtime / '.owner').read_text() == token
    assert env['DBUS_SESSION_BUS_ADDRESS'] == f'unix:path={runtime}/bus'
    assert env['DBUS_SYSTEM_BUS_ADDRESS'] == 'unix:path=/run/dbus/system_bus_socket'
    assert 'FLATPAK_SYSTEM_HELPER_ON_SESSION' not in env


def private_environment(run, token, runtime_base=None):
    env = {key: os.environ[key] for key in ('PATH', 'LANG', 'LC_ALL') if key in os.environ}
    for variable, relative in (('HOME', 'home'), ('XDG_DATA_HOME', 'data'),
            ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'),
            ('FLATPAK_USER_DIR', 'installation'), ('FLATPAK_SYSTEM_DIR', 'system'),
            ('FLATPAK_CONFIG_DIR', 'flatpak-config')):
        path = run / relative
        path.mkdir(mode=0o700)
        env[variable] = str(path)
    runtime = Path(tempfile.mkdtemp(prefix='lumo-', dir=runtime_base)).resolve()
    (runtime / '.owner').write_text(token)
    (run / '.runtime-path').write_text(str(runtime))
    (run / '.owner').write_text(token)
    env.update(XDG_RUNTIME_DIR=str(runtime), DBUS_SESSION_BUS_ADDRESS=f'unix:path={runtime}/bus',
               DBUS_SYSTEM_BUS_ADDRESS='unix:path=/run/dbus/system_bus_socket',
               GDK_BACKEND='x11', XDG_SESSION_TYPE='x11', XDG_DATA_DIRS='/usr/local/share:/usr/share')
    assert_isolated(run, token, env, run.parent, runtime_base)
    return env


def remove_owned_state(run, token, env, runtime_base=None):
    assert_isolated(run, token, env, run.parent, runtime_base)
    for target in (Path(env['XDG_RUNTIME_DIR']), run):
        for current, _, _ in os.walk(target, followlinks=False):
            path = Path(current)
            assert path.stat().st_uid == os.getuid() and not path.is_symlink()
            # Never chmod hardlinked runtime files from the shared cache.
            path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)
        shutil.rmtree(target)


def belongs_to(pid, leader):
    while pid > 1:
        if pid == leader:
            return True
        try:
            pid = int(re.search(r'^PPid:\s+(\d+)', Path(f'/proc/{pid}/status').read_text(), re.M)[1])
        except (FileNotFoundError, TypeError):
            return False
    return False


def inspector_owned(port, leader):
    inodes = {row.split()[9] for row in Path('/proc/net/tcp').read_text().splitlines()[1:]
              if int(row.split()[1].split(':')[1], 16) == port and row.split()[3] == '0A'}
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            for fd in (proc / 'fd').iterdir():
                if os.readlink(fd) in {f'socket:[{inode}]' for inode in inodes}:
                    assert belongs_to(int(proc.name), leader), 'inspector port belongs to another process'
                    return True
        except (FileNotFoundError, PermissionError):
            continue
    return False


def runtime_sources():
    result = []
    for ref in ('org.gnome.Sdk/x86_64/49', 'org.freedesktop.Platform.GL.default/x86_64/25.08',
                'org.freedesktop.Platform.GL.default/x86_64/25.08-extra'):
        for scope in ('--user', '--system'):
            info = subprocess.run(['flatpak', 'info', scope, '--show-location', ref], text=True, capture_output=True)
            if info.returncode == 0:
                location = Path(info.stdout.strip()).resolve()
                commit = subprocess.check_output(['flatpak', 'info', scope, '--show-commit', ref], text=True).strip()
                assert re.fullmatch('[0-9a-f]{64}', commit)
                result.append(dict(ref='runtime/' + ref, commit=commit, repo=str(location.parents[4] / 'repo')))
                break
        else:
            if ref.startswith('org.gnome.Sdk/'):
                raise RuntimeError('required cached SDK is unavailable')
    return result


def check_application(launch, spawn, wait_for, owner, app_log, handoff_log, report, port, bus):
    first = spawn(launch, 'app')
    wait_for(lambda: first.poll() is not None or owner(), 60, 'single-instance service was not registered')
    assert first.poll() is None, 'first application launch exited'
    first_owner = owner()
    wait_for(lambda: ' starting on ' in app_log.read_text(), 30, 'application startup was not logged')
    wait_for(lambda: first.poll() is not None or inspector_owned(port, first.pid), 60, 'private inspector did not start')
    assert first.poll() is None and 'panicked at' not in app_log.read_text(), 'application startup failed'
    spawn(['dbus-monitor', '--address', bus, '--monitor',
           "type='method_call',interface='org.SingleInstance.DBus',member='ExecuteCallback'"], 'forwarding')
    time.sleep(0.5)
    before = app_log.read_text().count('callback carried no state')
    uri = 'proton-lumo://qa-single-instance/ping?nonce=' + secrets.token_hex(16)
    second = spawn(launch + [uri], 'second')
    assert second.wait(timeout=20) == 0, 'second application launch failed'
    wait_for(lambda: app_log.read_text().count('callback carried no state') > before, 10, 'deep link not delivered')
    time.sleep(1)
    assert first.poll() is None and owner() == first_owner, 'singleton ownership changed'
    handoff = handoff_log.read_text()
    assert handoff.count(uri) == 1 and handoff.count('member=ExecuteCallback') == 1, 'forwarding was not exactly once'
    assert app_log.read_text().count('callback carried no state') == before + 1, 'deep link delivered more than once'
    assert 'panicked at' not in app_log.read_text(), 'application panicked'
    report.update(service=SERVICE, owner=first_owner, second_launch_exit=0,
                  forwarding_count=1, application_callback_count=1, synthetic_uri=uri, app_pid=first.pid)
    return first, first_owner, uri


def check_login(evaluate, wait_for, appdata):
    page = None
    def ready():
        nonlocal page
        page = evaluate('''(() => { const b = document.querySelector('#sign-in');
            return {url: location.href, title: document.title, ready: document.readyState,
                app_name: document.querySelector('.login-title')?.textContent?.trim(),
                sign_in_visible: !!b && b.getBoundingClientRect().width > 0 && b.getBoundingClientRect().height > 0,
                styles_loaded: [...document.styleSheets].some(s => s.href?.endsWith('/styles/login.css'))}; })()''')
        return login_ready(page)
    wait_for(ready, 90, 'bundled sign-in page did not become usable')
    assert page['app_name'] == 'specKitten'
    evaluate('''window.__qaProfile = null; Promise.all([
        window.__TAURI__.core.invoke('get_app_settings'), window.__TAURI__.path.appConfigDir(),
        window.__TAURI__.path.appDataDir(), window.__TAURI__.app.getName()
    ]).then(([settings, config, data, name]) => {window.__qaProfile = {settings, config, data, name};})
      .catch(error => {window.__qaProfile = {error: String(error)};}); true''')
    profile = None
    def profile_ready():
        nonlocal profile
        profile = evaluate('window.__qaProfile')
        return isinstance(profile, dict)
    wait_for(profile_ready, 10, 'application profile paths were not returned')
    assert 'error' not in profile and profile['name'] == 'specKitten', profile
    for name in ('search_shortcut_enabled', 'settings_hotkey_enabled', 'launch_at_startup'):
        assert profile['settings'][name] is False
    assert profile_paths_match(profile, appdata), profile
    return page, profile


def main(flavor, bundle, record_path, output, work):
    uid = os.geteuid()
    if uid == 0:
        raise SystemExit('Release smoke tests must run as a non-root user.')
    assert flavor in ('vanilla', 'extended')
    record = json.loads(record_path.read_text())
    assert record['flavor'] == flavor and Path(record['bundle']).name == bundle.name
    assert digest(bundle) == record['bundle_sha256']
    assert Path(str(bundle) + '.sha256').read_text() == record['bundle_sha256'] + '  ' + bundle.name + '\n'
    branch = {'vanilla': 'main', 'extended': 'extended'}[flavor]
    assert record['ref'] == f'app/{APP}/x86_64/{branch}'
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(16)
    run = Path(tempfile.mkdtemp(prefix=f'flatpak-smoke-{flavor}-', dir=work)).resolve()
    env = private_environment(run, token)
    processes, handles = [], []
    report = {key: record[key] for key in ('flavor', 'source_commit', 'source_tag', 'workflow_run_id',
                                          'ref', 'commit', 'bundle_sha256')}
    report.update(qa_uid=uid, passed=False, private_state_removed=False, cleanup_errors=[])
    pipe = connection = None
    def command(args, **kwargs):
        assert_isolated(run, token, env, work)
        return subprocess.check_output(args, cwd=run, env=env, stderr=subprocess.STDOUT, timeout=180, **kwargs)
    def spawn(args, name, **kwargs):
        assert_isolated(run, token, env, work)
        handle = (output / f'{flavor}-{name}.log').open('wb')
        handles.append(handle)
        process = subprocess.Popen(args, cwd=run, env=env, stdout=handle, stderr=subprocess.STDOUT,
                                   start_new_session=True, **kwargs)
        processes.append((process, args))
        return process
    def wait_for(predicate, seconds, message):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.25)
        raise RuntimeError(message)
    def owner():
        result = subprocess.run(['gdbus', 'call', '--address', env['DBUS_SESSION_BUS_ADDRESS'],
            '--dest', 'org.freedesktop.DBus', '--object-path', '/org/freedesktop/DBus',
            '--method', 'org.freedesktop.DBus.GetNameOwner', SERVICE], env=env, text=True, capture_output=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else None
    try:
        auth = run / 'Xauthority'
        cookie = secrets.token_hex(16)
        command(['xauth', '-f', str(auth), 'add', ':0', 'MIT-MAGIC-COOKIE-1', cookie])
        pipe, write_fd = os.pipe()
        display = spawn(['Xvfb', '-displayfd', str(write_fd), '-noreset', '-screen', '0', '1280x900x24',
                         '-nolisten', 'tcp', '-auth', str(auth)], 'display', pass_fds=(write_fd,))
        os.close(write_fd)
        assert select.select([pipe], [], [], 10)[0], 'private display did not start'
        number = os.read(pipe, 32).decode().strip()
        assert number.isdigit() and display.poll() is None
        command(['xauth', '-f', str(auth), 'add', ':' + number, 'MIT-MAGIC-COOKIE-1', cookie])
        env.update(DISPLAY=':' + number, XAUTHORITY=str(auth))
        from Xlib import display as xdisplay
        os.environ['XAUTHORITY'] = str(auth)
        connection = xdisplay.Display(env['DISPLAY'])
        busconfig = run / 'bus.conf'
        busconfig.write_text('<busconfig><type>session</type><listen>' + env['DBUS_SESSION_BUS_ADDRESS'] +
            '</listen><auth>EXTERNAL</auth><policy context="default"><allow send_destination="*" eavesdrop="true"/>'
            '<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>')
        bus = spawn(['dbus-daemon', '--nofork', '--config-file=' + str(busconfig)], 'bus')
        wait_for(lambda: (Path(env['XDG_RUNTIME_DIR']) / 'bus').exists() and bus.poll() is None, 10, 'private bus did not start')
        assert not owner(), 'fresh bus already has an application owner'
        sources = runtime_sources()
        report['runtime'] = {key: sources[0][key] for key in ('ref', 'commit')}
        mirror = run / 'runtime-repo'
        command(['ostree', f'--repo={mirror}', 'init', '--mode=bare-user-only'])
        for source in sources:
            command(['ostree', f'--repo={mirror}', 'pull-local', source['repo'], source['commit']])
            command(['ostree', f'--repo={mirror}', 'refs', f'--create={source["ref"]}', source['commit']])
        command(['ostree', f'--repo={mirror}', 'summary', '--update'])
        command(['flatpak', 'remote-add', '--user', '--no-gpg-verify', '--no-enumerate', 'qa-runtime-cache', mirror.as_uri()])
        for source in sources:
            command(['flatpak', 'install', '--user', '--assumeyes', '--noninteractive', '--no-deps', '--no-related',
                     'qa-runtime-cache', source['ref']])
        command(['flatpak', 'install', '--user', '--assumeyes', '--noninteractive', '--no-deps', '--no-related', str(bundle)])
        target = f'{APP}//{branch}'
        assert command(['flatpak', 'info', '--user', '--show-ref', target]).decode().strip() == record['ref']
        assert command(['flatpak', 'info', '--user', '--show-commit', target]).decode().strip() == record['commit']
        location = Path(command(['flatpak', 'info', '--user', '--show-location', target]).decode().strip()).resolve()
        assert location.is_relative_to(run / 'installation')
        assert digest(location / 'files/bin/lumo-desktop') == record['binary_sha256']
        metadata = configparser.ConfigParser()
        metadata.read(location / 'metadata')
        assert metadata['Application']['name'] == APP and metadata['Application']['runtime'] == 'org.gnome.Sdk/x86_64/49'
        appdata = run / 'home/.var/app' / APP
        config = appdata / 'config' / APP
        config.mkdir(parents=True)
        (appdata / 'data/home').mkdir(parents=True)
        (config / 'settings.json').write_text(json.dumps(SETTINGS))
        (config / '.qa-owner').write_text(token)
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        launch = ['flatpak', 'run', '--user', '--branch=' + branch, '--die-with-parent', '--no-documents-portal',
            '--no-a11y-bus', '--env=HOME=/var/data/home', '--env=XDG_CONFIG_HOME=/var/config',
            '--env=XDG_DATA_HOME=/var/data', '--env=XDG_CACHE_HOME=/var/cache', '--env=GDK_BACKEND=x11',
            '--env=LUMO_QA_GUEST=0', '--env=WEBKIT_INSPECTOR_HTTP_SERVER=127.0.0.1:' + str(port), APP]
        command(launch[:-1] + ['--command=sh', APP, '-ec',
            'test "$(cat /var/config/' + APP + '/.qa-owner)" = "$1"; test "$HOME" = /var/data/home; '
            'test "$(id -u)" = "$2"',
            'profile-isolation-probe', token, str(uid)])
        first, _, _ = check_application(launch, spawn, wait_for, owner, output / f'{flavor}-app.log',
                                       output / f'{flavor}-forwarding.log', report, port, env['DBUS_SESSION_BUS_ADDRESS'])
        os.environ['LUMO_INSP_PORT'] = str(port)
        def evaluate(expression):
            assert inspector_owned(port, first.pid)
            probe = Insp()
            try:
                return probe.eval(expression)
            finally:
                probe.ws.close()
        report['page'], report['application_profile'] = check_login(evaluate, wait_for, appdata)
        capture = command(['xwd', '-root', '-silent'])
        command(['convert', 'xwd:-', str(output / f'{flavor}-startup.png')], input=capture)
        report['passed'] = True
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception as error:
                report['cleanup_errors'].append('display connection: ' + str(error))
        for process, args in reversed(processes):
            if process.poll() is not None:
                continue
            try:
                proc = Path(f'/proc/{process.pid}')
                assert proc.stat().st_uid == os.getuid() and os.getpgid(process.pid) == process.pid
                cmdline = (proc / 'cmdline').read_bytes().replace(b'\0', b' ').decode()
                assert any(word in cmdline for word in (Path(args[0]).name, 'bwrap', 'lumo-desktop'))
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            except Exception as error:
                report['cleanup_errors'].append(str(error))
        if pipe is not None:
            os.close(pipe)
        for handle in handles:
            handle.close()
        if not report['cleanup_errors']:
            try:
                remove_owned_state(run, token, env)
                report['private_state_removed'] = True
            except Exception as error:
                report['cleanup_errors'].append(str(error))
        report['passed'] = report['passed'] and not report['cleanup_errors']
        (output / f'sandbox-{flavor}.json').write_text(json.dumps(report, indent=2) + '\n')
        assert not report['cleanup_errors'], report['cleanup_errors']
    print(flavor + ': isolated startup, signed-out UI, exactly-once forwarding and cleanup passed')


def page_target():
    html = urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get("LUMO_INSP_PORT", "9333")}/', timeout=3).read().decode()
    paths = re.findall(r'/socket/\d+/\d+/WebPage', html)
    return paths[0].split('/')[-2] if paths else None


def page_paths():
    html = urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get("LUMO_INSP_PORT", "9333")}/', timeout=3).read().decode()
    return sorted(set(re.findall(r'/socket/\d+/\d+/WebPage', html)))


class Insp:
    def __init__(self, want=None, path='/socket/1/1/WebPage'):
        import websocket
        assert re.fullmatch(r'/socket/\d+/\d+/WebPage', path), 'invalid inspector page path'
        self.path = path
        self.tid = None
        # WebKit may omit the first target event; the existing probe reconnects once.
        for _ in range(2):
            self.ws = websocket.create_connection(f'ws://127.0.0.1:{os.environ.get("LUMO_INSP_PORT", "9333")}{path}', timeout=5)
            for raw in self.pump(1.5):
                info = json.loads(raw).get('params', {}).get('targetInfo', {})
                if info.get('type') == 'page' and (not want or want in info.get('url', '') + info.get('title', '')):
                    self.tid = info['targetId']
            if self.tid:
                return
            self.ws.close()
        raise RuntimeError('no page target')

    def pump(self, seconds):
        import websocket
        deadline, messages = time.monotonic() + seconds, []
        self.ws.settimeout(0.5)
        while time.monotonic() < deadline:
            try:
                messages.append(self.ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
            except websocket.WebSocketException:
                break
        return messages

    def eval(self, expression):
        inner = dict(id=99, method='Runtime.evaluate', params=dict(expression=expression, returnByValue=True, awaitPromise=True))
        self.ws.send(json.dumps(dict(id=2, method='Target.sendMessageToTarget', params=dict(targetId=self.tid, message=json.dumps(inner)))))
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            for raw in self.pump(0.5):
                message = json.loads(raw)
                if message.get('method') == 'Target.dispatchMessageFromTarget':
                    result = json.loads(message['params']['message'])
                    if result.get('id') == 99:
                        if result.get('error') or result.get('result', {}).get('wasThrown'):
                            raise RuntimeError(str(result))
                        return result.get('result', {}).get('result', {}).get('value')
        raise RuntimeError('inspector evaluation timed out')


if __name__ == '__main__':
    if len(sys.argv) != 6:
        raise SystemExit('usage: release-smoke.py <flavor> <bundle> <build-record> <output> <scratch>')
    main(sys.argv[1], *(Path(arg).resolve() for arg in sys.argv[2:]))
