#!/usr/bin/env python3
"""Exercise the real publication helper offline; never invoke real Git or gh."""

import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('release_publish', SCRIPTS / 'release-publish.py')
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)
REAL_RUN, REAL_POPEN = subprocess.run, subprocess.Popen
REPO = 'specArchitect/specKitten'
VERSION, UPSTREAM = '0.11.0', '0.5.11'
TAG, LEGACY = f'v{VERSION}+upstream.{UPSTREAM}', f'v{VERSION}'
TITLE = f'{VERSION} (upstream {UPSTREAM})'
SOURCE, RUN_ID = 'a' * 40, '12345'
ENTRY = f'''## [{VERSION}] - 2026-12-03

### Added

- Complete notes with `literal $shell` and "quotes".

### Fixed

- Both flavors retain their tested content.
'''
UNSET = object()


def notes(previous=None):
    result = ENTRY.rstrip() + (f'\n\n**Source**: [Manifests, patches and build instructions]'
                              f'(https://github.com/{REPO}/tree/{TAG}#building-from-source).')
    return result + (f'\n\n**Full Changelog**: https://github.com/{REPO}/compare/{previous}...{TAG}\n'
                     if previous else '\n\n**First release.**\n')


def release(tag=TAG, *, id=17, draft=True, immutable=False, prerelease=False, body=None,
            published_at='2026-12-03T10:00:00Z'):
    return {'id': id, 'tag_name': tag, 'draft': draft, 'immutable': immutable,
            'prerelease': prerelease, 'published_at': published_at,
            'name': TITLE, 'body': notes() if body is None else body}


class BinaryResponse:
    def __init__(self, content, status=0, stalled=False):
        reader, self.writer = os.pipe()
        self.stdout = os.fdopen(reader, 'rb')
        if not stalled:
            with os.fdopen(self.writer, 'wb') as stream:
                stream.write(content)
            self.writer = None
        self.status = status
        self.killed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stdout.close()
        if self.writer is not None:
            os.close(self.writer)
            self.writer = None

    def wait(self, timeout=None):
        return self.status

    def kill(self):
        self.killed = True
        if self.writer is not None:
            os.close(self.writer)
            self.writer = None


