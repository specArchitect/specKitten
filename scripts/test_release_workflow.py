#!/usr/bin/env python3
"""Offline workflow, prerequisite and smoke-safety regressions; no app/network calls."""

from pathlib import Path
import importlib
import io
import hashlib
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from urllib import request
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = runpy.run_path(str(ROOT / 'scripts/release-preflight.py'))
SMOKE = runpy.run_path(str(ROOT / 'scripts/release-smoke.py'))
DEPENDENCIES = runpy.run_path(str(ROOT / 'scripts/release-dependencies.py'))


class WorkflowTests(unittest.TestCase):
    def test_single_workflow_and_dependency_chain(self):
        files = list((ROOT / '.github/workflows').glob('*.yml'))
        self.assertEqual([path.name for path in files], ['release-validated.yml'])
        text = files[0].read_text()
        self.assertEqual(re.findall(r'^  (\w+):\n', text[text.index('jobs:\n'):], re.M), ['test', 'build', 'publish'])
        self.assertIn('needs: test', text)
        self.assertIn('needs: [test, build]', text)
        self.assertNotRegex(text, r'pull_request|workflow_run|schedule:|ubuntu-latest|self-hosted')
        self.assertIn(r'\+upstream.', text)
        self.assertIn('cancel-in-progress: false', text)
        self.assertEqual(text.count('contents: write'), 1)
        self.assertGreater(text.index('contents: write'), text.index('  publish:'))
        self.assertEqual(text.count('ref: ${{ github.sha }}'), 3)
        self.assertEqual(text.count('container: debian:13'), 2)
        self.assertEqual(text.count('image: debian:13'), 1)
        self.assertEqual(text.count('options: --privileged'), 1)
        self.assertIn('options: --privileged --init\n', text)
        test, rest = text.split('  test:\n', 1)[1].split('  build:\n', 1)
        build, publish = rest.split('  publish:\n', 1)
        self.assertNotIn('--privileged', test + publish)
        self.assertIn('options: --privileged --init', build)
        self.assertEqual(text.count('shell: bash'), 3)
        self.assertEqual(text.count('test "$ID:$VERSION_ID" = debian:13'), 3)
        self.assertEqual(text.count('git config --global --add safe.directory "$GITHUB_WORKSPACE"'), 3)
        self.assertNotIn("safe.directory '*'", text)
        for job in (test, build, publish):
            self.assertLess(job.index('Prepare Debian job tools'), job.index('actions/checkout@'))
        # runner is available in steps, not in job-level env expressions.
        for job_env in re.findall(r'(?m)^    env:\n((?:      [^\n]*\n)+)', text):
            self.assertNotIn('runner.', job_env)
        self.assertIn('>> "$GITHUB_ENV"', text)
        for pin in re.findall(r'uses: \S+@([^\s]+)', text):
            self.assertRegex(pin, r'^[0-9a-f]{40}$')

    def test_preflight_once_and_publish_never_rebuilds(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text()
        setup = text.split('- name: Install build and isolated QA prerequisites\n', 1)[1].split('- name: Preflight, build and test each flavor once\n', 1)[0]
        self.assertNotIn('ppa:', setup)
        self.assertNotIn('add-apt-repository', setup)
        self.assertIn('appstream appstream-compose', setup)
        self.assertIn('binutils elfutils git patch', setup)
        self.assertEqual(setup.count('python3 scripts/release-dependencies.py'), 1)
        self.assertNotIn('sudo apt-get install', setup)
        self.assertIn('unshare --user --map-root-user true', setup)
        self.assertIn('dbus-daemon --system --fork --nopidfile', setup)
        self.assertIn('dbus dbus-x11', setup)
        self.assertLess(setup.index('install -d -m 700'), setup.index('python3 scripts/release-dependencies.py'))
        self.assertEqual(text.count('scripts/release-preflight.py'), 1)
        self.assertLess(text.index('scripts/release-preflight.py'), text.index('for flavor in vanilla extended'))
        self.assertEqual(text.count('bash scripts/release-build.sh'), 1)
        self.assertEqual(text.count('python3 scripts/release-smoke.py'), 1)
        publish = text.split('  publish:\n', 1)[1]
        self.assertNotRegex(publish, r'flatpak-builder|release-build|release-smoke')
        self.assertEqual(publish.count('apt-get install'), 1)
        self.assertIn('release-${{ github.run_id }}', publish)
        self.assertIn('release-publish.py publish', publish)
        self.assertIn('path: ${{ env.RELEASE_OUTPUT }}', publish)
        self.assertNotIn('${{ runner.temp }}', text)
        self.assertIn('publish "$RELEASE_OUTPUT"', publish)

    def test_hosted_test_job_runs_one_unit_and_full_publication_suite(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text().split('  build:\n', 1)[0]
        selected = re.findall(r'            (test_release_\S+)', text)
        self.assertEqual(selected, [
            'test_release_metadata.ReleaseMetadataTests.test_versions_and_tag_are_derived',
            'test_release_publish'])
        self.assertNotIn('unittest discover', text)

    def test_independent_test_steps_do_not_hide_a_failed_job(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text().split('  build:\n', 1)[0]
        self.assertIn('id: checkout', text)
        unit, fixtures = text.split('- name: Metadata unit check\n', 1)[1].split('- name: Publication fixtures\n', 1)
        fixtures, source = fixtures.split('- name: Validate release source and metadata\n', 1)
        self.assertNotIn('if:', unit)
        independent = "!cancelled() && steps.checkout.outcome == 'success'"
        for step in (fixtures, source):
            self.assertIn(independent, step)
        self.assertIn("steps.checkout_trust.outcome == 'success'", source)
        self.assertIn('test_release_publish', fixtures)
        self.assertNotIn('continue-on-error', text)
        self.assertNotRegex(text, r'\|\|\s*true')

    def test_manual_main_run_cannot_validate_release_build_or_publish(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text()
        self.assertRegex(text, r'\non:\n  push:\n    tags: [^\n]+\n  workflow_dispatch:\n\npermissions:')
        self.assertEqual(text.split('permissions:', 1)[1].split('concurrency:', 1)[0].strip(), 'contents: read')
        test, rest = text.split('  test:\n', 1)[1].split('  build:\n', 1)
        build, publish = rest.split('  publish:\n', 1)
        release_guard = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/') && github.event.deleted == false"
        self.assertIn("(github.event_name == 'push' && startsWith(github.ref, 'refs/tags/') && github.event.deleted == false) ||", test)
        self.assertIn("(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main')", test)
        source_check = test.split('- name: Validate release source and metadata\n', 1)[1]
        self.assertIn(release_guard, source_check)
        for release_only in (build, publish):
            self.assertIn('if: ' + release_guard, release_only)
        self.assertEqual(text.count('if: ' + release_guard), 2)
        self.assertNotRegex(test, r'contents: write|release-build|release-smoke|flatpak-builder')
        readme = (ROOT / 'README.md').read_text()
        self.assertIn('&event=push', readme)
        self.assertIn('does not supply the release badge', readme)

    def test_shell_syntax(self):
        subprocess.run(['bash', '-n', str(ROOT / 'scripts/release-build.sh')], check=True)
        text = (ROOT / '.github/workflows/release-validated.yml').read_text()
        for script in re.findall(r'(?m)^        run: \|\n((?:          [^\n]*\n|\n)+)', text):
            script = '\n'.join(line[10:] for line in script.splitlines())
            subprocess.run(['bash', '-n'], input=script, text=True, check=True)

    def test_container_git_trust_is_required_and_limited_to_exact_checkout(self):
        with tempfile.TemporaryDirectory(prefix='container-git-trust-') as temporary:
            work = Path(temporary)
            home, checkout, foreign = (work / name for name in ('home', 'checkout', 'foreign'))
            for path in (home, checkout, foreign):
                path.mkdir()
            env = {**os.environ, 'HOME': str(home), 'XDG_CONFIG_HOME': str(home / 'config'),
                   'GIT_CONFIG_GLOBAL': str(home / '.gitconfig'), 'GIT_CONFIG_NOSYSTEM': '1',
                   'GIT_TEST_ASSUME_DIFFERENT_OWNER': '1'}
            for path in (checkout, foreign):
                subprocess.run(['git', 'init', '--quiet', str(path)], env=env, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            rejected = subprocess.run(['git', '-C', str(checkout), 'rev-parse', '--show-toplevel'],
                                      env=env, text=True, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn('detected dubious ownership', rejected.stderr)
            subprocess.run(['git', 'config', '--global', '--add', 'safe.directory', str(checkout)],
                           env=env, check=True)
            accepted = subprocess.check_output(['git', '-C', str(checkout), 'rev-parse', '--show-toplevel'],
                                               env=env, text=True).strip()
            self.assertEqual(accepted, str(checkout))
            rejected = subprocess.run(['git', '-C', str(foreign), 'rev-parse', '--show-toplevel'],
                                      env=env, text=True, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn('detected dubious ownership', rejected.stderr)


class PreflightTests(unittest.TestCase):
    def test_command_keeps_builder_state_in_source_checkout(self):
        with mock.patch.object(subprocess, 'check_output', return_value='ok\n') as call:
            self.assertEqual(PREFLIGHT['command']('flatpak-builder', '--version'), 'ok')
            self.assertEqual(call.call_args.kwargs['cwd'], ROOT)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='release-preflight-test-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.manifest = dict(sdk='org.gnome.Sdk', runtime='org.gnome.Sdk', **{'runtime-version': '51',
            'sdk-extensions': ['org.freedesktop.Sdk.Extension.node24', 'org.freedesktop.Sdk.Extension.rust-stable']})
        self.calls = []
        self.output = io.StringIO()
        self.imports = []

    def command(self, *args, **kwargs):
        self.calls.append(args)
        if '--show-manifest' in args:
            return json.dumps(self.manifest)
        if args == ('flatpak', '--version'):
            return 'Flatpak 1.16.6'
        if args == ('flatpak-builder', '--version'):
            return 'flatpak-builder 1.4.4'
        if args == ('appstreamcli', '--version'):
            return 'AppStream version: 1.0.5'
        if args == ('appstreamcli', 'compose', '--help'):
            return 'AppStream compose options'
        if args[:2] == ('gdbus', 'call'):
            self.assertIn('unix:path=/run/dbus/system_bus_socket', args)
            self.assertEqual(args[-2:], ('--method', 'org.freedesktop.DBus.GetId'))
            return "('system-bus-id',)"
        if args[:2] == ('flatpak', 'run'):
            self.assertEqual(kwargs['env']['FLATPAK_ENABLE_SDK_EXT'], 'node24,rust-stable')
            self.assertIn('--arch=x86_64', args)
            self.assertIn('org.gnome.Sdk//51', args)
            self.assertIn('--command=sh', args)
            self.assertIn('cat node npm rustc cargo', args[-1])
            self.assertIn('pkg-config --modversion webkit2gtk-4.1', args[-1])
            self.assertIn("ctypes.CDLL('libwebkit2gtk-4.1.so.0')", args[-1])
            self.assertIn('expected Rust >=1.95.0 for oo7 0.7.3', args[-1])
            return 'v24.22.3\nrustc 1.98.0 (fixture)\ncargo 1.98.0\n2.54.4\nWebKitGTK 4.1 ABI loaded; major version 2'
        self.fail('unexpected preflight command ' + repr(args))

    def run_preflight(self, **overrides):
        check = PREFLIGHT['preflight']
        def import_module(name):
            self.imports.append(name)
            if 'import_module' in overrides:
                return overrides['import_module'](name)
            return object()
        with mock.patch.dict(check.__globals__, {'command': overrides.get('command', self.command)}), \
              mock.patch.object(shutil, 'which', side_effect=overrides.get('which', lambda tool: '/usr/bin/' + tool)), \
              mock.patch.object(importlib, 'import_module', side_effect=import_module), \
              mock.patch.object(Path, 'is_socket', return_value=overrides.get('socket', True)), \
              mock.patch.object(sys, 'stdout', self.output):
            check(overrides.get('output', self.work / 'output'), overrides.get('scratch', self.work / 'scratch'))

    def test_supported_preflight_runs_no_compilation_or_application_test(self):
        self.run_preflight()
        self.assertEqual(sum(call[:2] == ('flatpak', 'run') for call in self.calls), 1)
        self.assertFalse(any('build-dir' in call or 'lumo-desktop' in call for call in self.calls))
        self.assertIn(('appstreamcli', 'compose', '--help'), self.calls)
        self.assertEqual(self.imports, ['websocket', 'Xlib.display'])
        self.assertEqual(list((self.work / 'scratch').iterdir()), [])

    def test_missing_qa_tools_do_not_stop_independent_sdk_probe(self):
        with self.assertRaises(RuntimeError) as caught:
            self.run_preflight(which=lambda name: None if name in ('Xvfb', 'eu-strip') else name)
        self.assertIn('eu-strip', str(caught.exception))
        self.assertIn('Xvfb', str(caught.exception))
        self.assertEqual(sum(call[:2] == ('flatpak', 'run') for call in self.calls), 1)

    def test_incompatible_manifests_are_collected_and_block_sdk_probe(self):
        self.manifest['runtime-version'] = '49'
        with self.assertRaisesRegex(RuntimeError, 'expected SDK/toolchain'):
            self.run_preflight()
        self.assertEqual(sum('--show-manifest' in call for call in self.calls), 2)
        self.assertFalse(any(call[:2] == ('flatpak', 'run') for call in self.calls))
        self.assertIn('Blocked probes:', self.output.getvalue())

    def test_old_flatpak_and_failed_sandbox_are_not_success(self):
        def old(*args, **kwargs):
            return 'Flatpak 1.10.0' if args == ('flatpak', '--version') else self.command(*args, **kwargs)
        with self.assertRaisesRegex(RuntimeError, 'expected flatpak >= 1.12.4'):
            self.run_preflight(command=old)
        self.assertFalse(any(call[:2] == ('flatpak', 'run') for call in self.calls))
        def failed(*args, **kwargs):
            if args[:2] == ('flatpak', 'run'):
                raise subprocess.CalledProcessError(1, args, output=(
                    'Rust compiler: expected Rust >=1.95.0 for oo7 0.7.3; observed rustc 1.94.0\n'
                    'WebKitGTK 4.1 runtime ABI: libwebkit2gtk-4.1.so.0: cannot open shared object file'))
            return self.command(*args, **kwargs)
        with self.assertRaisesRegex(RuntimeError, 'SDK toolchain/sandbox') as caught:
            self.run_preflight(command=failed)
        self.assertIn('expected Rust >=1.95.0 for oo7 0.7.3', str(caught.exception))
        self.assertIn('WebKitGTK 4.1 runtime ABI: libwebkit2gtk-4.1.so.0', str(caught.exception))

    def test_all_safe_failures_are_reported_and_dependents_are_blocked(self):
        def old_builder(*args, **kwargs):
            return 'flatpak-builder 1.2.2' if args == ('flatpak-builder', '--version') else self.command(*args, **kwargs)
        def broken_import(name):
            raise ImportError('broken ' + name)
        with self.assertRaises(RuntimeError) as caught:
            self.run_preflight(command=old_builder, import_module=broken_import, socket=False,
                               which=lambda name: None if name in ('flatpak', 'eu-strip') else name,
                               output=ROOT / 'invalid-preflight-output', scratch=ROOT / 'invalid-preflight-work')
        message = str(caught.exception)
        for expected in ('flatpak', 'eu-strip', 'websocket', 'Xlib.display', 'flatpak-builder >= 1.4.0',
                         'system D-Bus socket', 'invalid-preflight-output', 'invalid-preflight-work'):
            self.assertIn(expected, message)
        self.assertEqual(self.imports, ['websocket', 'Xlib.display'])
        self.assertIn(('appstreamcli', 'compose', '--help'), self.calls)
        self.assertFalse(any('--show-manifest' in call or call[:2] == ('flatpak', 'run') for call in self.calls))
        self.assertIn('manifest inspection: compatible flatpak-builder unavailable', self.output.getvalue())
        self.assertIn('SDK toolchain/sandbox:', self.output.getvalue())
        self.assertFalse((ROOT / 'invalid-preflight-output').exists())
        self.assertFalse((ROOT / 'invalid-preflight-work').exists())

    def test_composer_and_import_failures_are_collected_without_skipping_sdk(self):
        def failed_compose(*args, **kwargs):
            if args == ('appstreamcli', 'compose', '--help'):
                raise subprocess.CalledProcessError(1, args, output='compose interface unavailable')
            return self.command(*args, **kwargs)
        def broken_import(name):
            if name == 'Xlib.display':
                raise RuntimeError('display import failed')
            return object()
        with self.assertRaises(RuntimeError) as caught:
            self.run_preflight(command=failed_compose, import_module=broken_import)
        self.assertIn('compose interface unavailable', str(caught.exception))
        self.assertIn('display import failed', str(caught.exception))
        self.assertEqual(sum(call[:2] == ('flatpak', 'run') for call in self.calls), 1)

    def test_failed_system_bus_probe_blocks_sdk_but_not_other_checks(self):
        def failed_bus(*args, **kwargs):
            if args[:2] == ('gdbus', 'call'):
                raise subprocess.CalledProcessError(1, args, output='system bus unavailable')
            return self.command(*args, **kwargs)
        with self.assertRaisesRegex(RuntimeError, 'system bus unavailable'):
            self.run_preflight(command=failed_bus)
        self.assertEqual(sum('--show-manifest' in call for call in self.calls), 2)
        self.assertFalse(any(call[:2] == ('flatpak', 'run') for call in self.calls))
        self.assertIn('SDK toolchain/sandbox:', self.output.getvalue())


class DependencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='release-source-test-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.content = b'exact package selected by authenticated APT'
        self.name = 'example_1.2-1~22.04.1_amd64.deb'
        self.uri = 'https://ppa.launchpadcontent.net/example/tools/ubuntu/pool/main/e/example/' + self.name
        self.line = f"'{self.uri}' {self.name} {len(self.content)} SHA256:{hashlib.sha256(self.content).hexdigest()}\n"
        self.item = DEPENDENCIES['manifest'](self.line)[self.uri]
        self.indexes = 'Trusted: yes\nRepo-URI: https://ppa.launchpadcontent.net/example/tools/ubuntu/\nCodename: jammy\nArchitecture: amd64\n'
        self.item['source'] = DEPENDENCIES['source'](self.item, self.indexes)
        self.api = 'https://api.launchpad.net/devel/~example/+archive/ubuntu/tools'
        self.entry = dict(binary_package_name='example', binary_package_version='1.2-1~22.04.1',
                          distro_arch_series_link='https://api.launchpad.net/devel/ubuntu/jammy/amd64',
                          archive_link=self.api, self_link=self.api + '/+binarypub/123', status='Published')

    def response(self, url):
        if url.startswith(self.api + '?'):
            self.assertIn('version=1.2-1~22.04.1', url)
            self.assertIn('binary_name=example', url)
            self.assertNotIn('status=', url)
            return io.BytesIO(json.dumps({'entries': [self.entry]}).encode())
        if url == self.api + '/+binarypub/123?ws.op=binaryFileUrls&include_meta=true':
            return io.BytesIO(json.dumps([{'url': 'https://launchpad.net/~example/+archive/ubuntu/tools/+files/' + self.name,
                                          'size': self.item['size'], 'sha256': self.item['sha256']}]).encode())
        self.assertEqual(url, 'https://launchpad.net/~example/+archive/ubuntu/tools/+files/' + self.name)
        return io.BytesIO(self.content)

    def test_strong_frozen_manifest_rejects_weak_hash_paths_and_duplicates(self):
        self.assertEqual(self.item['sha256'], hashlib.sha256(self.content).hexdigest())
        for line in (self.line.replace('SHA256:', 'MD5Sum:'), self.line.replace(self.name + ' ', '../bad.deb '),
                     self.line + self.line, self.line.replace(str(len(self.content)) + ' SHA256:', '0 SHA256:')):
            with self.subTest(line=line), self.assertRaises(ValueError):
                DEPENDENCIES['manifest'](line)

    def test_primary_success_does_not_call_alternate_sources(self):
        install = DEPENDENCIES['install']
        results = [subprocess.CompletedProcess([], 0, self.line), subprocess.CompletedProcess([], 0, 'installed')]
        with mock.patch.dict(install.__globals__, {'apt': mock.Mock(side_effect=results),
                                                  'recover': mock.Mock(side_effect=AssertionError('unexpected fallback'))}):
            install(['example'], self.work)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_hosted_cli_runs_complete_fallback_without_shadowing_source_lookup(self):
        installs = []
        def run(args, **kwargs):
            if '--print-uris' in args:
                return subprocess.CompletedProcess(args, 0, self.line)
            if args[:2] == ['sudo', 'install']:
                self.assertEqual(Path(args[-2]).read_bytes(), self.content)
                return subprocess.CompletedProcess(args, 0, '')
            installs.append(args)
            return subprocess.CompletedProcess(args, 100 if len(installs) == 1 else 0,
                'E: Failed to fetch ' + self.uri + ' 503\n' if len(installs) == 1 else 'installed\n')
        opener = mock.Mock()
        opener.open.side_effect = lambda url, timeout: self.response(url)
        with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': 'true', 'RUNNER_TEMP': str(self.work), 'RELEASE_WORK': str(self.work)}), \
                mock.patch.object(sys, 'argv', ['release-dependencies.py', 'example']), \
                mock.patch.object(subprocess, 'run', side_effect=run), \
                mock.patch.object(subprocess, 'check_output', return_value=self.indexes), \
                mock.patch.object(request, 'build_opener', return_value=opener), \
                mock.patch.object(sys, 'stdout', io.StringIO()):
            runpy.run_path(str(ROOT / 'scripts/release-dependencies.py'), run_name='__main__')
        self.assertEqual(len(installs), 2)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_authenticated_index_boundaries_and_normal_apt_trust_are_preserved(self):
        for text in (self.indexes.replace('Trusted: yes', 'Trusted: no'),
                     self.indexes.replace('/tools/ubuntu/', '/tools/ubuntu-other/'), ''):
            with self.subTest(text=text), self.assertRaises(ValueError):
                DEPENDENCIES['source'](self.item, text)
        indexes = self.indexes + '\n' + self.indexes.replace('Architecture: amd64', 'Architecture: i386')
        item = {**self.item, 'name': self.name.replace('_amd64.deb', '_i386.deb')}
        self.assertEqual(DEPENDENCIES['source'](item, indexes)['Architecture'], 'i386')
        item['name'] = self.name.replace('_amd64.deb', '_all.deb')
        self.assertEqual(DEPENDENCIES['source'](item, self.indexes)['Architecture'], 'amd64')
        indexes = (self.indexes.rstrip() + '\nFilename: /cache/old\n\n' +
                   self.indexes.rstrip() + '\nFilename: /cache/selected\n')
        record = ('Filename: pool/main/e/example/' + self.name + '\nSize: ' + str(self.item['size']) +
                  '\nSHA256: ' + self.item['sha256'] + '\n\n')
        def contents(args, **kwargs):
            return record if args[-1] == '/cache/selected' else record.replace(self.item['sha256'], '0' * 64)
        with mock.patch.object(subprocess, 'check_output', side_effect=contents):
            self.assertEqual(DEPENDENCIES['source'](self.item, indexes)['Filename'], '/cache/selected')
        with mock.patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '')) as run, \
                mock.patch.object(os, 'getuid', return_value=1000):
            DEPENDENCIES['apt'](['install', 'example'])
        args = run.call_args.args[0]
        self.assertIn('APT::Get::AllowUnauthenticated=false', args)
        self.assertIn('Acquire::AllowInsecureRepositories=false', args)
        self.assertIn('Acquire::AllowDowngradeToInsecureRepositories=false', args)
        self.assertIn('Acquire::ForceHash=sha256', args)
        self.assertIn('Dir::Cache::archives=/var/cache/apt/archives/', args)

    def test_general_ppa_recovery_checks_exact_content_then_uses_apt(self):
        install = DEPENDENCIES['install']
        calls = []
        def apt(args):
            calls.append(args)
            if len(calls) == 1:
                return subprocess.CompletedProcess([], 0, self.line)
            if len(calls) == 2:
                return subprocess.CompletedProcess([], 100, 'E: Failed to fetch ' + self.uri + ' 503 Service Unavailable\n')
            self.assertEqual(args, ['install', 'example'])
            return subprocess.CompletedProcess([], 0, 'installed exact package')
        def copy(args, **kwargs):
            self.assertEqual(args[:3], ['sudo', 'install', '--mode=0644'])
            self.assertEqual(Path(args[3]).read_bytes(), self.content)
            self.assertEqual(args[4], '/var/cache/apt/archives/' + self.name)
            return subprocess.CompletedProcess(args, 0)
        with mock.patch.dict(install.__globals__, {'apt': apt, 'response': self.response}), \
                mock.patch.object(subprocess, 'check_output', return_value=self.indexes), \
                mock.patch.object(subprocess, 'run', side_effect=copy), mock.patch.object(sys, 'stdout', io.StringIO()):
            install(['example'], self.work)
        self.assertEqual(len(calls), 3)
        self.assertEqual(list(self.work.iterdir()), [])
        calls.clear()
        def root_copy(args, **kwargs):
            self.assertEqual(args[:2], ['install', '--mode=0644'])
            self.assertEqual(Path(args[-2]).read_bytes(), self.content)
            return subprocess.CompletedProcess(args, 0)
        with mock.patch.dict(install.__globals__, {'apt': apt, 'response': self.response}), \
                mock.patch.object(subprocess, 'check_output', return_value=self.indexes), \
                mock.patch.object(subprocess, 'run', side_effect=root_copy), \
                mock.patch.object(os, 'getuid', return_value=0), mock.patch.object(sys, 'stdout', io.StringIO()):
            install(['example'], self.work)
        self.assertEqual(len(calls), 3)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_solver_authentication_and_unplanned_failures_never_fallback(self):
        install = DEPENDENCIES['install']
        for error in ('unmet dependencies', 'E: Failed to fetch https://unknown.invalid/file 503',
                      'E: Failed to fetch ' + self.uri + '\nWARNING: packages cannot be authenticated'):
            results = [subprocess.CompletedProcess([], 0, self.line), subprocess.CompletedProcess([], 100, error)]
            with self.subTest(error=error), mock.patch.dict(install.__globals__, {
                    'apt': mock.Mock(side_effect=results), 'recover': mock.Mock(side_effect=AssertionError('unsafe fallback'))}):
                with self.assertRaisesRegex(RuntimeError, 'outside recoverable'):
                    install(['example'], self.work)

    def test_corrupt_truncated_and_oversized_downloads_are_removed(self):
        recover = DEPENDENCIES['recover']
        for payload in (self.content[:-1], self.content + b'x', b'x' * len(self.content)):
            with self.subTest(payload=payload), mock.patch.dict(recover.__globals__, {
                    'alternatives': lambda item: ['https://launchpadlibrarian.net/package.deb'],
                    'response': lambda url: io.BytesIO(payload)}):
                with self.assertRaisesRegex(RuntimeError, 'signed APT'):
                    recover(self.item, self.work)
                self.assertEqual(list(self.work.iterdir()), [])

    def test_ubuntu_sources_use_official_mirrors_and_reject_unknown_sources(self):
        item = {**self.item, 'uri': 'http://azure.archive.ubuntu.com/ubuntu/pool/main/e/example/' + self.name,
                'source': {'Origin': 'Ubuntu', 'Label': 'Ubuntu'}}
        self.assertEqual(DEPENDENCIES['alternatives'](item), [
            'https://archive.ubuntu.com/ubuntu/pool/main/e/example/' + self.name,
            'https://security.ubuntu.com/ubuntu/pool/main/e/example/' + self.name])
        for uri in ('https://mirror.invalid/ubuntu/pool/package.deb', 'https://user:secret@archive.ubuntu.com/ubuntu/pool/package.deb'):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                DEPENDENCIES['alternatives']({**item, 'uri': uri})
        for url in ('http://launchpad.net/file', 'https://launchpad.net.evil.invalid/file', 'https://localhost/file'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                DEPENDENCIES['check_url'](url)
        item = {**self.item, 'uri': 'http://deb.debian.org/debian/pool/main/e/example/' + self.name,
                'source': {'Origin': 'Debian', 'Label': 'Debian'}}
        self.assertEqual(DEPENDENCIES['alternatives'](item), [
            'https://deb.debian.org/debian/pool/main/e/example/' + self.name,
            'https://ftp.debian.org/debian/pool/main/e/example/' + self.name])
        item['uri'] = item['uri'].replace('/debian/', '/debian-security/')
        self.assertEqual(DEPENDENCIES['alternatives'](item), [
            'https://deb.debian.org/debian-security/pool/main/e/example/' + self.name,
            'https://security.debian.org/debian-security/pool/main/e/example/' + self.name])
        with self.assertRaises(ValueError):
            DEPENDENCIES['alternatives']({**item, 'source': {'Origin': 'Unknown'}})

    def test_wrong_version_architecture_or_foreign_publication_is_rejected(self):
        alternate = DEPENDENCIES['alternatives']
        for field, value in (('binary_package_version', '2.0'), ('distro_arch_series_link', 'https://api.launchpad.net/devel/ubuntu/jammy/arm64'),
                             ('self_link', 'https://untrusted.invalid/+binarypub/123')):
            entry = {**self.entry, field: value}
            with self.subTest(field=field), mock.patch.dict(alternate.__globals__, {
                    'response': lambda url: io.BytesIO(json.dumps({'entries': [entry]}).encode())}):
                with self.assertRaises(ValueError):
                    alternate(self.item)

    def test_original_file_metadata_must_match_apt_not_replace_its_hash(self):
        alternate = DEPENDENCIES['alternatives']
        def wrong_hash(url):
            if url.startswith(self.api + '?'):
                return self.response(url)
            return io.BytesIO(json.dumps([{'url': 'https://launchpad.net/~example/+archive/ubuntu/tools/+files/' + self.name,
                                          'size': self.item['size'], 'sha256': '0' * 64}]).encode())
        with mock.patch.dict(alternate.__globals__, {'response': wrong_hash}):
            with self.assertRaisesRegex(ValueError, 'disagrees with signed APT'):
                alternate(self.item)
        self.entry['status'] = 'Superseded'
        with mock.patch.dict(alternate.__globals__, {'response': self.response}):
            self.assertEqual(len(alternate(self.item)), 1)
        self.entry['status'] = 'Deleted'
        with mock.patch.dict(alternate.__globals__, {'response': self.response}):
            with self.assertRaisesRegex(ValueError, 'no matching original file'):
                alternate(self.item)

    def test_all_independent_recovery_failures_finish_before_install_is_blocked(self):
        install = DEPENDENCIES['install']
        other_uri = self.uri.replace('example_', 'other_')
        other_line = self.line.replace(self.uri, other_uri).replace(' ' + self.name + ' ', ' other_1.2-1~22.04.1_amd64.deb ')
        calls = []
        def recover(item, directory):
            calls.append(item['name'])
            raise RuntimeError('source unavailable for ' + item['name'])
        results = [subprocess.CompletedProcess([], 0, self.line + other_line),
                   subprocess.CompletedProcess([], 100, f'E: Failed to fetch {self.uri} 503\nE: Failed to fetch {other_uri} 503\n')]
        with mock.patch.dict(install.__globals__, {'apt': mock.Mock(side_effect=results), 'recover': recover}), \
                mock.patch.object(subprocess, 'check_output', return_value=self.indexes):
            with self.assertRaises(RuntimeError) as caught:
                install(['example', 'other'], self.work)
        self.assertEqual(len(calls), 2)
        self.assertIn(self.name, str(caught.exception))
        self.assertIn('other_1.2-1~22.04.1_amd64.deb', str(caught.exception))
        self.assertEqual(list(self.work.iterdir()), [])


class SmokeSafetyTests(unittest.TestCase):
    def test_foreign_paths_rejected_and_shared_files_not_chmodded(self):
        with tempfile.TemporaryDirectory(prefix='release-smoke-test-') as scratch:
            root = Path(scratch)
            run = root / 'flatpak-smoke-owned'
            run.mkdir(mode=0o700)
            env = SMOKE['private_environment'](run, 'owner')
            try:
                SMOKE['assert_isolated'](run, 'owner', env, root)
                with self.assertRaises(AssertionError):
                    SMOKE['assert_isolated'](run, 'owner', {**env, 'FLATPAK_USER_DIR': str(root)}, root)
                shared = root / 'shared'
                shared.write_text('shared runtime')
                shared.chmod(0o444)
                deployed = run / 'installation/deployed'
                deployed.mkdir()
                os.link(shared, deployed / 'file')
                deployed.chmod(0o555)
                SMOKE['remove_owned_state'](run, 'owner', env)
                self.assertEqual(shared.stat().st_mode & 0o777, 0o444)
                self.assertFalse(run.exists())
            finally:
                shutil.rmtree(env['XDG_RUNTIME_DIR'], ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
