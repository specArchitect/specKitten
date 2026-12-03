#!/usr/bin/env python3
"""Check generated version labels without builds, application launches or GitHub."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


class ReleaseMetadataTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix='release-metadata-')
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        (self.root / 'scripts').mkdir()
        self.script = self.root / 'scripts/release-metadata.py'
        shutil.copyfile(ROOT / 'scripts/release-metadata.py', self.script)
        (self.root / 'README.md').write_text('[![Tests and build](placeholder)](placeholder)\n')
        self.inputs('0.22.1', '1.7.3')

    def inputs(self, version, upstream):
        (self.root / 'VERSION').write_text(version + '\n')
        (self.root / 'io.github.specarchitect.speckitten.metainfo.xml').write_text(
            f'<component><releases><release version="{upstream}"/></releases></component>')

    def run_script(self, *args):
        return subprocess.run(['python3', str(self.script), *args], text=True, capture_output=True)

    def test_versions_and_tag_are_derived(self):
        result = self.run_script('--write')
        self.assertEqual(result.returncode, 0, result.stderr)
        values = json.loads(result.stdout)
        self.assertEqual(values['tag'], 'v0.22.1+upstream.1.7.3')
        self.assertEqual(values['legacy_tag'], 'v0.22.1')
        self.assertEqual(values['title'], '0.22.1 (upstream 1.7.3)')
        image = ET.parse(self.root / 'branding/release.svg').getroot()
        self.assertEqual(image.find('{http://www.w3.org/2000/svg}title').text,
                         'release: 0.22.1 (upstream 1.7.3)')
        self.assertEqual(self.run_script('--check').returncode, 0)
        readme = (self.root / 'README.md').read_text()
        self.assertIn('release-validated.yml/badge.svg?branch=v0.22.1%2Bupstream.1.7.3&event=push', readme)
        self.assertNotIn('tests-passing', readme)

    def test_metadata_change_requires_badge_refresh(self):
        self.assertEqual(self.run_script('--write').returncode, 0)
        self.inputs('2.3.4', '5.6.7')
        stale = self.run_script('--check')
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn('badge is stale', stale.stderr)
        result = self.run_script('--write')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['tag'], 'v2.3.4+upstream.5.6.7')
        self.assertEqual(self.run_script('--check').returncode, 0)

    def test_missing_badge_is_rejected_without_writing(self):
        self.assertNotEqual(self.run_script('--check').returncode, 0)
        self.assertFalse((self.root / 'branding/release.svg').exists())

    def test_static_or_wrong_tag_workflow_badge_is_not_earned_status(self):
        self.assertEqual(self.run_script('--write').returncode, 0)
        readme = self.root / 'README.md'
        good = readme.read_text()
        for bad in (good.replace('%2Bupstream.', '+upstream.'), good.replace('v0.22.1', 'v0.22.0'),
                    good.replace('release-validated.yml', 'release.yml'),
                    good + '![Tests](https://img.shields.io/badge/tests-passing-brightgreen)\n'):
            readme.write_text(bad)
            self.assertNotEqual(self.run_script('--check').returncode, 0)
        readme.write_text(good)
        self.assertEqual(self.run_script('--check').returncode, 0)

    def test_invalid_version_inputs_are_rejected(self):
        for project, upstream in (('01.2.3', '1.2.3'), ('1.2', '1.2.3'),
                                  (' 1.2.3', '1.2.3'), ('1.2.3 ', '1.2.3'),
                                  ('1.2.3', ' 1.2.3'), ('1.2.3', '1.2.3 '),
                                  ('1.2.3', '1.02.3'), ('1.2.3', '')):
            with self.subTest(project=project, upstream=upstream):
                self.inputs(project, upstream)
                self.assertNotEqual(self.run_script('--write').returncode, 0)

    def test_missing_and_malformed_metainfo_are_rejected(self):
        path = self.root / 'io.github.specarchitect.speckitten.metainfo.xml'
        for contents in ('<component/>', '<component'):
            path.write_text(contents)
            self.assertNotEqual(self.run_script('--write').returncode, 0)
        path.unlink()
        self.assertNotEqual(self.run_script('--write').returncode, 0)


if __name__ == '__main__':
    unittest.main()