class ReleasePublishTests(unittest.TestCase):
    def setUp(self):
        # A caller may choose a scratch root; a clean public checkout needs none.
        self.temporary = tempfile.TemporaryDirectory(prefix='release-publish-',
                                                      dir=os.environ.get('TEST_TMPDIR'))
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'scripts').mkdir()
        (self.root / 'scripts/release-metadata.py').write_bytes((SCRIPTS / 'release-metadata.py').read_bytes())
        (self.root / 'README.md').write_text('[![Tests and build](placeholder)](placeholder)\n')
        (self.root / 'VERSION').write_text(VERSION + '\n')
        (self.root / 'io.github.specarchitect.speckitten.metainfo.xml').write_text(
            f'<component><releases><release version="{UPSTREAM}"/></releases></component>')
        (self.root / 'CHANGELOG.md').write_text('# Changelog\n\n' + ENTRY)
        for manifest in ('io.github.specarchitect.speckitten.yml', 'io.github.specarchitect.speckitten.vanilla.yml'):
            (self.root / manifest).write_text('app-id: io.github.specarchitect.speckitten\n')
        (self.root / 'disable-updater.patch').write_text('--- a/updater.rs\n+++ b/updater.rs\n')
        (self.root / 'extended').mkdir()
        (self.root / 'extended/01-ui.patch').write_text('--- a/ui.ts\n+++ b/ui.ts\n')
        (self.root / 'extended/README.md').write_text('Desktop enhancements.\n')
        self.env = {'TAG': TAG, 'GH_REPO': REPO, 'GITHUB_SHA': SOURCE, 'GITHUB_RUN_ID': RUN_ID,
                    'GH_TOKEN': 'offline-test-only', 'PYTHONDONTWRITEBYTECODE': '1',
                    'PATH': '', 'HOME': str(self.root / 'home'), 'XDG_CONFIG_HOME': str(self.root / 'config')}
        generated = REAL_RUN([sys.executable, str(self.root / 'scripts/release-metadata.py'), '--write'],
                             cwd=self.root, env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(generated.returncode, 0, generated.stderr)
        self.directory = self.root / 'artifacts'
        self.directory.mkdir()
        self.expected = {}
        for flavor, branch in (('vanilla', 'main'), ('extended', 'extended')):
            name = f'specKitten-{UPSTREAM}-{flavor}-{VERSION}.flatpak'
            content = (flavor + ' tested bundle').encode()
            digest = hashlib.sha256(content).hexdigest()
            self.expected[name] = content
            self.expected[name + '.sha256'] = f'{digest}  {name}\n'.encode()
            common = {'flavor': flavor, 'source_commit': SOURCE, 'source_tag': TAG,
                      'workflow_run_id': RUN_ID, 'ref': f'app/io.github.specarchitect.speckitten/x86_64/{branch}',
                      'bundle_sha256': digest, 'commit': 'b' * 64}
            build = {**common, 'source_branch': 'main', 'bundle': name, 'checksum': name + '.sha256',
                     'project_version': VERSION, 'upstream_version': UPSTREAM, 'binary_sha256': 'c' * 64,
                     'fresh_bundle': True, 'marker_gates': 'passed', 'typecheck': 'passed',
                     'upstream_endpoint_absent': True, 'build_export_bundle_binary_parity': True}
            smoke = {**common, 'passed': True, 'private_state_removed': True, 'cleanup_errors': []}
            (self.directory / f'release-{flavor}.json').write_text(json.dumps(build))
            (self.directory / f'sandbox-{flavor}.json').write_text(json.dumps(smoke))
        for name, content in self.expected.items():
            (self.directory / name).write_bytes(content)
        self.releases, self.assets, self.downloads, self.calls = [], [], {}, []
        self.head, self.main, self.tag_head = SOURCE, SOURCE, SOURCE
        self.fetched = None
        self.list_raw, self.asset_raw = UNSET, UNSET
        self.fail_fetch = self.fail_list = self.fail_upload = self.fail_readback = False
        self.fail_download = False
        self.stall_download = self.timeout_commands = False
        self.binary_responses = []
        self.corrupt_after_upload = self.corrupt_after_publish = False
        self.move_source_after_upload = False
        self.list_reads = 0
        self.before = set(self.root.rglob('*'))

    def mutate_record(self, name, fields):
        path = self.directory / name
        record = json.loads(path.read_text())
        record.update(fields)
        path.write_text(json.dumps(record))

    def remote_assets(self, *, digest=True):
        self.assets = []
        for index, (name, content) in enumerate(self.expected.items(), 40):
            self.assets.append({'id': index, 'name': name, 'size': len(content), 'state': 'uploaded',
                                'digest': f'sha256:{hashlib.sha256(content).hexdigest()}' if digest else None})
            self.downloads[index] = content

    def run_stub(self, args, *, cwd, input=None, text, check, stdout, stderr, timeout):
        self.assertEqual(Path(cwd), self.root)
        self.assertTrue(text and check)
        self.assertEqual((stdout, stderr), (subprocess.PIPE, subprocess.PIPE))
        self.assertEqual(timeout, 600)
        self.calls.append((list(args), input))
        if self.timeout_commands:
            raise subprocess.TimeoutExpired(args, timeout, stderr='must not be printed')
        output = ''
        if args == [sys.executable, str(self.root / 'scripts/release-metadata.py'), '--check']:
            return REAL_RUN(args, cwd=cwd, input=input, text=text, check=check, stdout=stdout,
                            stderr=stderr, timeout=15)
        if args in ([*publish.FETCH, 'refs/heads/main'], [*publish.FETCH, f'refs/tags/{TAG}']):
            self.fetched = args[-1]
            if self.fail_fetch:
                raise subprocess.CalledProcessError(1, args, stderr=getattr(self, 'fetch_error', 'must not be printed'))
        elif args == ['git', 'rev-parse', 'HEAD']:
            output = self.head + '\n'
        elif args == ['git', 'rev-parse', 'FETCH_HEAD^{commit}']:
            output = (self.main if self.fetched == 'refs/heads/main' else self.tag_head) + '\n'
        elif args == ['gh', 'api', '--paginate', '--jq', '.', f'repos/{REPO}/releases?per_page=100']:
            self.list_reads += 1
            if self.fail_list:
                raise subprocess.CalledProcessError(1, args, stderr='must not be printed')
            visible = [] if getattr(self, 'hide_created_from_list', False) else self.releases
            output = json.dumps(visible) if self.list_raw is UNSET else self.list_raw
        elif args == ['gh', 'api', '--method', 'POST', f'repos/{REPO}/releases', '--input', '-']:
            self.assertFalse(any(item['tag_name'] in (TAG, LEGACY) for item in self.releases))
            payload = json.loads(input)
            self.assertEqual(payload, {'tag_name': TAG, 'target_commitish': self.head,
                                      'name': TITLE, 'body': notes(), 'draft': True, 'prerelease': False})
            self.releases.append(release(body=payload['body']))
            output = json.dumps(getattr(self, 'create_reply', self.releases[-1]))
        elif args == ['gh', 'api', f'repos/{REPO}/releases/17']:
            current, = [item for item in self.releases if item['id'] == 17]
            if self.fail_readback and current['draft'] is False:
                raise subprocess.CalledProcessError(1, args, stderr='must not be printed')
            output = json.dumps(current)
        elif args == ['gh', 'api', '--method', 'PATCH', f'repos/{REPO}/releases/17', '--input', '-']:
            current, = [item for item in self.releases if item['id'] == 17]
            self.assertTrue(current['draft'] and not current['immutable'], 'Never mutate a published release')
            payload = json.loads(input)
            self.assertLessEqual(set(payload), {'name', 'body', 'tag_name', 'draft', 'prerelease'})
            if 'tag_name' not in payload:
                current['tag_name'] = 'untagged-server-placeholder'
            current.update(payload)
            if payload['draft'] is False and self.corrupt_after_publish:
                self.assets[0]['digest'] = 'sha256:' + '0' * 64
            output = json.dumps(current)
        elif args == ['gh', 'api', '--paginate', '--jq', '.', f'repos/{REPO}/releases/17/assets?per_page=100']:
            output = json.dumps(self.assets) if self.asset_raw is UNSET else self.asset_raw
        elif args[:4] == ['gh', 'api', '--method', 'DELETE']:
            self.assertEqual(len(args), 5)
            self.assertTrue(self.releases[-1]['draft'])
            self.assertTrue(args[4].startswith(f'repos/{REPO}/releases/assets/'))
            asset_id = int(args[4].rsplit('/', 1)[1])
            self.assertIn(asset_id, [item['id'] for item in self.assets])
            self.assets = [item for item in self.assets if item['id'] != asset_id]
        elif args[:6] == ['gh', 'release', 'upload', TAG, '--repo', REPO]:
            self.assertTrue(self.releases[-1]['draft'])
            for value in args[6:]:
                path = Path(value)
                self.assertEqual(path.parent, self.directory)
                self.assertNotIn(path.name, [item['name'] for item in self.assets])
                if self.fail_upload:
                    # GitHub can leave an incomplete starter asset after failure.
                    self.assets.append({'id': 90, 'name': path.name, 'size': 0, 'state': 'starter', 'digest': None})
                    raise subprocess.CalledProcessError(1, args, stderr='must not be printed')
                content = path.read_bytes()
                asset_id = max([39, *[item['id'] for item in self.assets]]) + 1
                self.assets.append({'id': asset_id, 'name': path.name, 'size': len(content), 'state': 'uploaded',
                                    'digest': 'sha256:' + hashlib.sha256(content).hexdigest()})
                self.downloads[asset_id] = content
            if self.corrupt_after_upload:
                self.assets[0]['digest'] = 'sha256:' + '0' * 64
            if self.move_source_after_upload:
                self.tag_head = 'd' * 40
        else:
            self.fail(f'Unexpected command (no real fallback): {args!r}')
        return subprocess.CompletedProcess(args, 0, output, '')

    def popen_stub(self, args, **kwargs):
        if args == [sys.executable, str(self.root / 'scripts/release-metadata.py'), '--check']:
            return REAL_POPEN(args, **kwargs)
        self.calls.append((list(args), None))
        self.assertEqual(kwargs, {'cwd': self.root, 'stdout': subprocess.PIPE, 'stderr': subprocess.DEVNULL})
        asset_id = int(args[2].rsplit('/', 1)[1])
        self.assertEqual(args, ['gh', 'api', f'repos/{REPO}/releases/assets/{asset_id}',
                                '-H', 'Accept: application/octet-stream'])
        response = BinaryResponse(self.downloads[asset_id], 1 if self.fail_download else 0, self.stall_download)
        self.binary_responses.append(response)
        return response

    def invoke(self, mode='publish'):
        argv = ['release-publish.py', mode] + ([str(self.directory)] if mode == 'publish' else [])
        output, error = io.StringIO(), io.StringIO()
        with patch.object(publish, 'ROOT', self.root), patch.dict(os.environ, self.env, clear=True), \
                patch.object(subprocess, 'run', side_effect=self.run_stub), \
                patch.object(subprocess, 'Popen', side_effect=self.popen_stub), \
                patch.object(sys, 'argv', argv), patch('sys.stdout', output), patch('sys.stderr', error):
            try:
                publish.main()
                status = 0
            except SystemExit as result:
                status = result.code
        self.assertEqual(set(self.root.rglob('*')), self.before, 'No staging files, downloads or caches')
        self.assertNotIn('must not be printed', error.getvalue())
        self.assertNotIn('offline-test-only', error.getvalue())
        return status, output.getvalue(), error.getvalue()

    def mutations(self):
        return [args for args, _ in self.calls if args[:2] == ['gh', 'release'] or '--method' in args]

    def assert_rejected_readonly(self, mode='publish'):
        status, _, error = self.invoke(mode)
        self.assertNotEqual(status, 0, error)
        self.assertEqual(self.mutations(), [])
        return error

    def test_check_is_readonly_and_never_opens_build_artifacts(self):
        self.mutate_record('release-vanilla.json', {'source_branch': 'dev'})
        status, output, error = self.invoke('check')
        self.assertEqual(status, 0, error)
        self.assertIn('checks passed', output)
        self.assertEqual(self.mutations(), [])
        self.assertEqual(self.list_reads, 1)

    def test_public_text_default_selection_returns_count_and_current_checkout_passes(self):
        self.assertEqual(publish.check_public_text(self.root), 7)
        checked = publish.check_public_text(SCRIPTS.parent)
        self.assertGreaterEqual(checked, 4)
        print(f'Current publishable-text hygiene: {checked} files.')

    def test_public_text_explicit_listing_preserves_selection_and_minimum_count(self):
        (self.root / 'scripts/not-selected.py').write_text('AGENTS.md\n')
        (self.root / 'io.github.specarchitect.speckitten.yml').write_text('internal/private\n')
        paths = ['README.md', 'CHANGELOG.md', 'scripts/not-selected.py', 'nested/ignored.patch', '']
        self.assertEqual(publish.check_public_text(self.root, paths), 2)
        for paths in ([], ['README.md']):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                publish.check_public_text(self.root, paths)

    def test_invalid_or_private_public_text_stops_candidate_before_any_commands(self):
        for name in ('README.md', 'CHANGELOG.md', 'io.github.specarchitect.speckitten.yml',
                     'io.github.specarchitect.speckitten.vanilla.yml', 'disable-updater.patch',
                     'extended/01-ui.patch', 'extended/README.md'):
            path = self.root / name
            original = path.read_bytes()
            for content in (original + b'\nAGENTS.md\n', b'\xff'):
                with self.subTest(name=name, content=content):
                    path.write_bytes(content)
                    self.assert_rejected_readonly()
                    self.assertEqual(self.calls, [], 'Text hygiene must precede metadata, Git and gh')
                    path.write_bytes(original)

    def test_public_text_preserves_all_existing_forbidden_markers(self):
        path = self.root / 'extended/01-ui.patch'
        for marker in ('AGENTS.md', 'features.MD', 'INTERNAL/', 'docs/', '§', 'SPEC', 'user directive',
                       'user report', 'user issue', 'user screenshot', 'verified', 'verifiable', 'build-1',
                       'build-2', 'build-3', 'Option A', 'Option B', 'REMOVE before', 'cost us', 'unauthorized'):
            with self.subTest(marker=marker):
                path.write_text(marker + '\n')
                with self.assertRaisesRegex(ValueError, 'private workflow text remains: extended/01-ui.patch'):
                    publish.check_public_text(self.root)

    def test_new_release_publishes_only_after_notes_and_all_assets_are_verified(self):
        self.hide_created_from_list = True
        status, output, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertIn('Published release verified', output)
        self.assertEqual(self.releases, [release(draft=False)])
        self.assertEqual({item['name'] for item in self.assets}, set(self.expected))
        mutations = self.mutations()
        self.assertEqual([args[1:3] for args in mutations], [['api', '--method'], ['release', 'upload'], ['api', '--method']])
        self.assertEqual(self.list_reads, 1, 'Creation must use its returned ID, not rediscover the draft via a list')
        for args, value in self.calls:
            if args[:4] == ['gh', 'api', '--method', 'PATCH']:
                self.assertEqual(json.loads(value)['tag_name'], TAG)
        publish_index = next(i for i, (args, value) in enumerate(self.calls)
                             if value and value.startswith('{') and json.loads(value).get('draft') is False)
        self.assertTrue(any('/assets?' in args[-1] for args, _ in self.calls[:publish_index]))
        self.assertTrue(any('/assets?' in args[-1] for args, _ in self.calls[publish_index + 1:]))

    def test_complete_existing_draft_retry_does_not_reupload(self):
        self.releases = [release(body='stale draft notes')]
        self.releases[0]['name'] = 'stale draft title'
        self.remote_assets()
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertFalse(any(args[:2] == ['gh', 'release'] for args in self.mutations()))
        self.assertFalse(any('DELETE' in args for args in self.mutations()))

    def test_legacy_draft_migrates_only_intended_release_by_id(self):
        self.releases = [release(LEGACY)]
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        first_patch = next(json.loads(value) for args, value in self.calls if '--method' in args)
        self.assertEqual(first_patch, {'name': TITLE, 'body': notes(), 'draft': True,
                                       'prerelease': False, 'tag_name': TAG})
        self.assertFalse(any(args[:3] == ['gh', 'release', 'create'] for args, _ in self.calls))

    def test_previous_stable_release_comes_from_all_pages_and_excludes_pair(self):
        older = release('v0.9.0', id=9, draft=False, published_at='2026-10-01T00:00:00Z')
        previous = release('v0.10.0', id=10, draft=False, published_at='2026-11-01T00:00:00Z')
        future = release('v0.12.0', id=12, draft=False, prerelease=True, published_at='2026-12-02T00:00:00Z')
        self.releases = [older, previous, future, release(LEGACY)]
        self.list_raw = json.dumps([older, future]) + '\n[]\n' + json.dumps([previous, self.releases[-1]])
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual(self.releases[-1]['body'], notes('v0.10.0'))

    def test_malformed_release_lists_and_failed_inspection_fail_closed(self):
        for raw in ('', 'not json', '{}', 'null', '[{}]', '[null]',
                    '[] trailing', '[]\n{}', '[]\n[null]', '[{"message":"Forbidden"}]'):
            with self.subTest(raw=raw):
                self.list_raw = raw
                self.assert_rejected_readonly('check')
        self.list_raw = '[]'
        self.fail_list = True
        self.assert_rejected_readonly('check')
        self.fail_list, self.list_raw = False, UNSET
        invalid_replies = [None, [], {}, *({**release(), **fields} for fields in
                           ({'id': True}, {'id': 0}, {'id': 17.0}, {'tag_name': 'unexpected'},
                            {'draft': False}, {'draft': 1}, {'immutable': True}, {'immutable': 0},
                            {'prerelease': True}, {'prerelease': 0}, {'name': 'unexpected'},
                            {'body': 'unexpected'}))]
        for reply in invalid_replies:
            with self.subTest(created_response=reply):
                self.releases, self.calls = [], []
                self.create_reply = reply
                status, _, error = self.invoke()
                self.assertNotEqual(status, 0, error)
                self.assertEqual(len(self.mutations()), 1, 'Invalid creation responses must block all subsequent mutation')
                self.assertEqual(self.mutations()[0][2:4], ['--method', 'POST'])

    def test_tag_main_source_and_fetch_mismatches_fail_before_mutation(self):
        for field, value in (('head', 'b' * 40), ('main', 'b' * 40), ('tag_head', 'b' * 40), ('fail_fetch', True)):
            with self.subTest(field=field):
                original = getattr(self, field)
                setattr(self, field, value)
                self.assert_rejected_readonly()
                setattr(self, field, original)
        for key, value in (('TAG', LEGACY), ('TAG', TAG + '\n'), ('GITHUB_SHA', 'b' * 40),
                           ('GITHUB_SHA', 'not a commit'), ('GITHUB_RUN_ID', 'local'), ('GH_TOKEN', ''),
                           ('GH_REPO', '../bad/repo'), ('GH_REPO', 'owner/..')):
            with self.subTest(key=key, value=value):
                original = self.env[key]
                self.env[key] = value
                self.assert_rejected_readonly()
                self.env[key] = original

        # A repaired commit reuses the unpublished tag, but must match both refs.
        self.env['GITHUB_SHA'] = self.head = self.main = 'd' * 40
        self.assert_rejected_readonly('check')
        self.tag_head = self.head
        status, _, error = self.invoke('check')
        self.assertEqual(status, 0, error)
        self.assertEqual(self.env['TAG'], TAG)
        self.assertEqual(self.mutations(), [])
        self.fail_fetch = True
        self.fetch_error = 'fatal: detected dubious ownership in repository; must not be printed'
        status, _, error = self.invoke('check')
        self.assertEqual(status, 1)
        self.assertIn('Git rejected checkout ownership', error)
        self.assertEqual(self.mutations(), [])

    def test_missing_stale_metadata_and_invalid_changelog_fail_before_mutation(self):
        for relative, content in (('VERSION', 'bad\n'), ('branding/release.svg', 'stale'),
                                  ('CHANGELOG.md', '# Changelog\n'), ('CHANGELOG.md', ENTRY + '\n' + ENTRY),
                                  ('CHANGELOG.md', ENTRY.replace('2026-12-03', '2026-02-30'))):
            with self.subTest(path=relative, content=content):
                path = self.root / relative
                original = path.read_bytes()
                path.write_text(content)
                self.assert_rejected_readonly()
                path.write_bytes(original)

    def test_published_immutable_ambiguous_or_unreadable_matching_state_blocks_check(self):
        cases = [[release(draft=False)], [release(immutable=True)], [release(), release(id=18)],
                 [release(), release(LEGACY, id=18)], [release(LEGACY, draft=False)],
                 [{**release(), 'immutable': None}], [{**release(), 'id': True}],
                 [{**release(), 'draft': 'true'}], [{**release(), 'prerelease': 0}]]
        for releases in cases:
            with self.subTest(releases=releases):
                self.releases = releases
                self.assert_rejected_readonly('check')
        for key in ('id', 'tag_name', 'draft', 'prerelease', 'immutable'):
            self.releases = [release()]
            del self.releases[0][key]
            self.assert_rejected_readonly('check')

    def test_invalid_prior_release_dates_fail_closed(self):
        for value in (None, '', 'not a date', '2026-12-01T00:00:00'):
            with self.subTest(value=value):
                self.releases = [release('v0.10.0', draft=False, published_at=value)]
                self.assert_rejected_readonly()

    def test_existing_draft_published_or_changed_since_list_is_never_edited(self):
        self.list_raw = json.dumps([release()])
        for fields in ({'draft': False}, {'immutable': True}, {'tag_name': LEGACY}):
            with self.subTest(fields=fields):
                self.releases = [{**release(), **fields}]
                self.assert_rejected_readonly()

    def test_wrong_local_or_other_run_provenance_and_failed_gates_are_rejected(self):
        build_path = self.directory / 'release-vanilla.json'
        smoke_path = self.directory / 'sandbox-vanilla.json'
        originals = {path: path.read_bytes() for path in (build_path, smoke_path)}
        cases = [('release-vanilla.json', field, value) for field, value in
                 (('source_branch', 'dev'), ('source_commit', 'b' * 40), ('source_tag', LEGACY),
                  ('workflow_run_id', '12346'), ('workflow_run_id', 12345), ('flavor', 'extended'),
                  ('ref', 'app/io.github.specarchitect.speckitten/x86_64/extended'),
                  ('bundle', '../local.flatpak'), ('checksum', 'wrong.sha256'), ('project_version', '0.10.0'),
                  ('upstream_version', '0.5.9'), ('bundle_sha256', '0' * 64), ('binary_sha256', 'bad'),
                  ('commit', 'bad'), ('fresh_bundle', False), ('fresh_bundle', 1), ('marker_gates', 'failed'),
                  ('typecheck', 'failed'), ('upstream_endpoint_absent', False), ('build_export_bundle_binary_parity', False))]
        cases += [('sandbox-vanilla.json', field, value) for field, value in
                  (('source_commit', 'b' * 40), ('source_tag', LEGACY), ('workflow_run_id', '12346'),
                   ('bundle_sha256', '0' * 64), ('commit', 'd' * 64), ('passed', False),
                   ('private_state_removed', False), ('cleanup_errors', ['failed']))]
        for name, field, value in cases:
            with self.subTest(record=name, field=field):
                self.mutate_record(name, {field: value})
                self.assert_rejected_readonly()
                (self.directory / name).write_bytes(originals[self.directory / name])

    def test_missing_modified_development_or_symlink_artifacts_are_rejected(self):
        for name in sorted(path.name for path in self.directory.iterdir()):
            with self.subTest(missing=name):
                path = self.directory / name
                content = path.read_bytes()
                path.unlink()
                self.before.remove(path)
                self.assert_rejected_readonly()
                path.write_bytes(content)
                self.before.add(path)
        name = next(iter(self.expected))
        path = self.directory / name
        content = path.read_bytes()
        path.write_bytes(content + b'changed')
        self.assert_rejected_readonly()
        path.write_bytes(content)
        checksum = self.directory / (name + '.sha256')
        checksum_content = checksum.read_bytes()
        checksum.write_bytes(b'wrong checksum\n')
        self.assert_rejected_readonly()
        checksum.write_bytes(checksum_content)
        path.unlink()
        path.symlink_to(self.directory / (name + '.sha256'))
        self.assert_rejected_readonly()
        path.unlink()
        path.write_bytes(content)
        extra = self.directory / name.replace('.flatpak', '-dev.flatpak')
        extra.write_bytes(content)
        self.before.add(extra)
        self.assert_rejected_readonly()

    def test_diagnostic_logs_and_screenshots_are_retained_but_not_published(self):
        diagnostics = ('release-vanilla.log', 'sandbox-extended.log', 'startup-vanilla.png', 'startup-extended.png')
        for name in diagnostics:
            path = self.directory / name
            path.write_bytes(b'diagnostic evidence')
            self.before.add(path)
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual({item['name'] for item in self.assets}, set(self.expected))
        for name in diagnostics:
            self.assertEqual((self.directory / name).read_bytes(), b'diagnostic evidence')

    def test_diagnostics_do_not_allow_unknown_publish_inputs_or_nonregular_files(self):
        for name in ('unexpected.flatpak', 'unexpected.sha256', 'unexpected.json', 'unexpected.txt'):
            with self.subTest(name=name):
                path = self.directory / name
                path.write_bytes(b'unexpected')
                self.before.add(path)
                self.assert_rejected_readonly()
                path.unlink()
                self.before.remove(path)
        for name in ('linked.log', 'linked.png'):
            with self.subTest(name=name):
                path = self.directory / name
                path.symlink_to(self.directory / next(iter(self.expected)))
                self.before.add(path)
                self.assert_rejected_readonly()
                path.unlink()
                self.before.remove(path)
        for name in ('nested.log', 'nested.png'):
            with self.subTest(name=name):
                path = self.directory / name
                path.mkdir()
                self.before.add(path)
                self.assert_rejected_readonly()
                path.rmdir()
                self.before.remove(path)

    def test_wrong_canonical_draft_assets_are_repaired_but_matching_assets_are_retained(self):
        self.releases = [release()]
        self.remote_assets()
        original_id = self.assets[1]['id']
        self.assets[0]['digest'] = 'sha256:' + '0' * 64
        self.assets[2]['size'] += 1
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual({item['name'] for item in self.assets}, set(self.expected))
        self.assertIn(original_id, [item['id'] for item in self.assets])
        self.assertEqual(sum('DELETE' in args for args in self.mutations()), 2)

    def test_unknown_draft_assets_are_preserved_and_prevent_all_repairs(self):
        for tag in (TAG, LEGACY):
            with self.subTest(tag=tag):
                self.releases = [release(tag)]
                self.remote_assets()
                self.assets[0]['digest'] = 'sha256:' + '0' * 64
                self.assets.append({'id': 99, 'name': 'unrelated.log', 'size': 3, 'state': 'uploaded'})
                original = copy.deepcopy(self.assets)
                self.assert_rejected_readonly()
                self.assertEqual(self.assets, original)
                self.assertEqual(self.releases[0], release(tag))

    def test_command_timeout_prevents_mutation(self):
        self.timeout_commands = True
        self.assert_rejected_readonly('check')

    def test_upload_failure_never_publishes_and_retry_repairs_incomplete_draft(self):
        self.fail_upload = True
        status, _, _ = self.invoke()
        self.assertNotEqual(status, 0)
        self.assertTrue(self.releases[0]['draft'])
        self.assertEqual(self.assets[0]['state'], 'starter')
        self.fail_upload = False
        self.calls = []
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertFalse(self.releases[0]['draft'])
        self.assertFalse(any(args[:3] == ['gh', 'release', 'create'] for args in self.mutations()))

    def test_changed_upload_assets_prevent_publication(self):
        self.corrupt_after_upload = True
        status, _, _ = self.invoke()
        self.assertNotEqual(status, 0)
        self.assertTrue(self.releases[0]['draft'])

    def test_tag_moving_during_upload_prevents_publication(self):
        self.move_source_after_upload = True
        status, _, _ = self.invoke()
        self.assertNotEqual(status, 0)
        self.assertTrue(self.releases[0]['draft'])

    def test_final_readback_failure_has_readonly_successful_publish_retry(self):
        self.fail_readback = True
        status, _, _ = self.invoke()
        self.assertNotEqual(status, 0)
        self.assertFalse(self.releases[0]['draft'])
        self.fail_readback = False
        self.calls = []
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual(self.mutations(), [])

    def test_published_retry_checks_exact_content_readonly_including_immutable(self):
        self.releases = [release(draft=False, immutable=True)]
        self.remote_assets()
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual(self.mutations(), [])
        baseline = copy.deepcopy(self.releases[0])
        for fields in ({'body': notes() + 'changed'}, {'name': 'wrong'}, {'prerelease': True},
                       {'tag_name': LEGACY}, {'published_at': None}):
            with self.subTest(fields=fields):
                self.releases[0] = {**baseline, **fields}
                self.assert_rejected_readonly()
        self.releases[0] = baseline
        self.assets[0]['digest'] = 'sha256:' + '0' * 64
        self.assert_rejected_readonly()
        self.assets.pop()
        self.assert_rejected_readonly()

    def test_changed_assets_after_publication_fail_readback_and_retry_without_repair(self):
        self.corrupt_after_publish = True
        status, _, _ = self.invoke()
        self.assertNotEqual(status, 0)
        self.assertFalse(self.releases[0]['draft'])
        self.calls = []
        self.assert_rejected_readonly()

    def test_no_digest_uses_bounded_binary_download_without_staging(self):
        self.releases = [release(draft=False)]
        self.remote_assets(digest=False)
        status, _, error = self.invoke()
        self.assertEqual(status, 0, error)
        self.assertEqual(self.mutations(), [])
        self.assertEqual(sum('-H' in args for args, _ in self.calls), 4)
        self.downloads[self.assets[0]['id']] += b'oversize'
        self.assert_rejected_readonly()
        self.assertTrue(self.binary_responses[-1].killed)
        self.assertTrue(self.binary_responses[-1].stdout.closed)

    def test_missing_digest_download_failure_or_changed_content_fails_closed(self):
        self.releases = [release(draft=False)]
        self.remote_assets(digest=False)
        self.fail_download = True
        self.assert_rejected_readonly()
        self.fail_download = False
        self.downloads[self.assets[0]['id']] = b'0' * self.assets[0]['size']
        self.assert_rejected_readonly()

    def test_stalled_asset_download_is_bounded_and_child_is_cleaned(self):
        self.releases = [release(draft=False)]
        self.remote_assets(digest=False)
        self.stall_download = True
        with patch.object(publish, 'DOWNLOAD_TIMEOUT', 0.01):
            error = self.assert_rejected_readonly()
        self.assertIn('download timed out', error)
        self.assertEqual(len(self.binary_responses), 1)
        response = self.binary_responses[0]
        self.assertTrue(response.killed)
        self.assertTrue(response.stdout.closed)
        self.assertIsNone(response.writer)

    def test_malformed_asset_lists_and_duplicate_assets_are_rejected(self):
        self.releases = [release(draft=False)]
        self.remote_assets()
        for raw in ('null', '{}', '[]', '[{}]', '[null]', '[] trailing', '[]\n{}', json.dumps([self.assets[0], self.assets[0]])):
            with self.subTest(raw=raw):
                self.asset_raw = raw
                self.assert_rejected_readonly()
        self.asset_raw = UNSET
        self.assets[0]['digest'] = 'unreadable'
        self.assert_rejected_readonly()


if __name__ == '__main__':
    unittest.main(verbosity=2)
