#!/usr/bin/env python3
"""Derive release labels, tags and the README badge from canonical metadata."""

import argparse
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


VERSION_PATTERN = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')


def metadata(root):
    version = (root / 'VERSION').read_bytes().decode('utf-8').rstrip('\n')
    release = ET.parse(root / 'io.github.specarchitect.speckitten.metainfo.xml').find('releases/release')
    upstream = release.get('version', '') if release is not None else ''
    if not VERSION_PATTERN.fullmatch(version) or not VERSION_PATTERN.fullmatch(upstream):
        raise ValueError('project and upstream versions must be MAJOR.MINOR.PATCH')
    label = f'{version} (upstream {upstream})'
    return {'version': version, 'upstream_version': upstream,
            'tag': f'v{version}+upstream.{upstream}', 'legacy_tag': f'v{version}',
            'label': label, 'title': f'specKitten {label}'}


def badge(label):
    left = 52
    right = len(label) * 7 + 16
    width = left + right
    message = escape(label)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" role="img" aria-label="release: {message}">
  <!-- Generated from VERSION and package metainfo by scripts/release-metadata.py. -->
  <title>release: {message}</title>
  <defs><clipPath id="round"><rect width="{width}" height="20" rx="3"/></clipPath></defs>
  <g clip-path="url(#round)">
    <rect width="{left}" height="20" fill="#555"/>
    <rect x="{left}" width="{right}" height="20" fill="#007ec6"/>
  </g>
  <g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">
    <text x="{left / 2:g}" y="14">release</text>
    <text x="{left + right / 2:g}" y="14" textLength="{right - 16}" lengthAdjust="spacingAndGlyphs">{message}</text>
  </g>
</svg>
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true', help='regenerate the local README badge')
    mode.add_argument('--check', action='store_true', help='reject a missing or stale README badge')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        values = metadata(root)
        path = root / 'branding/release.svg'
        expected = badge(values['label'])
        if args.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(expected, encoding='utf-8')
        elif args.check and (not path.is_file() or path.read_text(encoding='utf-8') != expected):
            raise ValueError('release badge is stale; run python3 scripts/release-metadata.py --write')
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f'release metadata: {error}\n')
    print(json.dumps(values))


if __name__ == '__main__':
    main()
