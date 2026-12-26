"""Local installations. The launcher's exclusive lock spans validation and use."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import tempfile

from download import digest


def identity(group, dependencies, extra):
    spec = [1, group, platform.machine(), platform.mac_ver()[0],
            {name: data['sha256'] for name, data in dependencies.items()}, extra]
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def tree_hash(root):
    """Bind every installed file, mode and link. Never follow symlinks."""
    h = hashlib.sha256()

    def visit(folder):
        for item in sorted(os.scandir(folder), key=lambda entry: entry.name):
            mode = item.stat(follow_symlinks=False).st_mode
            h.update(os.fsencode(item.name) + b'\0' + str(mode).encode() + b'\0')
            if stat.S_ISLNK(mode):
                h.update(os.fsencode(os.readlink(item.path)) + b'\0')
            elif stat.S_ISDIR(mode):
                visit(item.path)
                h.update(b'\0')
            elif stat.S_ISREG(mode):
                h.update(digest(Path(item.path)).encode())
            else:
                raise ValueError('Unexpected object in tool installation')
    visit(root)
    return h.hexdigest()


def lookup(parent, key):
    # pip entry points reference the absolute prefix. Moving a cache must miss.
    prefix = parent/key[:24]
    marker = parent/(key[:24]+'.json')
    if (not prefix.is_dir() or prefix.is_symlink() or not marker.is_file()
            or marker.is_symlink()):
        return None
    try:
        data = json.loads(marker.read_bytes())
        if (isinstance(data, dict) and data.get('key') == key
                and data.get('path') == str(prefix.resolve())
                and data.get('tree') == tree_hash(prefix)):
            return prefix
    except (OSError, ValueError):
        pass
    return None


def install(parent, key, prepare):
    """Publish a receipt only after successful installation at its final path."""
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    prefix = parent/key[:24]
    marker = parent/(key[:24]+'.json')
    if parent.is_symlink() or prefix.is_symlink():
        raise ValueError('Invalid tool cache directory')
    marker.unlink(missing_ok=True)
    if prefix.exists():
        shutil.rmtree(prefix)
    prefix.mkdir(mode=0o700)
    try:
        prepare(prefix)
        data = dict(key=key, path=str(prefix.resolve()), tree=tree_hash(prefix))
        with tempfile.NamedTemporaryFile('w', dir=parent, delete=False) as receipt:
            json.dump(data, receipt)
        os.replace(receipt.name, marker)
    except BaseException:
        shutil.rmtree(prefix, ignore_errors=True)
        raise
    return prefix
