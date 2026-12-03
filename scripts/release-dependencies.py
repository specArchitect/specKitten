#!/usr/bin/env python3
"""Install hosted prerequisites, recovering exact APT-selected files from official sources."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener


class OfficialRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        check_url(newurl)
        return super().redirect_request(request, fp, code, message, headers, newurl)


def check_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.hostname not in ('api.launchpad.net', 'launchpad.net', 'launchpadlibrarian.net',
                                       'archive.ubuntu.com', 'security.ubuntu.com',
                                       'deb.debian.org', 'security.debian.org', 'ftp.debian.org')):
        raise ValueError('fallback must use an official HTTPS source')


def response(url):
    check_url(url)
    return build_opener(OfficialRedirects()).open(url, timeout=45)


def manifest(text):
    files, names = {}, set()
    for line in text.splitlines():
        if not line.startswith("'"):
            continue
        fields = shlex.split(line)
        if len(fields) != 4:
            raise ValueError('invalid APT download manifest')
        uri, name, size, digest = fields
        if (not re.fullmatch(r'[A-Za-z0-9+.%~:_-]+\.deb', name)
                or not size.isdecimal() or int(size) <= 0
                or not re.fullmatch(r'SHA256:[a-f0-9]{64}', digest)):
            raise ValueError('APT download requires a safe filename, size and SHA-256')
        key = unquote(uri)
        if key in files or name in names:
            raise ValueError('duplicate APT package URI')
        names.add(name)
        files[key] = dict(uri=uri, name=name, size=int(size), sha256=digest[7:])
    return files


def source(item, text):
    matches = []
    architecture = unquote(item['name'])[:-4].rsplit('_', 2)[-1]
    for paragraph in text.split('\n\n'):
        fields = dict(line.split(': ', 1) for line in paragraph.splitlines() if ': ' in line)
        base = fields.get('Repo-URI', '')
        if (fields.get('Trusted') == 'yes' and base.endswith('/')
                and unquote(item['uri']).startswith(unquote(base))
                and (architecture == 'all' or fields.get('Architecture') == architecture)):
            matches.append(fields)
    if not matches:
        raise ValueError('failed package has no matching authenticated APT index')
    matches.sort(key=lambda fields: len(fields['Repo-URI']), reverse=True)
    if len(matches) == 1:
        return matches[0]
    # Several suites may share one archive base. Select the index containing
    # this exact planned file, not whichever suite APT happened to list first.
    for index in matches:
        try:
            contents = subprocess.check_output(['/usr/lib/apt/apt-helper', 'cat-file', index['Filename']],
                                               text=True, timeout=60)
        except (KeyError, OSError, subprocess.SubprocessError):
            raise ValueError('cannot inspect the authenticated APT index') from None
        for paragraph in contents.split('\n\n'):
            record = dict(line.split(': ', 1) for line in paragraph.splitlines()
                          if line.startswith(('Filename: ', 'SHA256: ', 'Size: ')))
            if (unquote(index['Repo-URI'] + record.get('Filename', '')) == unquote(item['uri'])
                    and record.get('SHA256') == item['sha256'] and record.get('Size') == str(item['size'])):
                return index
    raise ValueError('no authenticated APT index matches the exact download size/SHA-256')


def alternatives(item):
    uri = urlsplit(item['uri'])
    if uri.scheme not in ('http', 'https') or uri.username or uri.password or uri.query or uri.fragment:
        raise ValueError('no public fallback for credential-bearing or parameterized sources')
    if uri.hostname in ('ppa.launchpadcontent.net', 'ppa.launchpad.net'):
        match = re.fullmatch(r'/([A-Za-z0-9+.-]+)/([A-Za-z0-9+.-]+)/ubuntu/(pool/.+\.deb)', unquote(uri.path))
        if not match:
            raise ValueError('unrecognized Launchpad PPA package path')
        owner, archive, _ = match.groups()
        name, version, _ = unquote(item['name'])[:-4].split('_')
        index = item['source']
        series = index.get('Codename', '')
        index_arch = index.get('Architecture', '')
        if not re.fullmatch(r'[a-z0-9-]+', series) or not re.fullmatch(r'[a-z0-9-]+', index_arch):
            raise ValueError('authenticated APT index lacks a valid series/architecture')
        api = f'https://api.launchpad.net/devel/~{owner}/+archive/ubuntu/{archive}'
        series_url = f'https://api.launchpad.net/devel/ubuntu/{series}/{index_arch}'
        query = urlencode(dict({'ws.op': 'getPublishedBinaries'}, binary_name=name,
                               exact_match='true', version=version,
                               distro_arch_series=series_url))
        url, seen, publications = api + '?' + query, set(), set()
        while url:
            if url in seen or not url.startswith(api + '?'):
                raise ValueError('invalid Launchpad pagination')
            seen.add(url)
            with response(url) as stream:
                listing = json.loads(stream.read(2 * 1024 * 1024))
            if not isinstance(listing, dict) or not isinstance(listing.get('entries'), list):
                raise ValueError('unreadable exact-version Launchpad lookup')
            for entry in listing['entries']:
                if not isinstance(entry, dict):
                    raise ValueError('unreadable Launchpad binary record')
                if (entry.get('binary_package_name') != name or entry.get('binary_package_version') != version
                        or entry.get('distro_arch_series_link') != series_url or entry.get('archive_link') != api):
                    raise ValueError('Launchpad binary does not match the authenticated APT selection')
                if entry.get('status') not in ('Published', 'Superseded'):
                    continue
                publication = entry.get('self_link', '')
                if not re.fullmatch(re.escape(api) + r'/\+binarypub/[0-9]+', publication):
                    raise ValueError('unrecognized Launchpad binary publication')
                publications.add(publication)
            url = listing.get('next_collection_link')
        filename = unquote(uri.path.rsplit('/', 1)[-1])
        urls = set()
        for publication in sorted(publications):
            with response(publication + '?ws.op=binaryFileUrls&include_meta=true') as stream:
                files = json.loads(stream.read(2 * 1024 * 1024))
            if not isinstance(files, list):
                raise ValueError('unreadable original Launchpad file listing')
            for file in files:
                if not isinstance(file, dict) or not isinstance(file.get('url'), str):
                    raise ValueError('unreadable original Launchpad file')
                expected = f'https://launchpad.net/~{owner}/+archive/ubuntu/{archive}/+files/' + quote(filename, safe='')
                if unquote(file['url']) != unquote(expected):
                    continue
                if file.get('sha256') != item['sha256'] or file.get('size') != item['size']:
                    raise ValueError('original Launchpad file disagrees with signed APT size/SHA-256')
                urls.add(file['url'])
        if not urls:
            raise ValueError('exact APT-selected PPA binary has no matching original file')
        return sorted(urls)
    if (uri.hostname == 'archive.ubuntu.com' or uri.hostname == 'security.ubuntu.com'
            or (uri.hostname or '').endswith('.archive.ubuntu.com')):
        if (item['source'].get('Origin') != 'Ubuntu' or item['source'].get('Label') != 'Ubuntu'
                or not uri.path.startswith('/ubuntu/pool/') or '..' in uri.path.split('/')):
            raise ValueError('unrecognized Ubuntu archive package path')
        return [f'https://{host}{uri.path}' for host in ('archive.ubuntu.com', 'security.ubuntu.com')
                if f'https://{host}{uri.path}' != item['uri']]
    if uri.hostname in ('deb.debian.org', 'security.debian.org', 'ftp.debian.org'):
        if (item['source'].get('Origin') not in ('Debian', 'Debian Backports') or '..' in uri.path.split('/')
                or not uri.path.startswith(('/debian/pool/', '/debian-security/pool/'))):
            raise ValueError('unrecognized Debian archive package path')
        hosts = ('deb.debian.org', 'security.debian.org') if uri.path.startswith('/debian-security/') else ('deb.debian.org', 'ftp.debian.org')
        return [f'https://{host}{uri.path}' for host in hosts if f'https://{host}{uri.path}' != item['uri']]
    raise ValueError('no authoritative alternate is configured for this package source')


def recover(item, directory):
    errors = []
    target = directory / item['name']
    for url in alternatives(item):
        try:
            digest, size = hashlib.sha256(), 0
            with response(url) as stream, target.open('xb') as output:
                while chunk := stream.read(65536):
                    size += len(chunk)
                    if size > item['size']:
                        raise ValueError('download exceeds signed APT size')
                    output.write(chunk)
                    digest.update(chunk)
            if size != item['size'] or digest.hexdigest() != item['sha256']:
                raise ValueError('download does not match signed APT size/SHA-256')
            print('Recovered exact APT package: ' + item['name'], flush=True)
            return target
        except (OSError, ValueError) as error:
            target.unlink(missing_ok=True)
            errors.append(str(error))
    raise RuntimeError(item['name'] + ': ' + '; '.join(errors))


def apt(args):
    command = ([] if os.getuid() == 0 else ['sudo']) + [
        'apt-get', '--yes', '--no-install-recommends', '--no-remove',
        '-o', 'APT::Get::AllowUnauthenticated=false',
        '-o', 'Acquire::AllowInsecureRepositories=false',
        '-o', 'Acquire::AllowDowngradeToInsecureRepositories=false',
        '-o', 'Dir::Cache::archives=/var/cache/apt/archives/',
        '-o', 'Acquire::ForceHash=sha256', *args]
    result = subprocess.run(command, env={**os.environ, 'LC_ALL': 'C'}, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1200)
    print(result.stdout, end='', flush=True)
    return result


def install(packages, scratch):
    if not packages or any(not re.fullmatch(r'[a-z0-9][a-z0-9+.-]*', name) for name in packages):
        raise ValueError('expected prerequisite package names, not APT options or version overrides')
    planned = apt(['--print-uris', '--download-only', 'install', *packages])
    if planned.returncode:
        raise RuntimeError('APT could not resolve the prerequisite transaction')
    files = manifest(planned.stdout)
    primary = apt(['install', *packages])
    if primary.returncode == 0:
        return
    # APT authenticates the selected transaction before fetching. Never recover
    # solver/authentication failures, or fetch files absent from that frozen plan.
    failed = {unquote(uri) for uri in re.findall(r'(?m)^E: Failed to fetch (\S+)', primary.stdout)}
    if not failed or not failed <= files.keys() or re.search(r'(?i)unauthenticated|cannot be authenticated', primary.stdout):
        raise RuntimeError('APT failed outside recoverable package delivery; no fallback attempted')
    indexes = subprocess.check_output(['apt-get', 'indextargets', 'Identifier: Packages', 'Trusted: yes'],
                                      text=True, env={**os.environ, 'LC_ALL': 'C'}, timeout=60)
    ready, failures = [], []
    for uri in sorted(failed):
        try:
            files[uri]['source'] = source(files[uri], indexes)
            ready.append(uri)
        except ValueError as error:
            failures.append(files[uri]['name'] + ': recovery blocked: ' + str(error))
    with tempfile.TemporaryDirectory(prefix='release-apt-', dir=scratch) as temporary:
        directory = Path(temporary)
        recovered = []
        with ThreadPoolExecutor(max_workers=4) as executor:
            jobs = [(uri, executor.submit(recover, files[uri], directory)) for uri in ready]
            for uri, job in jobs:
                try:
                    recovered.append(str(job.result()))
                except (OSError, ValueError, RuntimeError) as error:
                    failures.append(files[uri]['name'] + ': ' + str(error))
        if failures:
            raise RuntimeError('package source recovery failures:\n- ' + '\n- '.join(failures))
        for filename in recovered:
            # Keep normal APT repository authentication even on the recovered path;
            # explicit local-file installs would instead trust the file implicitly.
            subprocess.run(([] if os.getuid() == 0 else ['sudo']) + ['install', '--mode=0644', filename,
                            '/var/cache/apt/archives/' + Path(filename).name], check=True, timeout=30)
        if apt(['install', *packages]).returncode:
            raise RuntimeError('APT installation still failed after verified source recovery')


if __name__ == '__main__':
    try:
        if os.environ.get('GITHUB_ACTIONS') != 'true':
            raise RuntimeError('prerequisite installation is restricted to the hosted release runner')
        scratch = Path(os.environ.get('RELEASE_WORK') or os.environ['RUNNER_TEMP'])
        checkout = Path(__file__).resolve().parents[1]
        if (scratch.is_symlink() or not scratch.is_dir() or scratch.stat().st_uid != os.getuid()
                or scratch.resolve().is_relative_to(checkout)):
            raise RuntimeError('expected a runner-owned scratch directory')
        install(sys.argv[1:], scratch)
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit('Release dependency setup failed: ' + str(error))
