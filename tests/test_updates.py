"""Run without Blender: validate repository parsing and release-check outcomes."""
import ast
import json
from pathlib import Path
import queue
import re
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch

source = Path(__file__).resolve().parents[1] / 'string_lights_brush' / '__init__.py'
tree = ast.parse(source.read_text(encoding='utf-8'))
functions = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)
                            and node.name in {'repository_slug', 'fetch_release'}], type_ignores=[])
info = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == 'bl_info' for target in node.targets))
namespace = dict(re=re, json=json, urllib=urllib, bl_info=info)
exec(compile(functions, str(source), 'exec'), namespace)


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

    def test_versions(self):
        for tag, expected in [('v1.3.0', 'Update available'), ('v1.2.0', 'up to date'),
                              ('v1.0.0', 'up to date'), ('v2.0.0-beta', 'Release tag')]:
            with self.subTest(tag=tag), patch.object(urllib.request, 'urlopen') as request:
                request.return_value.__enter__.return_value.read.return_value = json.dumps({'tag_name': tag}).encode()
                results = queue.Queue()
                namespace['fetch_release']('owner/repo', results)
                self.assertIn(expected, results.get_nowait())

    def test_network_failures(self):
        for error, expected in [(urllib.error.HTTPError('url', 404, 'missing', {}, None), 'not found'),
                                (urllib.error.HTTPError('url', 403, 'limited', {}, None), 'HTTP 403'),
                                (TimeoutError(), 'connection')]:
            with self.subTest(error=error), patch.object(urllib.request, 'urlopen', side_effect=error):
                results = queue.Queue()
                namespace['fetch_release']('owner/repo', results)
                self.assertIn(expected, results.get_nowait())


if __name__ == '__main__':
    unittest.main()
