"""Validate private recovery archives before replacing any live upload files."""
import copy
import shutil
import tarfile
from pathlib import Path, PurePosixPath


def members(archive):
    entries = archive.getmembers()
    paths = [PurePosixPath(entry.name) for entry in entries]
    for entry, path in zip(entries, paths):
        if path.is_absolute() or '..' in path.parts or not (entry.isfile() or entry.isdir()):
            raise ValueError('Unsafe uploads archive')
    # App-made archives use uploads/; hourly archives store its contents directly.
    prefixed = bool(paths) and all(path.parts and path.parts[0] == 'uploads' for path in paths)
    for entry, path in zip(entries, paths):
        if prefixed:
            if len(path.parts) == 1:
                continue
            entry = copy.copy(entry)
            entry.name = str(PurePosixPath(*path.parts[1:]))
        yield entry


def validate(filename):
    with tarfile.open(filename) as archive:
        list(members(archive))


def restore(filename, destination):
    validate(filename)
    root = Path(destination).resolve(strict=True)
    for item in root.iterdir():
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()
    with tarfile.open(filename) as archive:
        archive.extractall(root, members=members(archive), filter='data')


if __name__ == '__main__':
    import sys
    if sys.argv[1] == 'validate':
        validate(sys.argv[2])
    elif sys.argv[1] == 'restore':
        restore(sys.argv[2], '/var/uploads')
