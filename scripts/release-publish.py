#!/usr/bin/env python3
"""Check a tagged release, or publish its verified same-run build artifacts."""

import argparse
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
FETCH = ['git', '-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential',
         'fetch', '--no-tags', 'origin']
DOWNLOAD_TIMEOUT = 60
PRIVATE_TEXT = re.compile(r'AGENTS\.md|FEATURES\.md|internal/|docs/|§|\bSPEC\b|user (?:directive|report|issue|screenshot)|verif(?:ied|iable)|build-[123]|Option [AB]|REMOVE before|cost us|unauthorized', re.I)


def check_public_text(root, paths=None):
    """Check release-facing text, optionally selecting from a supplied Git listing."""
    root = Path(root)
    names = ('README.md', 'CHANGELOG.md', 'io.github.specarchitect.speckitten.yml',
             'io.github.specarchitect.speckitten.vanilla.yml')
    if paths is None:
        paths = [*names, *(path.relative_to(root).as_posix()
                          for pattern in ('*.patch', 'extended/*.patch', 'extended/*.md')
                          for path in sorted(root.glob(pattern)))]
    checked = 0
    for path in paths:
        if (path in names or ('/' not in path and path.endswith('.patch'))
                or (path.startswith('extended/') and path.endswith(('.patch', '.md')))):
            try:
                text = (root / path).read_text(encoding='utf-8')
            except (OSError, UnicodeError):
                raise ValueError(f'Cannot read publishable text: {path}') from None
            if PRIVATE_TEXT.search(text):
                raise ValueError(f'private workflow text remains: {path}')
            checked += 1
    if checked < 2:
        raise ValueError('Too few first-party text files checked')
    return checked


def command(args, *, input=None):
    # Do not echo command output, configuration or credentials on failure.
    return subprocess.run(args, cwd=ROOT, input=input, text=True, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600).stdout


def api(repo, endpoint, payload=None, *, method='PATCH'):
    args = ['gh', 'api']
    if payload is not None:
        args += ['--method', method]
    args += [f'repos/{repo}/{endpoint}']
    if payload is not None:
        args += ['--input', '-']
    return json.loads(command(args, input=json.dumps(payload) if payload is not None else None))


def paginated(repo, endpoint):
    # --jq emits each page separately on Debian's gh 2.46 as well as newer gh;
    # --slurp is unavailable there. Validate every page before returning items.
    remaining = command(['gh', 'api', '--paginate', '--jq', '.',
                         f'repos/{repo}/{endpoint}?per_page=100']).lstrip(' \t\r\n')
    pages, decoder = [], json.JSONDecoder()
    while remaining:
        page, end = decoder.raw_decode(remaining)
        if not isinstance(page, list):
            raise ValueError(f'Unreadable {endpoint} list')
        pages.append(page)
        remaining = remaining[end:].lstrip(' \t\r\n')
    if not pages:
        raise ValueError(f'Unreadable {endpoint} list')
    return [item for page in pages for item in page]


def release_fields(release):
    if (not isinstance(release, dict)
            or type(release.get('id')) is not int or release['id'] <= 0
            or not isinstance(release.get('tag_name'), str) or not release['tag_name']
            or type(release.get('draft')) is not bool
            or type(release.get('prerelease')) is not bool):
        raise ValueError('Unreadable release metadata')


