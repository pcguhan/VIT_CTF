"""Turn an admin-uploaded archive into a Docker image for a challenge.

Two kinds of upload are accepted:

* ``context``: a ``.zip``/``.tar``/``.tar.gz``/``.tgz`` build context with a ``Dockerfile``
  at its root or inside exactly one top-level folder. It may carry a ``challenge.yml``
  (or ``challenge.yaml``) that pre-fills the challenge form.
* ``image``: the ``.tar`` written by ``docker save`` (detected by ``manifest.json`` at the
  archive root). It is loaded, not extracted.

Work happens in a background job so the request returns at once. The route saves the
upload, calls :func:`start_job`, and the browser polls :func:`get_job`. Job state and the
last :data:`LOG_LIMIT` log lines live in Redis for :data:`JOB_TTL` seconds.

Trust model: building a Dockerfile runs with Docker-socket privileges, which is equivalent
to root on the host. Only administrators may upload (enforced by the admin blueprint), and
every job is audit-logged.
"""
from __future__ import annotations

import json
import re
import shutil
import stat
import tarfile
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import yaml

MAX_ENTRIES = 10_000
MAX_UNCOMPRESSED = 10 * 1024 ** 3
LOG_LIMIT = 2_000
JOB_TTL = 24 * 3600
MANIFEST_NAMES = ('challenge.yml', 'challenge.yaml')
MANIFEST_KEYS = {
    'name': str, 'category': str, 'difficulty': str, 'author': str, 'description': str,
    'points': int, 'min_points': int, 'decay': int, 'flag_mode': str, 'flag_prefix': str,
    'flag': str, 'flag_path': str, 'connection': str, 'hints': list,
}
DIFFICULTIES = {'easy', 'medium', 'hard'}
FLAG_MODES = {'dynamic', 'static'}
_YIELD_EVERY = 64


class UploadError(ValueError):
    """The upload cannot be used. The message is safe to show to the administrator."""


# --------------------------------------------------------------------------- archives

def _yield():
    # Under gevent's monkey patching this lets other requests run during long loops.
    time.sleep(0)


def _member_parts(name: str) -> tuple[str, ...]:
    """Validate an archive member name and return its path parts (no '.' parts)."""
    raw = name.replace('\\', '/')
    path = PurePosixPath(raw)
    if raw.startswith('/') or path.is_absolute() or re.match(r'^[A-Za-z]:', raw):
        raise UploadError(f'Archive entry {name!r} has an absolute path.')
    parts = tuple(part for part in path.parts if part not in ('', '.'))
    if any(part == '..' for part in parts):
        raise UploadError(f'Archive entry {name!r} points outside the archive.')
    if any(':' in part or '\x00' in part for part in parts):
        raise UploadError(f'Archive entry {name!r} has an invalid name.')
    return parts


def _target(dest: Path, parts: tuple[str, ...]) -> Path:
    target = dest.joinpath(*parts).resolve()
    if target != dest and dest not in target.parents:
        raise UploadError('Archive entry points outside the archive.')
    return target


def _check_budget(count: int, total: int):
    if count > MAX_ENTRIES:
        raise UploadError(f'The archive has more than {MAX_ENTRIES:,} entries.')
    if total > MAX_UNCOMPRESSED:
        raise UploadError('The archive expands to more than 10 GB.')


def archive_kind(path: Path) -> str:
    """Return 'zip', 'image' (docker save tar), or 'tar'. Raise UploadError otherwise."""
    if zipfile.is_zipfile(path):
        return 'zip'
    try:
        with tarfile.open(path, 'r:*') as archive:
            for index, member in enumerate(archive):
                if index >= MAX_ENTRIES:
                    break
                if member.name.removeprefix('./') == 'manifest.json' and member.isfile():
                    return 'image'
        return 'tar'
    except (tarfile.TarError, OSError, EOFError) as error:
        raise UploadError('Upload a .zip, .tar, .tar.gz or .tgz file.') from error


def safe_extract(archive_path: Path, dest: Path) -> None:
    """Extract a zip or tar into ``dest``, rejecting anything that could escape it.

    Only regular files and directories are written. Links, devices and FIFOs are refused,
    as are absolute paths, ``..`` components, and archives over the entry or size budget.
    """
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()
    if zipfile.is_zipfile(archive_path):
        _extract_zip(archive_path, dest)
    else:
        _extract_tar(archive_path, dest)


