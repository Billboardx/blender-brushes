"""Run without Blender: release validation, package safety, install/rollback."""
import ast
import importlib.util
import io
import json
from pathlib import Path
import queue
import re
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('sl_updater', ROOT / 'string_lights_brush/updater.py')
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
source = ROOT / 'string_lights_brush/__init__.py'
tree = ast.parse(source.read_text(encoding='utf-8'))
functions = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)
                            and node.name in {'repository_slug', 'fetch_release'}], type_ignores=[])
namespace = dict(re=re, urllib=urllib, updater=updater, bl_info={'version': (1, 3, 0)}, BLENDER_VERSION=(4, 2, 9))
exec(compile(functions, str(source), 'exec'), namespace)


def package_bytes(version=(1, 4, 0), extra=None, minimum=(4, 2, 0)):
    output = io.BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('string_lights_brush/__init__.py', 'bl_info = ' + repr({'version': version, 'blender': minimum}))
        archive.writestr('string_lights_brush/updater.py', '# updater')
        if extra:
            archive.writestr(*extra)
    return output.getvalue()


class UpdateTests(unittest.TestCase):
    def test_repository_urls(self):
        parse = namespace['repository_slug']
        self.assertEqual(parse('https://github.com/Billboardx/blender-brushes.git'), 'Billboardx/blender-brushes')
        for suffix in ('', '/', '.git', '.git/'):
            self.assertEqual(parse('https://github.com/owner/repo' + suffix), 'owner/repo')
        for value in ('http://github.com/o/r', 'https://github.com.evil/o/r',
                      'https://github.com/o/r/releases', 'https://github.com/../r', ''):
            with self.assertRaises(ValueError):
                parse(value)

    def test_versions_and_missing_assets(self):
        for tag in ('v1.3.0', 'v1.2.0'):
            with patch.object(updater, 'read_url', return_value=json.dumps({'tag_name': tag}).encode()):
                self.assertIsNone(updater.latest_release('owner/repo', (1, 3, 0)))
        for release in ({'tag_name': 'v2.0.0-beta'}, {'tag_name': 'v1.4.0'}):
            with patch.object(updater, 'read_url', return_value=json.dumps(release).encode()):
                with self.assertRaises(ValueError):
                    updater.latest_release('owner/repo', (1, 3, 0))

    def test_download_and_checksum(self):
        release = {'tag_name': 'v1.4.0', 'assets': [{'name': 'string_lights_brush.zip',
                   'browser_download_url': 'https://github.com/owner/repo/releases/download/v1.4.0/string_lights_brush.zip'}]}
        with patch.object(updater, 'read_url', side_effect=[json.dumps(release).encode(), package_bytes()]):
            result = updater.download_update('owner/repo', (1, 3, 0), (4, 2, 9))
            self.assertEqual(result['version'], (1, 4, 0))
            self.assertIn('__init__.py', result['files'])
        release['assets'][0]['digest'] = 'sha256:wrong'
        with patch.object(updater, 'read_url', side_effect=[json.dumps(release).encode(), package_bytes()]):
            with self.assertRaisesRegex(ValueError, 'checksum'):
                updater.download_update('owner/repo', (1, 3, 0), (4, 2, 9))

    def test_bad_packages(self):
        for content in (package_bytes(extra=('../outside.py', '')), package_bytes(version=(1, 5, 0)),
                        package_bytes(minimum=(5, 0, 0)), package_bytes(extra=('string_lights_brush/bad.py', 'syntax error!'))):
            with self.assertRaises((ValueError, SyntaxError)):
                updater.unpack_package(content, (1, 4, 0), (4, 2, 9))

    def test_install_and_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            destination = Path(root) / 'string_lights_brush'
            destination.mkdir()
            (destination / '__init__.py').write_text('old')
            transaction = updater.install_files(destination, {'__init__.py': b'new'})
            self.assertEqual((destination / '__init__.py').read_text(), 'new')
            updater.rollback(transaction)
            self.assertEqual((destination / '__init__.py').read_text(), 'old')
            with self.assertRaises(ValueError):
                updater.install_files(destination, {'../escape.py': b'bad'})
            self.assertEqual((destination / '__init__.py').read_text(), 'old')

    def test_network_failures(self):
        for error, expected in [(urllib.error.HTTPError('url', 404, 'missing', {}, None), 'No published release'),
                                (urllib.error.HTTPError('url', 403, 'limited', {}, None), 'HTTP 403'),
                                (TimeoutError(), 'connection')]:
            with patch.object(updater, 'download_update', side_effect=error):
                results = queue.Queue()
                namespace['fetch_release']('owner/repo', results)
                package, message = results.get_nowait()
                self.assertIsNone(package)
                self.assertIn(expected, message)


if __name__ == '__main__':
    unittest.main()