def publication_date(release):
    if not isinstance(release.get('published_at'), str):
        raise ValueError('Unreadable release publication date')
    value = datetime.fromisoformat(release['published_at'].replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('Unreadable release publication date')
    return value


def matching_release(releases, tags):
    for release in releases:
        release_fields(release)
    matching = [release for release in releases if release['tag_name'] in tags]
    if len(matching) > 1:
        raise ValueError('Ambiguous matching releases')
    return matching[0] if matching else None


def verify_source(tag, source):
    command([*FETCH, 'refs/heads/main'])
    head = command(['git', 'rev-parse', 'HEAD']).strip()
    main = command(['git', 'rev-parse', 'FETCH_HEAD^{commit}']).strip()
    if head != source or main != source:
        raise ValueError('Source commit does not match checked-out source and remote main')
    command([*FETCH, f'refs/tags/{tag}'])
    if command(['git', 'rev-parse', 'FETCH_HEAD^{commit}']).strip() != source:
        raise ValueError('Remote release tag does not match source commit')


def candidate(allow_published):
    check_public_text(ROOT)
    tag, repo, source, run_id = (os.environ[key] for key in
                               ('TAG', 'GH_REPO', 'GITHUB_SHA', 'GITHUB_RUN_ID'))
    if not os.environ.get('GH_TOKEN'):
        raise ValueError('GH_TOKEN is required')
    if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+', repo)
            or repo.rsplit('/', 1)[-1] in ('.', '..')
            or not re.fullmatch(r'[0-9a-f]{40}', source)
            or not re.fullmatch(r'[1-9][0-9]*', run_id)):
        raise ValueError('Invalid repository, source commit or workflow run ID')
    metadata = json.loads(command([sys.executable, str(ROOT / 'scripts/release-metadata.py'), '--check']))
    if tag != metadata['tag']:
        raise ValueError('Tag does not match canonical release metadata')
    version, legacy_tag = metadata['version'], metadata['legacy_tag']
    entries = re.findall(
        r'(?ms)^## \[' + re.escape(version) + r'\] - \d{4}-\d{2}-\d{2}\n.*?(?=^## |\Z)',
        (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'),
    )
    if len(entries) != 1 or not re.search(r'^- \S', entries[0], re.M):
        raise ValueError('Missing or ambiguous dated changelog entry or release notes')
    date.fromisoformat(entries[0].splitlines()[0].rsplit(' - ', 1)[1])
    verify_source(tag, source)
    releases = paginated(repo, 'releases')
    matching_tags = {tag, legacy_tag}
    existing = matching_release(releases, matching_tags)
    if existing is not None:
        if type(existing.get('immutable')) is not bool:
            raise ValueError('Unreadable release mutability')
        if ((existing['draft'] and existing['immutable'])
                or (not existing['draft'] and not allow_published)):
            raise ValueError('Matching release is not a readable mutable draft')
    published = [release for release in releases
                 if release['tag_name'] not in matching_tags and not release['draft'] and not release['prerelease']]
    previous = max(published, key=publication_date, default={}).get('tag_name', '')
    notes = entries[0].rstrip()
    notes += (f'\n\n**Source**: [Manifests, patches and build instructions]'
              f'(https://github.com/{repo}/tree/{tag}#building-from-source).')
    notes += (f'\n\n**Full Changelog**: https://github.com/{repo}/compare/{previous}...{tag}'
              if previous else '\n\n**First release.**')
    return metadata, repo, source, run_id, notes + '\n', existing


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def artifacts(directory, metadata, source, run_id):
    expected_names, files = set(), {}
    for flavor, branch in (('vanilla', 'main'), ('extended', 'extended')):
        bundle = f'specKitten-{metadata["upstream_version"]}-{flavor}-{metadata["version"]}.flatpak'
        checksum = bundle + '.sha256'
        record_names = (f'release-{flavor}.json', f'sandbox-{flavor}.json')
        for name in (bundle, checksum, *record_names):
            path = directory / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f'Missing or invalid artifact: {name}')
            expected_names.add(name)
        digest = sha256(directory / bundle)
        if (directory / checksum).read_bytes() != f'{digest}  {bundle}\n'.encode():
            raise ValueError(f'Checksum does not match bundle: {flavor}')
        build, smoke = (json.loads((directory / name).read_text(encoding='utf-8')) for name in record_names)
        common = {'flavor': flavor, 'source_commit': source, 'source_tag': metadata['tag'],
                  'workflow_run_id': run_id, 'ref': f'app/io.github.specarchitect.speckitten/x86_64/{branch}',
                  'bundle_sha256': digest}
        gates = {'source_branch': 'main', 'bundle': bundle, 'checksum': checksum,
                 'project_version': metadata['version'], 'upstream_version': metadata['upstream_version'],
                 'fresh_bundle': True, 'marker_gates': 'passed', 'typecheck': 'passed',
                 'upstream_endpoint_absent': True, 'build_export_bundle_binary_parity': True}
        for record, required in ((build, {**common, **gates}),
                                 (smoke, {**common, 'passed': True, 'private_state_removed': True,
                                          'cleanup_errors': []})):
            if not isinstance(record, dict) or any(
                    type(record.get(key)) is not type(value) or record[key] != value
                    for key, value in required.items()):
                raise ValueError(f'Artifact provenance or required gates do not match: {flavor}')
        if (not isinstance(build.get('commit'), str) or not re.fullmatch(r'[0-9a-f]{64}', build['commit'])
                or smoke.get('commit') != build['commit']
                or not isinstance(build.get('binary_sha256'), str)
                or not re.fullmatch(r'[0-9a-f]{64}', build['binary_sha256'])):
            raise ValueError(f'Invalid binary or OSTree identity: {flavor}')
        for name in (bundle, checksum):
            path = directory / name
            files[name] = (path, path.stat().st_size, digest if name == bundle else sha256(path))
    for path in directory.iterdir():
        if path.name not in expected_names and (
                path.is_symlink() or not path.is_file()
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*\.(log|png)', path.name)):
            raise ValueError('Unexpected files in release artifact directory')
    return files


def read_release(repo, release_id, metadata, notes, *, draft):
    release = api(repo, f'releases/{release_id}')
    release_fields(release)
    if (release['id'] != release_id or release['tag_name'] != metadata['tag']
            or release.get('name') != metadata['title'] or release.get('body') != notes
            or release['draft'] is not draft or release['prerelease'] is not False
            or type(release.get('immutable')) is not bool or (draft and release['immutable'])):
        raise ValueError('Release readback does not match intended tag, notes, title or status')
    if not draft:
        publication_date(release)


def read_assets(repo, release_id, files):
    assets = paginated(repo, f'releases/{release_id}/assets')
    names, ids = set(), set()
    for asset in assets:
        if (not isinstance(asset, dict) or type(asset.get('id')) is not int or asset['id'] <= 0
                or not isinstance(asset.get('name'), str) or not asset['name']
                or type(asset.get('size')) is not int or asset['size'] < 0
                or asset.get('state') not in ('uploaded', 'starter')
                or asset['name'] in names or asset['id'] in ids):
            raise ValueError('Unreadable or ambiguous release assets')
        names.add(asset['name'])
        ids.add(asset['id'])
    if names - set(files):
        raise ValueError('Unexpected release asset names; refusing to remove unrelated assets')
    return assets


def asset_matches(repo, asset, expected):
    _, size, digest = expected
    if asset['state'] != 'uploaded' or asset['size'] != size:
        return False
    remote_digest = asset.get('digest')
    if remote_digest is not None:
        if not isinstance(remote_digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', remote_digest):
            raise ValueError('Unreadable remote asset digest')
        return remote_digest == f'sha256:{digest}'
    # Older uploads may have no reported digest. Bound both the binary API
    # read and its deadline, keep it in memory, and never stage a download.
    args = ['gh', 'api', f'repos/{repo}/releases/assets/{asset["id"]}',
            '-H', 'Accept: application/octet-stream']
    with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        try:
            deadline = time.monotonic() + DOWNLOAD_TIMEOUT
            content = bytearray()
            with selectors.DefaultSelector() as ready:
                ready.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not ready.select(remaining):
                        raise ValueError('Remote asset download timed out')
                    chunk = os.read(process.stdout.fileno(), min(1024 * 1024, size + 1 - len(content)))
                    if not chunk:
                        break
                    content.extend(chunk)
                    if len(content) > size:
                        raise ValueError('Remote asset download has an unexpected size')
            if len(content) != size:
                raise ValueError('Remote asset download has an unexpected size')
            if process.wait(timeout=max(0, deadline - time.monotonic())) != 0:
                raise ValueError('Remote asset download failed')
        except BaseException:
            process.kill()
            process.wait()
            raise
    return hashlib.sha256(content).hexdigest() == digest


def verify_assets(repo, release_id, files):
    assets = read_assets(repo, release_id, files)
    if {asset['name'] for asset in assets} != set(files):
        raise ValueError('Release asset set is incomplete or unexpected')
    for asset in assets:
        if not asset_matches(repo, asset, files[asset['name']]):
            raise ValueError(f'Remote asset size or digest does not match: {asset["name"]}')


def publish(directory, values):
    metadata, repo, source, run_id, notes, existing = values
    files = artifacts(directory, metadata, source, run_id)
    if existing is not None and not existing['draft']:
        # A Publish-only retry after a failed final readback is strictly read-only.
        read_release(repo, existing['id'], metadata, notes, draft=False)
        verify_assets(repo, existing['id'], files)
        verify_source(metadata['tag'], source)
        return
    # GitHub draft writes must keep the canonical tag explicit, including the
    # final publish. Use the creation response ID, not a second list lookup.
    draft_fields = {'tag_name': metadata['tag'], 'name': metadata['title'], 'body': notes,
                    'draft': True, 'prerelease': False}
    if existing is None:
        existing = api(repo, 'releases', {**draft_fields, 'target_commitish': source}, method='POST')
        release_fields(existing)
        if (any(type(existing.get(key)) is not type(value) or existing.get(key) != value
                for key, value in draft_fields.items()) or existing.get('immutable') is not False):
            raise ValueError('Created release is not the intended mutable draft')
    else:
        current = api(repo, f'releases/{existing["id"]}')
        release_fields(current)
        if (current['id'] != existing['id'] or current['tag_name'] != existing['tag_name']
                or current['draft'] is not True or current.get('immutable') is not False):
            raise ValueError('Intended draft changed before refresh')
        read_assets(repo, existing['id'], files)
        api(repo, f'releases/{existing["id"]}', draft_fields)
    release_id = existing['id']
    read_release(repo, release_id, metadata, notes, draft=True)
    retained = set()
    for asset in read_assets(repo, release_id, files):
        if asset_matches(repo, asset, files[asset['name']]):
            retained.add(asset['name'])
        else:
            command(['gh', 'api', '--method', 'DELETE', f'repos/{repo}/releases/assets/{asset["id"]}'])
    missing = [str(path) for name, (path, _, _) in files.items() if name not in retained]
    if missing:
        command(['gh', 'release', 'upload', metadata['tag'], '--repo', repo, *missing])
    read_release(repo, release_id, metadata, notes, draft=True)
    verify_assets(repo, release_id, files)
    verify_source(metadata['tag'], source)
    api(repo, f'releases/{release_id}', {**draft_fields, 'draft': False})
    read_release(repo, release_id, metadata, notes, draft=False)
    verify_assets(repo, release_id, files)
    verify_source(metadata['tag'], source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='mode', required=True)
    subparsers.add_parser('check', help='read-only checks before building')
    subparsers.add_parser('publish', help='publish verified build artifacts').add_argument('artifact_directory', type=Path)
    args = parser.parse_args()
    try:
        values = candidate(allow_published=args.mode == 'publish')
        if args.mode == 'publish':
            publish(args.artifact_directory.resolve(), values)
    except subprocess.CalledProcessError as error:
        if Path(error.cmd[0]).name == 'git' and 'detected dubious ownership' in (error.stderr or ''):
            parser.exit(1, 'release: Git rejected checkout ownership; trust only the exact job workspace\n')
        parser.exit(1, f'release: {Path(error.cmd[0]).name} command failed\n')
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f'release: {error}\n')
    print('Release checks passed' if args.mode == 'check' else 'Published release verified')


if __name__ == '__main__':
    main()
