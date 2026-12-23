"""Dependency-aware retention shared by the app and backup sidecar (no Flask imports)."""
import json
import re
import shutil
import os
from contextlib import contextmanager
from pathlib import Path

ARCHIVE = re.compile(r'backup_[A-Za-z0-9_-]+_uploads\.tar\.gz\Z')


@contextmanager
def backup_lock(directory):
    filename = Path(directory) / '.hourly.lock'
    # The sidecar creates this before publishing its first recovery set.
    if not filename.exists():
        yield
        return
    with filename.open('r+') as handle:
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise RuntimeError('A backup is running; retry deletion later.') from error
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError('A backup is running; retry deletion later.') from error
        try:
            yield
        finally:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def rotate_logs(directory):
    for name in ('backup.log', 'cron.log', 'restore.log'):
        filename = Path(directory) / name
        if filename.is_file() and filename.stat().st_size > 10 * 1024 ** 2:
            shutil.copyfile(filename, filename.with_suffix('.log.1'))
            filename.write_bytes(b'')


def upload_archive(directory, name):
    directory = Path(directory)
    metadata = directory / f'{name}.json'
    try:
        data = json.loads(metadata.read_text())
    except (OSError, ValueError):
        data = {}
    explicit = data.get('upload_archive')
    if explicit:
        if not isinstance(explicit, str) or not ARCHIVE.fullmatch(explicit):
            raise ValueError('Invalid upload archive reference')
        return directory / explicit
    own = directory / f'{name}_uploads.tar.gz'
    if own.is_file():
        return own
    if not re.fullmatch(r'backup_(?:hourly_|auto_)?\d{8}_\d{6}', name):
        return None
    older = sorted(p for p in directory.glob('backup_*_uploads.tar.gz')
                   if p.name <= f'{name}_uploads.tar.gz')
    return older[-1] if older else None


def required_archives(directory):
    directory = Path(directory)
    return {archive.name for dump in directory.glob('backup_*.sql.gz')
            if (archive := upload_archive(directory, dump.name.removesuffix('.sql.gz'))) is not None}


def delete_set(directory, name, *, _locked=False):
    if not _locked:
        with backup_lock(directory):
            return delete_set(directory, name, _locked=True)
    directory = Path(directory)
    for suffix in ('.sql.gz', '.json', '_redis.rdb'):
        (directory / f'{name}{suffix}').unlink(missing_ok=True)
    archive = directory / f'{name}_uploads.tar.gz'
    if archive.name not in required_archives(directory):
        archive.unlink(missing_ok=True)


def prune(directory, keep, keep_archives):
    directory = Path(directory)
    dumps = sorted(directory.glob('backup_hourly_*.sql.gz'), reverse=True)
    for dump in dumps[keep:]:
        delete_set(directory, dump.name.removesuffix('.sql.gz'), _locked=True)
    protected = required_archives(directory)
    archives = sorted(directory.glob('backup_hourly_*_uploads.tar.gz'), reverse=True)
    for archive in archives[keep_archives:]:
        if archive.name not in protected:
            archive.unlink()


if __name__ == '__main__':
    import sys
    operation, folder, *args = sys.argv[1:]
    if operation == 'prune':
        prune(folder, *(int(n) for n in args))
    elif operation == 'resolve':
        archive = upload_archive(folder, args[0])
        if archive:
            print(archive)
    elif operation == 'rotate-logs':
        rotate_logs(folder)
