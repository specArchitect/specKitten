#!/usr/bin/env python3
"""Offline workflow, prerequisite and smoke-safety regressions; no app/network calls."""

from pathlib import Path
import importlib.util
import json
import os
import re
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = runpy.run_path(str(ROOT / 'scripts/release-preflight.py'))
SMOKE = runpy.run_path(str(ROOT / 'scripts/release-smoke.py'))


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
        # runner is available in steps, not in job-level env expressions.
        for job_env in re.findall(r'(?m)^    env:\n((?:      [^\n]*\n)+)', text):
            self.assertNotIn('runner.', job_env)
        self.assertIn('>> "$GITHUB_ENV"', text)
        for pin in re.findall(r'uses: \S+@([^\s]+)', text):
            self.assertRegex(pin, r'^[0-9a-f]{40}$')

    def test_preflight_once_and_publish_never_rebuilds(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text()
        self.assertRegex(text, r'(?m)^\s+sudo apt-get install[^\n]*\belfutils\b')
        self.assertEqual(text.count('scripts/release-preflight.py'), 1)
        self.assertLess(text.index('scripts/release-preflight.py'), text.index('for flavor in vanilla extended'))
        self.assertEqual(text.count('bash scripts/release-build.sh'), 1)
        self.assertEqual(text.count('python3 scripts/release-smoke.py'), 1)
        publish = text.split('  publish:\n', 1)[1]
        self.assertNotRegex(publish, r'flatpak-builder|release-build|release-smoke|apt-get')
        self.assertIn('release-${{ github.run_id }}', publish)
        self.assertIn('release-publish.py publish', publish)

    def test_hosted_test_job_runs_one_unit_and_full_publication_suite(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text().split('  build:\n', 1)[0]
        selected = re.findall(r'            (test_release_\S+)', text)
        self.assertEqual(selected, [
            'test_release_metadata.ReleaseMetadataTests.test_versions_and_tag_are_derived',
            'test_release_publish'])
        self.assertNotIn('unittest discover', text)

    def test_manual_main_run_cannot_validate_release_build_or_publish(self):
        text = (ROOT / '.github/workflows/release-validated.yml').read_text()
        self.assertRegex(text, r'\non:\n  push:\n    tags: [^\n]+\n  workflow_dispatch:\n\npermissions:')
        self.assertEqual(text.split('permissions:', 1)[1].split('concurrency:', 1)[0].strip(), 'contents: read')
        test, rest = text.split('  test:\n', 1)[1].split('  build:\n', 1)
        build, publish = rest.split('  publish:\n', 1)
        release_guard = "if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/') && github.event.deleted == false"
        self.assertIn("(github.event_name == 'push' && startsWith(github.ref, 'refs/tags/') && github.event.deleted == false) ||", test)
        self.assertIn("(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main')", test)
        source_check = test.split('- name: Validate release source and metadata\n', 1)[1]
        for release_only in (source_check, build, publish):
            self.assertIn(release_guard, release_only)
        self.assertEqual(text.count(release_guard), 3)
        self.assertNotRegex(test, r'contents: write|apt-get|release-build|release-smoke')
        readme = (ROOT / 'README.md').read_text()
        self.assertIn('&event=push', readme)
        self.assertIn('does not supply the release badge', readme)

    def test_shell_syntax(self):
        subprocess.run(['bash', '-n', str(ROOT / 'scripts/release-build.sh')], check=True)
        text = (ROOT / '.github/workflows/release-validated.yml').read_text()
        for script in re.findall(r'(?m)^        run: \|\n((?:          [^\n]*\n|\n)+)', text):
            script = '\n'.join(line[10:] for line in script.splitlines())
            subprocess.run(['bash', '-n'], input=script, text=True, check=True)


class PreflightTests(unittest.TestCase):
    def test_command_keeps_builder_state_in_source_checkout(self):
        with mock.patch.object(subprocess, 'check_output', return_value='ok\n') as call:
            self.assertEqual(PREFLIGHT['command']('flatpak-builder', '--version'), 'ok')
            self.assertEqual(call.call_args.kwargs['cwd'], ROOT)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='release-preflight-test-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.manifest = dict(sdk='org.gnome.Sdk', runtime='org.gnome.Sdk', **{'runtime-version': '49',
            'sdk-extensions': ['org.freedesktop.Sdk.Extension.node24', 'org.freedesktop.Sdk.Extension.rust-stable']})
        self.calls = []

    def command(self, *args, **kwargs):
        self.calls.append(args)
        if '--show-manifest' in args:
            return json.dumps(self.manifest)
        if args == ('flatpak', '--version'):
            return 'Flatpak 1.16.6'
        if args == ('flatpak-builder', '--version'):
            return 'flatpak-builder 1.4.4'
        if args[:2] == ('flatpak', 'run'):
            self.assertEqual(kwargs['env']['FLATPAK_ENABLE_SDK_EXT'], 'node24,rust-stable')
            return 'v24.0.0\nrustc stable\ncargo stable'
        self.fail('unexpected preflight command ' + repr(args))

    def run_preflight(self, **overrides):
        check = PREFLIGHT['preflight']
        with mock.patch.dict(check.__globals__, {'command': overrides.get('command', self.command)}), \
             mock.patch.object(shutil, 'which', side_effect=overrides.get('which', lambda tool: '/usr/bin/' + tool)), \
             mock.patch.object(importlib.util, 'find_spec', return_value=object()), \
             mock.patch.object(Path, 'is_socket', return_value=True):
            check(self.work / 'output', self.work / 'scratch')

    def test_supported_preflight_runs_no_compilation_or_application_test(self):
        self.run_preflight()
        self.assertEqual(sum(call[:2] == ('flatpak', 'run') for call in self.calls), 1)
        self.assertFalse(any('build-dir' in call or 'lumo-desktop' in call for call in self.calls))
        self.assertEqual(list((self.work / 'scratch').iterdir()), [])

    def test_missing_tools_and_incompatible_sdk_stop_before_sandbox(self):
        for missing in ('Xvfb', 'eu-strip'):
            with self.subTest(missing=missing):
                with self.assertRaisesRegex(RuntimeError, 'missing: ' + missing):
                    self.run_preflight(which=lambda name: None if name == missing else name)
                self.assertEqual(self.calls, [])
        self.manifest['runtime-version'] = '48'
        with self.assertRaisesRegex(RuntimeError, 'expected SDK/toolchain'):
            self.run_preflight()
        self.assertFalse(any(call[:2] == ('flatpak', 'run') for call in self.calls))

    def test_old_flatpak_and_failed_sandbox_are_not_success(self):
        def old(*args, **kwargs):
            return 'Flatpak 1.10.0' if args == ('flatpak', '--version') else self.command(*args, **kwargs)
        with self.assertRaisesRegex(RuntimeError, 'expected flatpak >= 1.12'):
            self.run_preflight(command=old)
        def failed(*args, **kwargs):
            if args[:2] == ('flatpak', 'run'):
                raise subprocess.CalledProcessError(1, args)
            return self.command(*args, **kwargs)
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_preflight(command=failed)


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