def _extract_zip(archive_path: Path, dest: Path):
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        _check_budget(len(members), sum(member.file_size for member in members))
        for index, member in enumerate(members):
            parts = _member_parts(member.filename)
            if not parts:
                continue
            kind = stat.S_IFMT(member.external_attr >> 16)  # 0 when the zip stores no type
            if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
                raise UploadError(f'Archive entry {member.filename!r} is a link or special file.')
            target = _target(dest, parts)
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with archive.open(member) as source, open(target, 'wb') as sink:
                while chunk := source.read(1024 * 1024):
                    written += len(chunk)
                    if written > member.file_size:  # lying header: a zip bomb
                        raise UploadError('The archive expands to more than its declared size.')
                    sink.write(chunk)
            if index % _YIELD_EVERY == 0:
                _yield()


def _extract_tar(archive_path: Path, dest: Path):
    with tarfile.open(archive_path, 'r:*') as archive:
        count = total = 0
        for member in archive:
            count += 1
            total += max(member.size, 0)
            _check_budget(count, total)
            parts = _member_parts(member.name)
            if not parts:
                continue
            if not (member.isfile() or member.isdir()):
                raise UploadError(f'Archive entry {member.name!r} is a link or special file.')
            target = _target(dest, parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise UploadError(f'Archive entry {member.name!r} cannot be read.')
            with source, open(target, 'wb') as sink:
                shutil.copyfileobj(source, sink, 1024 * 1024)
            if count % _YIELD_EVERY == 0:
                _yield()


def find_context(root: Path) -> Path:
    """Return the directory holding the Dockerfile: the root, or its single top-level folder."""
    if (root / 'Dockerfile').is_file():
        return root
    entries = [entry for entry in root.iterdir() if entry.name not in ('__MACOSX', '.DS_Store')]
    folders = [entry for entry in entries if entry.is_dir()]
    if len(entries) == 1 and len(folders) == 1 and (folders[0] / 'Dockerfile').is_file():
        return folders[0]
    raise UploadError('Put a file named Dockerfile at the top of the archive '
                      '(or inside one top-level folder).')


# --------------------------------------------------------------------------- manifest

def parse_manifest(text: str) -> tuple[dict, list[str]]:
    """Parse challenge.yml text. Return (clean fields, warnings). Raise UploadError if unusable."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise UploadError(f'challenge.yml is not valid YAML: {error}') from error
    if data is None:
        return {}, []
    if not isinstance(data, dict):
        raise UploadError('challenge.yml must be a mapping of field: value.')

    clean, warnings = {}, []
    for key, value in data.items():
        expected = MANIFEST_KEYS.get(key)
        if expected is None:
            warnings.append(f'Ignored unknown field {key!r} in challenge.yml.')
            continue
        if value is None:
            continue
        if expected is int:
            if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).strip().isdigit():
                warnings.append(f'Ignored {key!r}: expected a whole number.')
                continue
            value = int(value)
        elif expected is str:
            if not isinstance(value, (str, int, float)) or isinstance(value, bool):
                warnings.append(f'Ignored {key!r}: expected text.')
                continue
            value = str(value).strip()
        elif expected is list and not isinstance(value, list):
            warnings.append(f'Ignored {key!r}: expected a list.')
            continue
        clean[key] = value

    if 'difficulty' in clean:
        clean['difficulty'] = clean['difficulty'].lower()
        if clean['difficulty'] not in DIFFICULTIES:
            warnings.append('Ignored difficulty: use easy, medium or hard.')
            del clean['difficulty']
    if 'flag_mode' in clean:
        clean['flag_mode'] = clean['flag_mode'].lower()
        if clean['flag_mode'] not in FLAG_MODES:
            warnings.append('Ignored flag_mode: use dynamic or static.')
            del clean['flag_mode']
    if 'flag_prefix' in clean and not re.fullmatch(r'[A-Za-z0-9_]{1,32}', clean['flag_prefix']):
        warnings.append('Ignored flag_prefix: use letters, digits or underscores.')
        del clean['flag_prefix']
    if 'flag_path' in clean and not clean['flag_path'].startswith('/'):
        warnings.append('Ignored flag_path: it must be an absolute path such as /flag.txt.')
        del clean['flag_path']
    if 'hints' in clean:
        hints = []
        for index, hint in enumerate(clean['hints'], 1):
            if isinstance(hint, str):
                hint = {'content': hint}
            content = hint.get('content') if isinstance(hint, dict) else None
            cost = hint.get('cost', 0) if isinstance(hint, dict) else None
            if not isinstance(content, str) or not content.strip() \
                    or isinstance(cost, bool) or not str(cost).isdigit():
                warnings.append(f'Ignored hint {index}: give it content and a whole-number cost.')
                continue
            hints.append({'content': content.strip(), 'cost': int(cost)})
        clean['hints'] = hints
    return clean, warnings


def read_manifest(context: Path) -> tuple[dict, list[str]]:
    for name in MANIFEST_NAMES:
        path = context / name
        if path.is_file():
            if path.stat().st_size > 256 * 1024:
                raise UploadError(f'{name} is larger than 256 KB.')
            return parse_manifest(path.read_text(encoding='utf-8', errors='replace'))
    return {}, []


def image_tag(name: str, when: datetime | None = None) -> str:
    """cyberarena/<slug>:<YYYYmmddHHMMSS>, slug from the challenge or archive name."""
    stem = re.sub(r'\.(zip|tgz|tar\.gz|tar)$', '', name or '', flags=re.IGNORECASE)
    slug = re.sub(r'[^a-z0-9]+', '-', stem.lower()).strip('-')[:48].strip('-') or 'challenge'
    when = when or datetime.now(timezone.utc)
    return f'cyberarena/{slug}:{when:%Y%m%d%H%M%S}'


def exposed_ports(image_attrs: dict) -> list[str]:
    ports = (image_attrs.get('Config') or {}).get('ExposedPorts') or {}
    return sorted(ports, key=lambda port: int(port.split('/')[0]) if port.split('/')[0].isdigit() else 0)


# --------------------------------------------------------------------------- jobs

def _job_key(job_id):
    return f'docker_job:{job_id}'


def _log_key(job_id):
    return f'docker_job:{job_id}:log'


def _redis():
    from services.cache import cache_service
    return cache_service.redis_client


def _save(job_id, **fields):
    redis = _redis()
    raw = redis.get(_job_key(job_id))
    job = json.loads(raw) if raw else {}
    job.update(fields, updated_at=datetime.now(timezone.utc).isoformat())
    redis.setex(_job_key(job_id), JOB_TTL, json.dumps(job))
    return job


def _log(job_id, line):
    line = str(line).rstrip()
    if not line:
        return
    redis = _redis()
    for part in line.splitlines():
        redis.rpush(_log_key(job_id), part[:2000])
    redis.ltrim(_log_key(job_id), -LOG_LIMIT, -1)
    redis.expire(_log_key(job_id), JOB_TTL)


def get_job(job_id: str, log_lines: int = 200) -> dict | None:
    """Return the job's state plus its last ``log_lines`` log lines, or None if unknown."""
    if not re.fullmatch(r'[0-9a-f]{32}', job_id or ''):
        return None
    redis = _redis()
    raw = redis.get(_job_key(job_id))
    if not raw:
        return None
    job = json.loads(raw)
    job['log'] = redis.lrange(_log_key(job_id), -max(log_lines, 1), -1)
    return job


def new_job_id() -> str:
    return uuid.uuid4().hex


def start_job(app, *, job_id: str, archive_path: Path, filename: str, sha256: str,
              user_id: int, name_hint: str | None = None, run_inline: bool = False) -> dict:
    """Record a queued job and process ``archive_path`` in the background.

    The archive must already sit in ``<DOCKER_UPLOAD_FOLDER>/<job_id>/``; that folder is
    removed when the job ends. ``run_inline`` runs synchronously (tests).
    """
    job = _save(job_id, id=job_id, status='queued', filename=filename, sha256=sha256,
                user_id=user_id, kind=None, image=None, exposed_ports=[], manifest={},
                warnings=[], error=None, created_at=datetime.now(timezone.utc).isoformat())

    def work():
        with app.app_context():
            _run(job_id, Path(archive_path), filename, sha256, user_id, name_hint)

    if run_inline:
        work()
    else:
        threading.Thread(target=work, name=f'docker-job-{job_id[:8]}', daemon=True).start()
    return job


def _run(job_id, archive_path, filename, sha256, user_id, name_hint):
    from flask import current_app
    from utils.audit import log_audit_event

    workdir = archive_path.parent
    tag = None
    try:
        kind = archive_kind(archive_path)
        client = _docker_client()
        if kind == 'image':
            _save(job_id, status='loading', kind='image')
            tag = image_tag(name_hint or filename)
            _log(job_id, f'Loading saved image from {filename}...')
            _load(client, job_id, archive_path, tag)
        else:
            _save(job_id, status='extracting', kind='context')
            _log(job_id, f'Extracting {filename}...')
            root = workdir / 'context'
            safe_extract(archive_path, root)
            context = find_context(root)
            manifest, warnings = read_manifest(context)
            tag = image_tag(manifest.get('name') or name_hint or filename)
            _save(job_id, status='building', manifest=manifest, warnings=warnings)
            for warning in warnings:
                _log(job_id, f'Warning: {warning}')
            _log(job_id, f'Building {tag}...')
            _build(client, job_id, context, tag)

        ports = exposed_ports(client.images.get(tag).attrs)
        if not ports:
            raise UploadError('The image exposes no port. Add an EXPOSE line to your Dockerfile, '
                              'for example EXPOSE 8000.')
        warnings = (get_job(job_id) or {}).get('warnings', [])
        if len(ports) > 1:
            warnings = [*warnings, f'The image exposes {", ".join(ports)}. '
                                   f'Instances publish only the first, {ports[0]}.']
        _allow_image(tag)
        _save(job_id, status='done', image=tag, exposed_ports=ports, warnings=warnings)
        _log(job_id, f'Ready: {tag} (port {ports[0]}).')
        log_audit_event(user_id=user_id, action='DOCKER_IMAGE_BUILD',
                        details={'job_id': job_id, 'tag': tag, 'filename': filename, 'sha256': sha256})
    except UploadError as error:
        _fail(job_id, str(error))
    except Exception as error:  # Docker API, I/O: keep the job readable, log the detail
        current_app.logger.exception('Docker upload job %s failed', job_id)
        _fail(job_id, _docker_message(error))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _fail(job_id, message):
    _log(job_id, f'Error: {message}')
    _save(job_id, status='error', error=message)


def _docker_message(error):
    explanation = getattr(error, 'explanation', None)
    return str(explanation or error) or error.__class__.__name__


def _docker_client():
    from services.container_manager import container_orchestrator
    container_orchestrator._ensure_docker_client()
    if not container_orchestrator.docker_client:
        raise UploadError('The Docker engine is unavailable. Check Admin › Docker config.')
    return container_orchestrator.docker_client


def _build(client, job_id, context, tag):
    for chunk in client.api.build(path=str(context), tag=tag, rm=True, forcerm=True,
                                  pull=True, decode=True):
        if 'error' in chunk or 'errorDetail' in chunk:
            detail = chunk.get('errorDetail') or {}
            raise UploadError(f"Build failed: {(detail.get('message') or chunk.get('error') or '').strip()}")
        text = chunk.get('stream') or chunk.get('status')
        if text:
            progress = chunk.get('progress')
            _log(job_id, f'{text} {progress}' if progress and 'stream' not in chunk else text)
        _yield()


def _load(client, job_id, archive_path, tag):
    with open(archive_path, 'rb') as stream:
        images = client.images.load(stream)
    if not images:
        raise UploadError('The archive did not contain a Docker image.')
    if len(images) > 1:
        _log(job_id, f'The archive holds {len(images)} images; using the first.')
    image = images[0]
    _log(job_id, f"Loaded {', '.join(image.tags) or image.short_id}.")
    repository, version = tag.rsplit(':', 1)
    image.tag(repository, version)


def _allow_image(tag):
    from models import db
    from models.settings import DockerSettings
    config = DockerSettings.get_config()
    if config.is_image_allowed(tag):
        return
    config.allowed_repositories = '\n'.join([*config.get_allowed_repositories_list(), tag])
    db.session.commit()


def upload_dir(app, job_id: str) -> Path:
    path = Path(app.config['DOCKER_UPLOAD_FOLDER']) / job_id
    path.mkdir(parents=True, exist_ok=True)
    return path
