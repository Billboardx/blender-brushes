"""GitHub release downloads and transactional installation; no Blender calls here."""
import ast
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from zipfile import ZipFile

MAX_BYTES = 8 * 1024 * 1024
PACKAGE = 'string_lights_brush'


def read_url(url, limit=MAX_BYTES):
    request = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json',
                                                  'User-Agent': 'String-Lights-Brush-Updater'})
    with urllib.request.urlopen(request, timeout=20) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError('Download exceeds the add-on size limit')
    return content


def latest_release(slug, installed):
    release = json.loads(read_url('https://api.github.com/repos/' + slug + '/releases/latest', 1_000_000))
    tag = release.get('tag_name', '')
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', tag)
    if not match:
        raise ValueError('Release tag must use vMAJOR.MINOR.PATCH')
    version = tuple(map(int, match.groups()))
    if version <= installed:
        return None
    if release.get('draft') or release.get('prerelease'):
        raise ValueError('Only published stable releases can be installed')
    asset = next((item for item in release.get('assets', []) if item.get('name') == PACKAGE + '.zip'), None)
    if not asset:
        raise ValueError('New release has no string_lights_brush.zip asset')
    url = asset.get('browser_download_url', '')
    if not url.startswith('https://github.com/' + slug + '/releases/download/'):
        raise ValueError('Release download does not belong to the configured repository')
    return {'version': version, 'url': url, 'digest': asset.get('digest')}


def unpack_package(content, version, blender_version):
    files = {}
    total = 0
    with ZipFile(io.BytesIO(content)) as archive:
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            if ('\\' in entry.filename or path.is_absolute() or '..' in path.parts
                    or ':' in entry.filename or not path.parts or path.parts[0] != PACKAGE):
                raise ValueError('Unexpected path in add-on archive')
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Symlinks are not allowed in add-on archives')
            if entry.is_dir():
                continue
            if path.suffix != '.py' or '__pycache__' in path.parts:
                raise ValueError('Only Python source files are supported in this add-on package')
            relative = str(PurePosixPath(*path.parts[1:]))
            if relative in files:
                raise ValueError('Duplicate archive path')
            total += entry.file_size
            if total > MAX_BYTES:
                raise ValueError('Unpacked add-on is too large')
            data = archive.read(entry)
            ast.parse(data, filename=relative)
            files[relative] = data
    if '__init__.py' not in files or 'updater.py' not in files:
        raise ValueError('Incomplete add-on archive')
    tree = ast.parse(files['__init__.py'])
    info = next((ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                 and any(isinstance(target, ast.Name) and target.id == 'bl_info' for target in node.targets)), None)
    if not isinstance(info, dict) or tuple(info.get('version', ())) != tuple(version):
        raise ValueError('Archive version does not match the release tag')
    if tuple(info.get('blender', ())) > tuple(blender_version):
        raise ValueError('This update requires a newer Blender version')
    return files


def download_update(slug, installed, blender_version):
    release = latest_release(slug, installed)
    if release is None:
        return None
    content = read_url(release['url'])
    digest = release['digest']
    if digest:
        expected = 'sha256:' + hashlib.sha256(content).hexdigest()
        if digest != expected:
            raise ValueError('Release checksum does not match')
    return {'version': release['version'],
            'files': unpack_package(content, release['version'], blender_version)}


def install_files(directory, files):
    directory = Path(directory).resolve()
    root = Path(tempfile.mkdtemp(prefix='.string-lights-update-', dir=directory.parent)).resolve()
    staged, backup = root / 'new', root / 'backup'
    staged.mkdir()
    try:
        for name, content in files.items():
            destination = (staged / name).resolve()
            if not destination.is_relative_to(staged) or destination == staged:
                raise ValueError('Invalid install path')
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
        os.replace(directory, backup)
        try:
            os.replace(staged, directory)
        except Exception:
            os.replace(backup, directory)
            raise
    except Exception:
        shutil.rmtree(root)
        raise
    return directory, root


def rollback(transaction):
    directory, root = transaction
    os.replace(directory, root / 'failed')
    os.replace(root / 'backup', directory)
    shutil.rmtree(root)


def finish_install(transaction):
    _, root = transaction
    shutil.rmtree(root)
