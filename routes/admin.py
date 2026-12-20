from flask import Blueprint, render_template, request, jsonify, flash, redirect, url_for, current_app, abort
from flask_login import login_required, current_user
from functools import wraps
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import shutil
from types import SimpleNamespace
from models import db
from models.user import User
from models.challenge import Challenge
from models.submission import Submission, Solve
from models.file import ChallengeFile
from models.hint import Hint, HintUnlock
from models.settings import Settings
from services import backup_paths, docker_builder
from services.cache import cache_service
from services.file_storage import file_storage
import json
import os
import re
import secrets
from models.notification import Notification
from services.websocket import WebSocketService
from security_utils import CSRFProtection
from utils.audit import log_audit_event
from utils.flag_hmac import DEFAULT_FLAG_PREFIX
from werkzeug.utils import secure_filename

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


@admin_bp.before_request
def protect_admin_mutations():
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    if not current_user.is_authenticated or not current_user.is_admin:
        return

    token = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token')
    if token and CSRFProtection.validate_csrf_token(token):
        return

    if (
        request.is_json
        or request.headers.get('X-Requested-With', '').lower() == 'xmlhttprequest'
        or request.accept_mimetypes.best_match(('text/html', 'application/json')) == 'application/json'
    ):
        return jsonify({'success': False, 'message': 'CSRF token invalid'}), 403
    abort(403)


def admin_required(f):
    """Decorator to require admin access"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('Admin access required', 'error')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function


@admin_bp.route('/')
@login_required
@admin_required
def dashboard():
    """Admin dashboard"""
    from models.container import ContainerInstance

    admin_ids = [admin.id for admin in User.current_admins()]
    stats = {
        'participants': User.query.count() - len(admin_ids),
        'challenges': Challenge.query.count(),
        'visible_challenges': Challenge.query.filter_by(is_visible=True, is_enabled=True).count(),
        'submissions': Submission.query.count(),
        'solves': Solve.query.filter(
            Solve.challenge_id.isnot(None), Solve.user_id.isnot(None), Solve.user_id.notin_(admin_ids or [-1])
        ).count(),
        'running_instances': ContainerInstance.query.filter_by(status='running').count(),
    }
    
    # Recent activity
    recent_solves = Solve.query.filter(Solve.challenge_id.isnot(None), Solve.user_id.isnot(None)) \
        .order_by(Solve.solved_at.desc()).limit(10).all()
    
    return render_template('admin/dashboard.html', stats=stats, recent_solves=recent_solves)


# Challenge Management
@admin_bp.route('/challenges')
@admin_bp.route('/labs')
@login_required
@admin_required
def manage_challenges():
    """Manage challenges page"""
    # Sort by name; ?order=desc reverses it.
    order = request.args.get('order', 'asc')
    name_order = Challenge.name.desc() if order == 'desc' else Challenge.name.asc()

    challenges = Challenge.query.order_by(name_order).all()
    # Participant solves per challenge in one query (admin test solves do not count).
    admin_ids = [user.id for user in User.current_admins()]
    solve_counts = dict(
        db.session.query(Solve.challenge_id, db.func.count(Solve.id))
        .filter(Solve.user_id.isnot(None), Solve.user_id.not_in(admin_ids))
        .group_by(Solve.challenge_id)
    )
    return render_template('admin/challenges.html', challenges=challenges, solve_counts=solve_counts,
                           current_sort='name', current_order=order)


def _form_int(name, default, min_value=0, *, index=None):
    if index is None:
        raw = request.form.get(name, default)
    else:
        values = request.form.getlist(name)
        raw = values[index] if index < len(values) else default
    if raw is None or (default is None and not raw.strip()):
        return default
    try:
        value = int(raw)
        if value >= min_value:
            return value
    except ValueError:
        pass

    flash(f'{name.rstrip("[]").replace("_", " ").capitalize()} must be an integer of at least {min_value}.', 'error')
    raise ValueError(name)


def _challenge_scoring_fields():
    return {
        'initial_points': _form_int('initial_points', 500),
        'minimum_points': _form_int('minimum_points', 50),
        'decay_solves': _form_int('decay_solves', 30),
        'max_attempts': _form_int('max_attempts', 0),
    }


def _new_hint_fields():
    return [
        (
            content,
            _form_int('hint_cost[]', 10, index=i),
            _form_int('hint_order[]', i + 1, index=i),
            _form_int('hint_requires[]', None, index=i),
        )
        for i, content in enumerate(request.form.getlist('hint_content[]')) if content.strip()
    ]


def _challenge_flag_value(per_participant, current_flag=None):
    if not per_participant:
        return request.form.get('flag')

    prefix = request.form.get('flag_prefix', '').strip() or DEFAULT_FLAG_PREFIX
    if '{' in prefix or len(prefix) > 205:
        flash('Flag prefix must be at most 205 characters and cannot contain an opening brace.', 'error')
        raise ValueError('flag_prefix')
    # Keep the stored seed when the prefix is unchanged so edits do not churn it.
    if current_flag and re.fullmatch(re.escape(prefix) + r'\{[0-9a-f]{48}\}', current_flag):
        return current_flag
    return f'{prefix}{{{secrets.token_hex(24)}}}'


def _read_solve_pdf(files):
    uploads = [item for item in files.getlist('solve_pdf') if item.filename]
    if not uploads:
        return None
    limit = 10 * 1024 * 1024
    upload = uploads[0]
    content = upload.read(limit + 1)
    if (len(uploads) != 1 or not upload.filename.lower().endswith('.pdf')
            or len(content) > limit or not content.startswith(b'%PDF-')
            or not content.rstrip().endswith(b'%%EOF')):
        flash('Choose one valid solution PDF up to 10 MiB.', 'error')
        raise ValueError('Invalid solution PDF')
    return content


def _update_solve_pdf(challenge, content):
    from models.challenge import SolvePDF
    if content is not None:
        if challenge.solve_pdf is None:
            challenge.solve_pdf = SolvePDF()
        challenge.solve_pdf.content = content
    elif request.form.get('remove_solve_pdf'):
        challenge.solve_pdf = None


def _form_category(data):
    category = data.get('category', '').strip().capitalize()
    if category not in Challenge.CATEGORIES:
        flash('Choose Web or Local as the challenge category.', 'error')
        raise ValueError('category')
    return category


def _create_challenge_from_form(data, files):
    """Create a challenge from form data. Raises ValueError after flashing a validation error."""
    from models.branching import ChallengeFlag

    docker_enabled = data.get('docker_enabled') == 'true'
    per_participant = docker_enabled and data.get('flag_type') == 'per_participant'
    category = _form_category(data)
    scoring_fields = _challenge_scoring_fields()
    new_hints = _new_hint_fields()
    flag_value = _challenge_flag_value(per_participant)
    solve_pdf = _read_solve_pdf(files)
    
    docker_image = data.get('docker_image')
    if not docker_image or docker_image == 'custom':
        docker_image = data.get('docker_image_manual')
    
    challenge = Challenge(
        name=data.get('name'),
        description=data.get('description') or '',
        category=category,
        flag=flag_value,
        flag_case_sensitive=data.get('flag_case_sensitive') == 'true',
        connection_info=data.get('connection_info'),
        **scoring_fields,
        is_visible=data.get('is_visible') == 'true',
        is_dynamic=data.get('is_dynamic') == 'true',
        author=data.get('author'),
        difficulty=data.get('difficulty'),
        # Docker fields
        docker_enabled=docker_enabled,
        docker_image=docker_image if docker_enabled else None,
        docker_connection_info=data.get('docker_connection_info') if docker_enabled else None,
        docker_flag_path=data.get('docker_flag_path') if docker_enabled else None
    )
    
    db.session.add(challenge)
    db.session.flush()  # Get challenge ID
    _update_solve_pdf(challenge, solve_pdf)
    
    # Create primary flag entry in challenge_flags table
    if not per_participant:
        primary_flag = ChallengeFlag(
            challenge_id=challenge.id,
            flag_value=flag_value,
            flag_label='Primary Flag',
            is_case_sensitive=data.get('flag_case_sensitive') == 'true',
            is_regex=data.get('is_regex') == 'true'
        )
        db.session.add(primary_flag)
    
    # Handle additional flags
    additional_flags = [] if per_participant else data.getlist('additional_flags[]')
    flag_labels = request.form.getlist('flag_labels[]')
    flag_points = request.form.getlist('flag_points[]')
    flag_cases = request.form.getlist('flag_case[]')
    flag_is_regex = request.form.getlist('flag_is_regex[]')
    
    for i in range(len(additional_flags)):
        if additional_flags[i].strip():
            points_override = None
            if i < len(flag_points) and flag_points[i].strip():
                try:
                    points_override = int(flag_points[i])
                except ValueError:
                    pass

            additional_flag = ChallengeFlag(
                challenge_id=challenge.id,
                flag_value=additional_flags[i].strip(),
                flag_label=flag_labels[i].strip() if i < len(flag_labels) and flag_labels[i].strip() else None,
                points_override=points_override,
                is_case_sensitive=flag_cases[i] == 'true' if i < len(flag_cases) else True,
                is_regex=(i < len(flag_is_regex) and flag_is_regex[i] == 'true')
            )
            db.session.add(additional_flag)
    
    # Handle hints
    # First pass: Create hints without prerequisites
    created_hints = {}
    for content, cost, order, _ in new_hints:
        hint = Hint(challenge_id=challenge.id, content=content, cost=cost, order=order)
        db.session.add(hint)
        created_hints[order] = hint
    
    # Flush to get hint IDs
    db.session.flush()
    
    # Second pass: Set prerequisites based on order
    for _, _, order, requires_order in new_hints:
        if requires_order in created_hints:
            created_hints[order].requires_hint_id = created_hints[requires_order].id
    
    # Handle file uploads
    uploaded_files = []
    if 'files' in files:
        for file in files.getlist('files'):
            if file and file.filename:
                try:
                    file_info = file_storage.save_challenge_file(file, challenge.id)
                    if file_info:
                        # Create ChallengeFile record
                        challenge_file = ChallengeFile(
                            challenge_id=challenge.id,
                            original_filename=file_info['original_filename'],
                            stored_filename=file_info['stored_filename'],
                            filepath=file_info['filepath'],
                            relative_path=file_info['relative_path'],
                            file_hash=file_info['hash'],
                            file_size=file_info['size'],
                            uploaded_by=current_user.id
                        )
                        db.session.add(challenge_file)
                        uploaded_files.append(file_info)
                except Exception as e:
                    flash(f'Error uploading file {file.filename}: {str(e)}', 'warning')
    
    # Store file URLs in challenge (for backward compatibility)
    if uploaded_files:
        file_urls = [f['url'] for f in uploaded_files]
        challenge.files = json.dumps(file_urls)
    
    # Handle image uploads
    uploaded_images = []
    if 'images' in files:
        images = files.getlist('images')
        for image in images:
            if image and image.filename:
                try:
                    image_info = file_storage.save_challenge_file(image, challenge.id)
                    if image_info:
                        # Create ChallengeFile record for image
                        challenge_image = ChallengeFile(
                            challenge_id=challenge.id,
                            original_filename=image_info['original_filename'],
                            stored_filename=image_info['stored_filename'],
                            filepath=image_info['filepath'],
                            relative_path=image_info['relative_path'],
                            file_hash=image_info['hash'],
                            file_size=image_info['size'],
                            uploaded_by=current_user.id,
                            is_image=True  # Mark as image
                        )
                        db.session.add(challenge_image)
                        uploaded_images.append(image_info)
                except Exception as e:
                    flash(f'Error uploading image {image.filename}: {str(e)}', 'warning')
    
    # Store image URLs in challenge
    if uploaded_images:
        image_urls = [{'url': img['url'], 'original_filename': img['original_filename']} for img in uploaded_images]
        challenge.images = json.dumps(image_urls)
    
    db.session.commit()
    
    cache_service.invalidate_all_challenges()
    cache_service.invalidate_stats()
    return challenge


@admin_bp.route('/challenges/create', methods=['GET', 'POST'])
@admin_bp.route('/labs/create', methods=['GET', 'POST'])
@login_required
@admin_required
def create_challenge():
    """Create a new challenge"""
    if request.method == 'POST':
        try:
            challenge = _create_challenge_from_form(request.form, request.files)
        except ValueError:
            return render_template('admin/create_challenge.html',
                                   categories=Challenge.CATEGORIES)
        flash(f'Challenge "{challenge.name}" created successfully!', 'success')
        return redirect(url_for('admin.manage_challenges'))

    return render_template('admin/create_challenge.html',
                           categories=Challenge.CATEGORIES)


@admin_bp.get('/docker/uploads/new')
@login_required
@admin_required
def docker_upload():
    target = None
    if 'challenge_id' in request.args:
        challenge_id = request.args.get('challenge_id', type=int)
        if challenge_id is None:
            abort(404)
        target = Challenge.query.get_or_404(challenge_id)
        if not target.docker_enabled:
            abort(409, 'Enable Docker for this challenge before replacing its image.')
    return render_template(
        'admin/docker_upload.html',
        target=target,
        categories=Challenge.CATEGORIES,
        upload_max_mb=current_app.config['DOCKER_UPLOAD_MAX_MB'],
    )


@admin_bp.post('/docker/uploads')
@login_required
@admin_required
def start_docker_upload():
    archives = request.files.getlist('archive')
    if len(archives) != 1 or not archives[0]:
        return jsonify(error='Choose one archive to upload.'), 400
    archive = archives[0]
    filename = secure_filename(archive.filename)
    if not filename.lower().endswith(('.zip', '.tar', '.tar.gz', '.tgz')):
        return jsonify(error='Upload a .zip, .tar, .tar.gz or .tgz file.'), 400

    app = current_app._get_current_object()
    max_mb = app.config['DOCKER_UPLOAD_MAX_MB']
    max_bytes = max_mb * 1024 ** 2
    job_id = docker_builder.new_job_id()
    folder = None
    started = False
    digest = sha256()
    size = 0
    try:
        folder = docker_builder.upload_dir(app, job_id)
        path = folder / 'archive'
        with path.open('wb') as destination:
            while chunk := archive.stream.read(1024 ** 2):
                size += len(chunk)
                if size > max_bytes:
                    return jsonify(error=f'The archive exceeds the {max_mb} MB limit.'), 413
                digest.update(chunk)
                destination.write(chunk)

        kind = 'image' if docker_builder.archive_kind(path) == 'image' else 'context'
        manifest, warnings = {}, []
        if kind == 'context':
            inspection = folder / 'inspection'
            docker_builder.safe_extract(path, inspection)
            manifest, warnings = docker_builder.read_manifest(docker_builder.find_context(inspection))
            shutil.rmtree(inspection)

        docker_builder.start_job(
            app, job_id=job_id, archive_path=path, filename=filename,
            sha256=digest.hexdigest(), user_id=current_user.id,
        )
        started = True
    except docker_builder.UploadError as error:
        return jsonify(error=str(error)), 400
    except OSError:
        current_app.logger.exception('Could not save Docker upload %s', job_id)
        return jsonify(error='The archive could not be saved or read.'), 500
    finally:
        if folder is not None and not started:
            shutil.rmtree(folder, ignore_errors=True)

    return jsonify(job_id=job_id, kind=kind, manifest=manifest, warnings=warnings), 202


def _docker_upload_job(job_id, require_done=False):
    job = docker_builder.get_job(job_id)
    if job is None or job['user_id'] != current_user.id:
        abort(404, 'Upload job not found.')
    if require_done and (job['status'] != 'done' or not job['image']):
        abort(409, 'Wait for the image to finish building or loading.')
    return job


@admin_bp.get('/docker/uploads/<job_id>')
@login_required
@admin_required
def docker_upload_status(job_id):
    response = jsonify(_docker_upload_job(job_id))
    response.cache_control.no_store = True
    return response


@admin_bp.post('/docker/uploads/<job_id>/challenge')
@login_required
@admin_required
def create_challenge_from_docker_upload(job_id):
    job = _docker_upload_job(job_id, require_done=True)
    data = request.form.copy()
    data['docker_enabled'] = 'true'
    data['docker_image'] = job['image']
    flag_mode = data.get('flag_mode', 'dynamic')
    if flag_mode not in {'dynamic', 'static'}:
        abort(400, 'Select a flag type.')
    if flag_mode == 'static' and not data.get('flag', '').strip():
        abort(400, 'Enter the static flag.')
    data['flag_type'] = 'per_participant' if flag_mode == 'dynamic' else 'static'
    for field, limit in (('name', 100), ('category', 50)):
        value = data.get(field, '').strip()
        if not value or (limit is not None and len(value) > limit):
            abort(400, f'Enter a valid {field}.')
    try:
        challenge = _create_challenge_from_form(data, request.files)
    except ValueError:
        return redirect(url_for('admin.docker_upload'))
    flash(f'Challenge "{challenge.name}" created successfully.', 'success')
    return redirect(url_for('admin.edit_challenge', challenge_id=challenge.id))


@admin_bp.post('/docker/uploads/<job_id>/replace/<int:challenge_id>')
@login_required
@admin_required
def replace_challenge_image(job_id, challenge_id):
    job = _docker_upload_job(job_id, require_done=True)
    challenge = Challenge.query.get_or_404(challenge_id)
    if not challenge.docker_enabled:
        abort(409, 'Enable Docker for this challenge before replacing its image.')
    if request.form.get('confirm') != 'true':
        abort(400, 'Confirm the image replacement.')
    challenge.docker_image = job['image']
    db.session.commit()
    cache_service.invalidate_all_challenges()
    flash('Docker image replaced. Running instances keep the old image until restarted.', 'success')
    return redirect(url_for('admin.edit_challenge', challenge_id=challenge.id))


@admin_bp.post('/docker/uploads/<job_id>/test')
@login_required
@admin_required
def test_docker_upload(job_id):
    import docker
    from services.container_manager import (CHALLENGE_NETWORK, challenge_security_options,
                                            container_orchestrator, ensure_challenge_network)

    job = _docker_upload_job(job_id, require_done=True)
    if not job.get('exposed_ports'):
        return jsonify(error='The image does not EXPOSE a port, so a test instance cannot be reached.'), 400
    port = job['exposed_ports'][0]
    target_port = port if '/' in port else f'{port}/tcp'
    probe_flag = f'{DEFAULT_FLAG_PREFIX}{{{secrets.token_hex(24)}}}'
    template = request.form.get('docker_connection_info') or job['manifest'].get('connection')
    if not template:
        template = ('http://{host}:{port}' if port.split('/')[0] in {'80', '8080', '3000', '5000'}
                    else 'nc {host} {port}')
    challenge = SimpleNamespace(docker_connection_info=template)
    try:
        client = docker_builder._docker_client()
        ensure_challenge_network(client)
        container = client.containers.create(
            job['image'], detach=True, pids_limit=256, network=CHALLENGE_NETWORK,
            ports={target_port: (current_app.config['CHALLENGE_BIND_ADDRESS'], None)},
            environment={'FLAG': probe_flag, 'CTF_USER_ID': str(current_user.id)},
            **challenge_security_options(current_app.config),
        )
        try:
            container.start()
            result = container.exec_run('printenv FLAG')
            container.reload()
            host_port = container.ports[target_port][0]['HostPort']
            connection = container_orchestrator._build_connection_info(
                challenge, container_orchestrator._get_docker_host(), host_port,
            )
        finally:
            try:
                container.stop(timeout=3)
            finally:
                container.remove(force=True)
    except (docker.errors.DockerException, docker_builder.UploadError, KeyError, IndexError, TypeError):
        current_app.logger.exception('Docker test instance failed for upload %s', job_id)
        return jsonify(error='The test instance could not be started, checked or stopped. Check the Docker logs.'), 502

    verified = result.exit_code == 0 and result.output.strip() == probe_flag.encode()
    return jsonify(connection=connection, flag_verified=verified)


@admin_bp.route('/challenges/<int:challenge_id>/edit', methods=['GET', 'POST'])
@admin_bp.route('/labs/<int:challenge_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_challenge(challenge_id):
    """Edit a challenge"""
    challenge = Challenge.query.get_or_404(challenge_id)

    if request.method == 'POST':
        from models.branching import ChallengeFlag
        data = request.form
        docker_enabled = data.get('docker_enabled') == 'true'
        per_participant = docker_enabled and data.get('flag_type') == 'per_participant'
        existing_hints = Hint.query.filter_by(challenge_id=challenge_id).all()
        try:
            category = _form_category(data)
            scoring_fields = _challenge_scoring_fields()
            new_hints = _new_hint_fields()
            flag_value = _challenge_flag_value(per_participant, challenge.flag)
            solve_pdf = _read_solve_pdf(request.files)
            hint_updates = [
                (
                    hint,
                    data[f'existing_hint_content_{hint.id}'],
                    _form_int(f'existing_hint_cost_{hint.id}', hint.cost),
                    _form_int(f'existing_hint_order_{hint.id}', hint.order),
                    _form_int(f'existing_hint_requires_{hint.id}', None),
                )
                for hint in existing_hints if f'existing_hint_content_{hint.id}' in data
            ]
        except ValueError:
            return _render_edit_challenge(challenge)
        
        challenge.name = data.get('name')
        challenge.description = data.get('description') or ''
        challenge.category = category
        challenge.flag = flag_value
        challenge.flag_case_sensitive = data.get('flag_case_sensitive') == 'true'
        challenge.connection_info = data.get('connection_info')
        for name, value in scoring_fields.items():
            setattr(challenge, name, value)
        challenge.is_visible = data.get('is_visible') == 'true'
        challenge.is_dynamic = data.get('is_dynamic') == 'true'
        challenge.author = data.get('author')
        challenge.difficulty = data.get('difficulty')
        
        # Handle Docker container settings
        challenge.docker_enabled = docker_enabled
        if challenge.docker_enabled:
            docker_image_value = data.get('docker_image')
            if docker_image_value == 'custom' or not docker_image_value:
                # Use manual input
                challenge.docker_image = data.get('docker_image_manual')
            else:
                # Use selected image
                challenge.docker_image = docker_image_value
            challenge.docker_connection_info = data.get('docker_connection_info', 'http://{host}:{port}')
            # Optional: path inside the container to write the dynamic flag (e.g. /flag.txt)
            challenge.docker_flag_path = data.get('docker_flag_path')
        else:
            challenge.docker_image = None
            challenge.docker_connection_info = None

        
        # Update primary flag in challenge_flags table
        if not per_participant:
            primary_flag = ChallengeFlag.query.filter_by(
                challenge_id=challenge_id,
                flag_label='Primary Flag'
            ).first()
            if primary_flag is None:
                primary_flag = ChallengeFlag(challenge_id=challenge_id, flag_label='Primary Flag')
                db.session.add(primary_flag)
            primary_flag.flag_value = flag_value
            primary_flag.is_case_sensitive = challenge.flag_case_sensitive
            primary_flag.is_regex = data.get('is_regex') == 'true'
        
        # Handle existing hints updates
        for hint, content, cost, order, requires_id in hint_updates:
            hint.content = content
            hint.cost = cost
            hint.order = order
            hint.requires_hint_id = requires_id
        
        # Handle new hints
        for content, cost, order, requires_id in new_hints:
            db.session.add(Hint(
                challenge_id=challenge.id, content=content, cost=cost, order=order,
                requires_hint_id=requires_id,
            ))
                
        # Handle existing additional flags updates
        # Keep historical flag rows for solves. Generated flags bypass them.
        existing_flags = [] if per_participant else _additional_challenge_flags(challenge_id)
        for flag in existing_flags:
            val_key = f'existing_flag_value_{flag.id}'
            label_key = f'existing_flag_label_{flag.id}'
            points_key = f'existing_flag_points_{flag.id}'
            case_key = f'existing_flag_case_{flag.id}'
            regex_key = f'existing_flag_regex_{flag.id}'
            
            if val_key in data:
                flag.flag_value = data[val_key]
                flag.flag_label = data[label_key] if data.get(label_key) else None
                points = data.get(points_key)
                if points and points.strip():
                    try:
                        flag.points_override = int(points)
                    except ValueError:
                        flag.points_override = None
                else:
                    flag.points_override = None
                    
                flag.is_case_sensitive = data.get(case_key) == 'true'
                flag.is_regex = data.get(regex_key) == 'true'
                
        # Handle new additional flags
        additional_flags = [] if per_participant else data.getlist('additional_flags[]')
        flag_labels = request.form.getlist('flag_labels[]')
        flag_points = request.form.getlist('flag_points[]')
        flag_cases = request.form.getlist('flag_case[]')
        flag_is_regex = request.form.getlist('flag_is_regex[]')
        
        for i in range(len(additional_flags)):
            if additional_flags[i].strip():
                points_override = None
                if i < len(flag_points) and flag_points[i].strip():
                    try:
                        points_override = int(flag_points[i])
                    except ValueError:
                        pass
                
                additional_flag = ChallengeFlag(
                    challenge_id=challenge.id,
                    flag_value=additional_flags[i].strip(),
                    flag_label=flag_labels[i].strip() if i < len(flag_labels) and flag_labels[i].strip() else None,
                    points_override=points_override,
                    is_case_sensitive=flag_cases[i] == 'true' if i < len(flag_cases) else True,
                    is_regex=(i < len(flag_is_regex) and flag_is_regex[i] == 'true')
                )
                db.session.add(additional_flag)
        
        # Handle new file uploads
        _update_solve_pdf(challenge, solve_pdf)
        if 'files' in request.files:
            files = request.files.getlist('files')
            uploaded_files = []
            
            for file in files:
                if file and file.filename:
                    try:
                        file_info = file_storage.save_challenge_file(file, challenge.id)
                        if file_info:
                            # Create ChallengeFile record
                            challenge_file = ChallengeFile(
                                challenge_id=challenge.id,
                                original_filename=file_info['original_filename'],
                                stored_filename=file_info['stored_filename'],
                                filepath=file_info['filepath'],
                                relative_path=file_info['relative_path'],
                                file_hash=file_info['hash'],
                                file_size=file_info['size'],
                                uploaded_by=current_user.id
                            )
                            db.session.add(challenge_file)
                            uploaded_files.append(file_info)
                    except Exception as e:
                        flash(f'Error uploading file {file.filename}: {str(e)}', 'warning')
            
            # Update file URLs if new files were uploaded
            if uploaded_files:
                existing_urls = json.loads(challenge.files) if challenge.files else []
                new_urls = [f['url'] for f in uploaded_files]
                all_urls = existing_urls + new_urls
                challenge.files = json.dumps(all_urls)
        
        # Handle new image uploads
        if 'images' in request.files:
            images = request.files.getlist('images')
            uploaded_images = []
            
            for image in images:
                if image and image.filename:
                    try:
                        image_info = file_storage.save_challenge_file(image, challenge.id)
                        if image_info:
                            # Create ChallengeFile record for image
                            challenge_image = ChallengeFile(
                                challenge_id=challenge.id,
                                original_filename=image_info['original_filename'],
                                stored_filename=image_info['stored_filename'],
                                filepath=image_info['filepath'],
                                relative_path=image_info['relative_path'],
                                file_hash=image_info['hash'],
                                file_size=image_info['size'],
                                uploaded_by=current_user.id,
                                is_image=True
                            )
                            db.session.add(challenge_image)
                            uploaded_images.append(image_info)
                    except Exception as e:
                        flash(f'Error uploading image {image.filename}: {str(e)}', 'warning')
            
            # Update image URLs if new images were uploaded
            if uploaded_images:
                existing_imgs = json.loads(challenge.images) if challenge.images else []
                new_imgs = [{'url': img['url'], 'original_filename': img['original_filename']} for img in uploaded_images]
                all_imgs = existing_imgs + new_imgs
                challenge.images = json.dumps(all_imgs)
        
        db.session.commit()
        
        cache_service.invalidate_challenge(challenge_id)
        cache_service.invalidate_all_challenges()
        cache_service.invalidate_stats()
        cache_service.invalidate_scoreboard()
        
        flash(f'Challenge "{challenge.name}" updated successfully!', 'success')
        return redirect(url_for('admin.manage_challenges'))
    
    return _render_edit_challenge(challenge)


def _additional_challenge_flags(challenge_id):
    from models.branching import ChallengeFlag

    return ChallengeFlag.query.filter(
        ChallengeFlag.challenge_id == challenge_id,
        ChallengeFlag.flag_label.is_distinct_from('Primary Flag'),
    ).all()


def _render_edit_challenge(challenge):
    challenge_id = challenge.id
    existing_files = ChallengeFile.query.filter_by(challenge_id=challenge_id, is_image=False).all()
    existing_images = ChallengeFile.query.filter_by(challenge_id=challenge_id, is_image=True).all()
    existing_hints = Hint.query.filter_by(challenge_id=challenge_id).order_by(Hint.order).all()
    
    # Get primary flag to check is_regex status
    from models.branching import ChallengeFlag
    primary_flag = ChallengeFlag.query.filter_by(
        challenge_id=challenge_id,
        flag_label='Primary Flag'
    ).first()
    
    # Get existing additional flags
    additional_flags = _additional_challenge_flags(challenge_id)
    flag_rows = [primary_flag, *additional_flags] if primary_flag else additional_flags
    per_participant = challenge.docker_enabled and (
        not additional_flags or challenge.has_generated_flag(flag_rows)
    )
    from services.container_manager import dynamic_flag_prefix
    
    return render_template('admin/edit_challenge.html', 
                          challenge=challenge, 
                          existing_files=existing_files,
                          existing_images=existing_images,
                          existing_hints=existing_hints,
                          primary_flag=primary_flag,
                          additional_flags=additional_flags,
                          categories=Challenge.CATEGORIES,
                          per_participant=per_participant,
                          flag_prefix=dynamic_flag_prefix(challenge))


@admin_bp.route('/challenges/<int:challenge_id>/delete', methods=['POST'])
@admin_bp.route('/labs/<int:challenge_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_challenge(challenge_id):
    """Delete a challenge"""
    challenge = Challenge.query.get_or_404(challenge_id)
    
    # Delete associated data in correct order (respecting foreign key constraints)
    from models.branching import ChallengeFlag
    from models.hint import HintUnlock
    
    # Step 1: Delete solves (references challenge_flags.id)
    Solve.query.filter_by(challenge_id=challenge_id).delete()
    
    # Step 2: Delete submissions
    Submission.query.filter_by(challenge_id=challenge_id).delete()
    
    # Step 3: Delete hint unlocks (references hints.id)
    hint_ids = db.select(Hint.id).where(Hint.challenge_id == challenge_id)
    HintUnlock.query.filter(HintUnlock.hint_id.in_(hint_ids)).delete(synchronize_session=False)
    Hint.query.filter_by(challenge_id=challenge_id).delete()
    
    # Step 4: Delete all flags for this challenge
    ChallengeFlag.query.filter_by(challenge_id=challenge_id).delete()

    # Step 7a: Delete container instances and related events for this challenge
    try:
        from models.container import ContainerInstance, ContainerEvent
        from services.container_manager import container_orchestrator
        import docker

        # Stop and remove any real docker containers, then remove DB records
        instances = ContainerInstance.query.filter_by(challenge_id=challenge_id).all()
        for inst in instances:
            try:
                if container_orchestrator and container_orchestrator.docker_client:
                    try:
                        docker_container = container_orchestrator.docker_client.containers.get(inst.container_id)
                        docker_container.stop(timeout=10)
                        docker_container.remove()
                    except docker.errors.NotFound:
                        pass
                    except Exception as e:
                        current_app.logger.warning(f"Failed to stop/remove container {inst.container_id}: {e}")
            except Exception:
                # If the orchestrator itself isn't available, continue to delete DB records
                pass

            # Delete any container events referencing this instance
            ContainerEvent.query.filter_by(container_instance_id=inst.id).delete()
            # Delete the instance record
            db.session.delete(inst)

        # Also remove any container events that reference the challenge directly
        ContainerEvent.query.filter_by(challenge_id=challenge_id).delete()
    except Exception as e:
        current_app.logger.warning(f"Error cleaning up container records for challenge {challenge_id}: {e}")

    file_storage.delete_challenge_files(challenge_id)
    
    # Step 9: Delete file records from database
    ChallengeFile.query.filter_by(challenge_id=challenge_id).delete()
    
    # Step 10: Finally delete the challenge itself
    db.session.delete(challenge)
    db.session.commit()
    
    cache_service.invalidate_challenge(challenge_id)
    cache_service.invalidate_all_challenges()
    cache_service.invalidate_scoreboard()
    cache_service.invalidate_stats()
    
    return jsonify({'success': True, 'message': 'Challenge deleted'})


@admin_bp.route('/challenges/<int:challenge_id>/toggle-enabled', methods=['POST'])
@admin_bp.route('/labs/<int:challenge_id>/toggle-enabled', methods=['POST'])
@login_required
@admin_required
def toggle_challenge_enabled(challenge_id):
    """Toggle challenge enabled status"""
    challenge = Challenge.query.get_or_404(challenge_id)
    
    challenge.is_enabled = not challenge.is_enabled
    db.session.commit()
    
    cache_service.invalidate_challenge(challenge_id)
    cache_service.invalidate_all_challenges()
    cache_service.invalidate_stats()
    
    status = "enabled" if challenge.is_enabled else "disabled"
    return jsonify({
        'success': True,
        'is_enabled': challenge.is_enabled,
        'message': f'Challenge {challenge.name} {status}'
    })


def _delete_attachment(attachment, field):
    challenge = attachment.challenge
    if challenge:
        try:
            entries = json.loads(getattr(challenge, field) or '[]')
        except json.JSONDecodeError:
            entries = None
        if isinstance(entries, list):
            url = attachment.get_download_url()
            remaining = [
                entry for entry in entries
                if (entry.get('url') if isinstance(entry, dict) else entry) != url
            ]
            if remaining != entries:
                setattr(challenge, field, json.dumps(remaining))

    file_storage.delete_file(attachment.filepath)
    db.session.delete(attachment)
    db.session.commit()
    cache_service.invalidate_challenge(attachment.challenge_id)


@admin_bp.route('/challenges/files/<int:file_id>/delete', methods=['POST'])
@admin_bp.route('/labs/files/<int:file_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_challenge_file(file_id):
    """Delete a challenge file"""
    challenge_file = ChallengeFile.query.filter_by(id=file_id, is_image=False).first_or_404()
    _delete_attachment(challenge_file, 'files')
    return jsonify({'success': True, 'message': 'File deleted'})


@admin_bp.route('/challenges/images/<int:image_id>/delete', methods=['POST'])
@admin_bp.route('/labs/images/<int:image_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_challenge_image(image_id):
    """Delete a challenge image"""
    challenge_image = ChallengeFile.query.filter_by(id=image_id, is_image=True).first_or_404()
    _delete_attachment(challenge_image, 'images')
    return jsonify({'success': True, 'message': 'Image deleted'})


def _delete_flag_and_references(flag):
    Solve.query.filter_by(flag_id=flag.id).update({'flag_id': None})
    db.session.delete(flag)
    db.session.commit()
    cache_service.invalidate_challenge(flag.challenge_id)


@admin_bp.route('/challenges/flags/<int:flag_id>/delete', methods=['POST'])
@admin_bp.route('/labs/flags/<int:flag_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_challenge_flag(flag_id):
    """Delete an additional flag"""
    from models.branching import ChallengeFlag
    flag = ChallengeFlag.query.get_or_404(flag_id)
    
    if flag.flag_label == 'Primary Flag':
        return jsonify({'success': False, 'message': 'Cannot delete the primary flag'}), 400
        
    _delete_flag_and_references(flag)
    cache_service.invalidate_all_challenges()
    
    return jsonify({'success': True, 'message': 'Flag deleted'})


# User Management
@admin_bp.route('/users')
@login_required
@admin_required
def manage_users():
    """Manage users page"""
    users = User.query.all()
    return render_template('admin/users.html', users=users)


@admin_bp.route('/users/export')
@login_required
@admin_required
def export_users():
    import csv
    from io import StringIO
    from flask import Response
    from utils.identity import split_vit_name

    def csv_cell(value):
        if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + value
        return value

    output = StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(['ID', 'Username', 'Display name', 'Reg no', 'Email', 'Score',
                     'Solves', 'Role', 'Status', 'Created at', 'Last login'])
    for user in User.query.order_by(User.id):
        name, reg_no = split_vit_name(user.full_name, user.username)
        writer.writerow(map(csv_cell, (
            user.id, user.username, name, reg_no, user.email,
            None if user.is_admin else user.get_score(), user.get_solves_count(),
            'Admin' if user.is_admin else 'Participant',
            'Active' if user.is_active else 'Disabled', user.created_at, user.last_login,
        )))
    return Response(output.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=users.csv'})


@admin_bp.route('/users/<int:user_id>/toggle-admin', methods=['POST'])
@login_required
@admin_required
def toggle_admin(user_id):
    return jsonify(success=False, message='Admin access is configured in the environment.'), 403


@admin_bp.route('/users/<int:user_id>/toggle-active', methods=['POST'])
@login_required
@admin_required
def toggle_active(user_id):
    """Toggle active status for a user"""
    user = User.query.get_or_404(user_id)
    
    if user.id == current_user.id:
        return jsonify({'success': False, 'message': 'Cannot deactivate yourself'}), 400
    
    user.is_active = not user.is_active
    db.session.commit()
    cache_service.invalidate_scoreboard()
    
    return jsonify({
        'success': True,
        'is_active': user.is_active,
        'message': f'User {user.public_name} active status updated'
    })


# Points Management
@admin_bp.route('/users/<int:user_id>/adjust-points', methods=['POST'])
@login_required
@admin_required
def adjust_user_points(user_id):
    """Manually adjust user points by creating a solve adjustment"""
    user = User.query.get_or_404(user_id)
    if user.is_admin:
        return jsonify(success=False, message='Admin accounts do not have a score.'), 400

    data = request.get_json(silent=True)
    points = data.get('points', 0) if isinstance(data, dict) else None
    if type(points) is not int and not isinstance(points, str):
        return jsonify({'success': False, 'message': 'Points must be an integer'}), 400
    try:
        points_delta = int(points)
    except ValueError:
        return jsonify({'success': False, 'message': 'Points must be an integer'}), 400

    reason = data.get('reason', 'Manual adjustment by admin')
    
    if points_delta == 0:
        return jsonify({'success': False, 'message': 'Points delta cannot be zero'}), 400
    
    # Create a "virtual" solve record for tracking score adjustments
    # We'll create a challenge with ID 0 that represents manual adjustments
    adjustment = Solve(
        user_id=user_id,
        challenge_id=None,  # None indicates manual adjustment
        points_earned=points_delta,
        solved_at=datetime.utcnow()
    )
    
    db.session.add(adjustment)
    db.session.commit()
    log_audit_event(
        user_id=current_user.id,
        action='ADJUST_POINTS',
        details={'target_user_id': user_id, 'points': points_delta, 'reason': reason},
    )
    
    cache_service.invalidate_scoreboard()
    cache_service.invalidate_user(user_id)
    
    return jsonify({
        'success': True,
        'new_score': user.get_score(),
        'message': f'Adjusted {user.public_name} points by {points_delta:+d}. Reason: {reason}'
    })


@admin_bp.route('/users/<int:user_id>/solves', methods=['GET'])
@login_required
@admin_required
def get_user_solves(user_id):
    """Get solve history for a user including manual adjustments"""
    from models.submission import Solve
    from models.challenge import Challenge
    
    user = User.query.get_or_404(user_id)
    
    solves = db.session.query(Solve, Challenge).outerjoin(
        Challenge, Solve.challenge_id == Challenge.id
    ).filter(
        Solve.user_id == user_id
    ).order_by(Solve.solved_at.desc()).all()
    
    solve_list = []
    for solve, challenge in solves:
        solve_list.append({
            'challenge_name': challenge.name if challenge else None,
            'points': solve.points_earned,
            'solved_at': solve.solved_at.isoformat(),
            'is_adjustment': challenge is None,
            'reason': None  # Could add reason field to Solve model
        })
    
    return jsonify({
        'success': True,
        'solves': solve_list
    })


@admin_bp.route('/users/<int:user_id>/activity')
@login_required
@admin_required
def user_activity(user_id):
    """View detailed user activity with pagination"""
    from models.submission import Solve, Submission
    from models.challenge import Challenge
    from models.hint import HintUnlock
    from datetime import datetime
    
    user = User.query.get_or_404(user_id)
    page = request.args.get('page', 1, type=int)
    per_page = 10
    
    # Get all solves with challenges
    solves_query = db.session.query(Solve, Challenge).outerjoin(
        Challenge, Solve.challenge_id == Challenge.id
    ).filter(
        Solve.user_id == user_id
    ).order_by(Solve.solved_at.desc())
    
    solves_pagination = solves_query.paginate(page=page, per_page=per_page, error_out=False)
    
    # Get hints unlocked by this user
    hints_unlocked = HintUnlock.query.filter_by(user_id=user_id).order_by(HintUnlock.unlocked_at.desc()).all()
    
    # Get total stats
    total_solves = Solve.query.filter_by(user_id=user_id).filter(Solve.challenge_id.isnot(None)).count()
    total_submissions = Submission.query.filter_by(user_id=user_id).count()
    total_hints = len(hints_unlocked)
    total_score = user.get_score()
    recent_submissions = user.submissions.order_by(
        Submission.submitted_at.desc(), Submission.id.desc()
    ).limit(10).all()
    
    return render_template('admin/user_activity.html', 
                          user=user,
                          solves_pagination=solves_pagination,
                          hints_unlocked=hints_unlocked,
                          recent_submissions=recent_submissions,
                          total_solves=total_solves,
                          total_submissions=total_submissions,
                          total_hints=total_hints,
                          total_score=total_score,
                          now=datetime.utcnow())


# Notifications management
@admin_bp.route('/notifications', methods=['GET', 'POST'])
@login_required
@admin_required
def manage_notifications():
    """Admin page to create and send notifications to all users"""
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        body = request.form.get('body', '').strip()

        if not title or not body:
            flash('Title and body are required to send a notification', 'error')
            return redirect(url_for('admin.manage_notifications'))
        # Read play_sound option
        play_sound = request.form.get('play_sound') in ('true', 'on', '1')

        # Create notification record (persist whether recipients should play sound)
        notif = Notification(title=title, body=body, sent_by=current_user.id, play_sound=play_sound)
        db.session.add(notif)
        db.session.commit()

        # Broadcast via websocket
        try:
            WebSocketService.emit_notification(notif.to_dict())
        except Exception as e:
            current_app.logger.exception('Failed to emit notification via websocket')

        flash('Notification sent to all connected users', 'success')
        return redirect(url_for('admin.manage_notifications'))

    # GET: list recent notifications
    notifications = Notification.query.order_by(Notification.created_at.desc()).limit(50).all()
    from sqlalchemy import func
    from models.notification_read import NotificationRead

    sender_ids = {notification.sent_by for notification in notifications if notification.sent_by}
    senders = {user.id: user for user in User.query.filter(User.id.in_(sender_ids))}
    read_counts = dict(db.session.query(NotificationRead.notification_id, func.count())
                       .filter(NotificationRead.notification_id.in_([n.id for n in notifications]))
                       .group_by(NotificationRead.notification_id).all())
    return render_template('admin/notifications.html', notifications=notifications,
                           senders=senders, read_counts=read_counts)



# Settings
@admin_bp.route('/settings')
@login_required
@admin_required
def settings():
    """Platform settings"""
    from models.settings import Settings
    
    from importlib.metadata import version
    from os import getenv

    flask_version = version('flask')
    
    # Get CTF control settings
    ctf_settings = {
        'start_time': Settings.get('ctf_start_time'),
        'end_time': Settings.get('ctf_end_time'),
        'is_paused': Settings.get('ctf_paused', False),
        'status': Settings.get_ctf_status()
    }
    
    # Get all settings
    all_settings = Settings.get_all()
    
    return render_template('admin/settings.html', 
                         flask_version=flask_version,
                         app_version=current_app.config.get('APP_VERSION') or getenv('APP_VERSION', 'Unspecified'),
                         ctf_settings=ctf_settings,
                         settings=all_settings)


@admin_bp.route('/settings/event-config', methods=['POST'])
@login_required
@admin_required
def update_event_config():
    """Update event configuration."""
    if request.form.get('config_section') == 'scoreboard':
        try:
            update_scoreboard_config()
            flash('Scoreboard settings updated successfully', 'success')
        except Exception as e:
            flash(f'Error updating scoreboard: {e}', 'error')
        return redirect(url_for('admin.ctf_control'))

    ctf_name = request.form.get('ctf_name')
    if ctf_name is not None and not ctf_name.strip():
        flash('CTF name is required.', 'error')
        return redirect(url_for('admin.settings'))

    logo_file = request.files.get('ctf_logo')
    logo_data = None
    if logo_file and logo_file.filename:
        from services.image_sanitizer import InvalidImage, sanitize_image
        raw = logo_file.stream.read(current_app.config['AVATAR_MAX_BYTES'] * 4 + 1)
        try:
            if len(raw) > current_app.config['AVATAR_MAX_BYTES'] * 4:
                raise InvalidImage('The logo must be 8 MB or smaller.')
            # Re-encode so only pixels are stored; the logo is served publicly.
            logo_data, ext = sanitize_image(raw, max_side=1024)
        except InvalidImage as error:
            flash(f'Logo must be a PNG, JPEG or WebP image. {error}', 'error')
            return redirect(url_for('admin.settings'))

    try:
        if ctf_name is not None:
            Settings.set('ctf_name', ctf_name.strip(), 'string', 'Name of the CTF event')

        if 'event_subtitle' in request.form:
            event_subtitle = request.form['event_subtitle'].strip()
            Settings.set('event_subtitle', event_subtitle, 'string', 'Subtitle shown above the welcome heading')
        
        # Update CTF description
        if 'ctf_description' in request.form:
            ctf_description = request.form['ctf_description'].strip()
            Settings.set('ctf_description', ctf_description, 'string', 'Description of the CTF event')
        
        if request.form.get('config_section') != 'event':
            update_scoreboard_config()

        # Each settings card posts only its own fields; leave the others untouched.
        if 'first_blood_bonus' in request.form:
            try:
                first_blood_bonus = max(0, min(500, int(request.form['first_blood_bonus'])))
                Settings.set('first_blood_bonus', first_blood_bonus, 'int', 'Bonus points for first blood')
            except ValueError:
                pass  # Ignore invalid values

        decay_function = request.form.get('decay_function')
        if decay_function in ['logarithmic', 'parabolic']:
            Settings.set('decay_function', decay_function, 'string', 'Dynamic scoring decay function')
        cache_service.invalidate_scoreboard()
        
        # Handle logo upload
        if logo_data is not None:
            uploads_dir = current_app.config['LOGO_UPLOAD_FOLDER']
            os.makedirs(uploads_dir, exist_ok=True)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f'ctf_logo_{timestamp}.{ext}'
            with open(os.path.join(uploads_dir, filename), 'wb') as target:
                target.write(logo_data)
            Settings.set('ctf_logo', filename, 'string', 'Path to CTF logo image')
        
        flash('Event configuration updated successfully!', 'success')
    except Exception as e:
        flash(f'Error updating configuration: {str(e)}', 'error')
    
    return redirect(url_for('admin.settings'))


def update_scoreboard_config():
    from services.standings import frozen_snapshot, set_frozen
    from services.websocket import socketio

    visible = 'scoreboard_visible' in request.form
    Settings.set('scoreboard_visible', visible, 'bool', 'Show scoreboard to users')
    set_frozen('scoreboard_frozen' in request.form)
    socketio.emit('scoreboard_visibility', {'visible': visible}, namespace='/live', to='scoreboard_authenticated')
    socketio.emit('scoreboard_freeze', {'frozen': bool(frozen_snapshot())},
                  namespace='/live', to='scoreboard_authenticated')


@admin_bp.route('/settings/appearance', methods=['POST'])
@login_required
@admin_required
def update_appearance():
    palette = request.form.get('site_theme', Settings.site_palette())
    font = request.form.get('site_font', Settings.site_font())
    if palette not in Settings.SITE_PALETTES:
        flash('Choose one of the available colour palettes.', 'error')
    elif font not in Settings.SITE_FONTS:
        flash('Choose one of the available fonts.', 'error')
    else:
        Settings.set('site_theme', palette, description='Site colour palette')
        Settings.set('site_font', font, description='Site font')
        flash('Appearance settings saved.', 'success')

    return redirect(url_for('admin.settings'))


@admin_bp.route('/update-system-settings', methods=['POST'])
@login_required
@admin_required
def update_system_settings():
    """Update system settings (timezone and backup frequency)"""
    from models.settings import Settings
    from services.backup_scheduler import backup_scheduler
    
    try:
        # Update timezone
        timezone = request.form.get('timezone', 'UTC')
        Settings.set('timezone', timezone, 'string', 'Platform timezone')
        
        # Update backup frequency
        backup_frequency = request.form.get('backup_frequency', 'disabled')
        old_frequency = Settings.get('backup_frequency', 'disabled')
        Settings.set('backup_frequency', backup_frequency, 'string', 'Automatic backup frequency')
        
        # Clear last auto backup time if disabling backups
        if backup_frequency == 'disabled':
            Settings.set('last_auto_backup', None, 'datetime', 'Last automatic backup timestamp')
        
        # Reschedule backups if frequency changed
        if backup_frequency != old_frequency and backup_scheduler is not None:
            backup_scheduler.reschedule()
        
        flash('System settings updated successfully!', 'success')
    except Exception as e:
        flash(f'Error updating system settings: {str(e)}', 'error')
    
    return redirect(url_for('admin.settings'))


# CTF Control
@admin_bp.route('/ctf-control', methods=['GET', 'POST'])
@login_required
@admin_required
def ctf_control():
    """CTF control panel for scheduling and pausing"""
    from models.settings import Settings
    from datetime import datetime
    import pytz
    
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'set_times':
            start_time_str = request.form.get('start_time')
            end_time_str = request.form.get('end_time')
            
            # Get platform timezone
            tz_name = Settings.get('timezone', 'UTC')
            try:
                tz = pytz.timezone(tz_name)
            except pytz.UnknownTimeZoneError:
                tz = pytz.UTC
            
            schedule = {}
            for field, raw in (('start', start_time_str), ('end', end_time_str)):
                if raw:
                    try:
                        local_time = tz.localize(datetime.fromisoformat(raw))
                        schedule[field] = local_time.astimezone(pytz.UTC).replace(tzinfo=None)
                    except ValueError:
                        flash(f'Invalid {field} time format', 'error')
                        return redirect(url_for('admin.ctf_control'))

            start_time = schedule.get('start') if start_time_str else Settings.get('ctf_start_time')
            end_time = schedule.get('end') if end_time_str else Settings.get('ctf_end_time')
            if start_time and end_time and end_time <= start_time:
                flash('CTF end time must be after the start time.', 'error')
                return redirect(url_for('admin.ctf_control'))

            for field, value in schedule.items():
                Settings.set(f'ctf_{field}_time', value, 'datetime', f'CTF {field} time')
                flash(f'CTF {field} time set successfully!', 'success')
        
        elif action == 'clear_times':
            Settings.set('ctf_start_time', None, 'datetime')
            Settings.set('ctf_end_time', None, 'datetime')
            flash('CTF schedule cleared - CTF is now always running', 'success')
        
        elif action == 'pause':
            Settings.set('ctf_paused', True, 'bool', 'CTF paused status')
            flash('CTF paused - Submissions disabled', 'warning')
        
        elif action == 'resume':
            Settings.set('ctf_paused', False, 'bool', 'CTF paused status')
            flash('CTF resumed - Submissions enabled', 'success')
        
        return redirect(url_for('admin.ctf_control'))
    
    # Get current settings
    ctf_settings = {
        'start_time': Settings.get('ctf_start_time'),
        'end_time': Settings.get('ctf_end_time'),
        'is_paused': Settings.get('ctf_paused', False),
        'status': Settings.get_ctf_status()
    }
    
    from models.access_allowlist import AccessAllowlistEntry
    from services import exclusive_access

    allowlist = AccessAllowlistEntry.query.order_by(AccessAllowlistEntry.email)
    return render_template('admin/ctf_control.html', ctf_settings=ctf_settings,
                           exclusive_enabled=exclusive_access.is_enabled(),
                           allowlist_count=allowlist.count(), allowlist=allowlist.limit(500).all())


@admin_bp.post('/exclusive-access')
@login_required
@admin_required
def update_exclusive_access():
    """Turn Exclusive Access on or off, or replace / extend / clear its allowlist."""
    from services import exclusive_access

    action = request.form.get('action')
    if action in ('enable', 'disable'):
        exclusive_access.set_enabled(action == 'enable')
        log_audit_event(user_id=current_user.id, action=f'EXCLUSIVE_ACCESS_{action.upper()}')
        flash('Exclusive Access is on. Only listed emails and admins can use the site.'
              if action == 'enable' else 'Exclusive Access is off. Everyone can use the site.', 'success')
    elif action == 'upload':
        upload = request.files.get('allowlist_file')
        if upload is None or not upload.filename:
            flash('Choose an Excel (.xlsx) or CSV file to upload.', 'error')
            return redirect(url_for('admin.ctf_control') + '#exclusive-access')
        try:
            emails, skipped = exclusive_access.parse_allowlist(
                upload.filename, upload.stream.read(exclusive_access.MAX_UPLOAD_BYTES + 1))
        except exclusive_access.AllowlistError as error:
            flash(str(error), 'error')
            return redirect(url_for('admin.ctf_control') + '#exclusive-access')
        if not emails:
            flash('No @vitstudent.ac.in email addresses were found in that file.', 'error')
            return redirect(url_for('admin.ctf_control') + '#exclusive-access')
        keep = request.form.get('keep_existing') == 'on'
        total = exclusive_access.replace_allowlist(emails, keep_existing=keep)
        log_audit_event(user_id=current_user.id, action='EXCLUSIVE_ACCESS_LIST_UPLOAD',
                        details=f'{len(emails)} emails, total {total}, keep_existing={keep}')
        message = f'Loaded {len(emails)} email addresses. The list now has {total}.'
        if skipped:
            message += f' Skipped {len(skipped)} address(es) outside @vitstudent.ac.in, which cannot sign in.'
        flash(message, 'success')
    elif action == 'clear':
        exclusive_access.clear_allowlist()
        log_audit_event(user_id=current_user.id, action='EXCLUSIVE_ACCESS_LIST_CLEAR')
        flash('The access list is empty.', 'success')
    else:
        abort(400)
    return redirect(url_for('admin.ctf_control') + '#exclusive-access')


# Hint Management
@admin_bp.route('/hints/<int:hint_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_hint(hint_id):
    """Delete a hint"""
    hint = Hint.query.get_or_404(hint_id)
    challenge_id = hint.challenge_id
    paid_user_ids = {unlock.user_id for unlock in hint.unlocks if unlock.cost_paid}
    
    db.session.delete(hint)
    db.session.commit()
    
    cache_service.invalidate_challenge(challenge_id)
    if paid_user_ids:
        cache_service.invalidate_scoreboard()
        for user_id in paid_user_ids:
            cache_service.invalidate_user(user_id)
    
    return jsonify({
        'success': True,
        'message': 'Hint deleted successfully'
    })


@admin_bp.route('/hint-logs')
@login_required
@admin_required
def hint_logs():
    """View hint unlock logs"""
    from utils.timezone import get_platform_timezone

    def date_boundary(field, offset):
        try:
            day = date.fromisoformat(request.args.get(field, '')) + timedelta(days=offset)
            local = get_platform_timezone().localize(datetime.combine(day, time.min))
            return local.astimezone(timezone.utc).replace(tzinfo=None)
        except (ValueError, OverflowError):
            return None

    page = request.args.get('page', 1, type=int)
    query = HintUnlock.query
    user_search = request.args.get('user', '').strip()
    challenge_search = request.args.get('challenge', '').strip()
    if user_search:
        query = query.join(User).filter(db.or_(
            db.func.lower(User.username).contains(user_search.lower(), autoescape=True),
            db.func.lower(User.full_name).contains(user_search.lower(), autoescape=True),
        ))
    if challenge_search:
        query = query.join(Hint).join(Challenge).filter(
            db.func.lower(Challenge.name).contains(challenge_search.lower(), autoescape=True)
        )
    start = date_boundary('start_date', 0)
    end = date_boundary('end_date', 1)
    if start is not None:
        query = query.filter(HintUnlock.unlocked_at >= start)
    if end is not None:
        query = query.filter(HintUnlock.unlocked_at < end)

    hint_unlocks = query.order_by(HintUnlock.unlocked_at.desc(), HintUnlock.id.desc()).paginate(
        page=page, per_page=50, error_out=False
    )
    pagination_args = {key: value for key, value in request.args.items() if key != 'page'}
    return render_template('admin/hint_logs.html', hint_unlocks=hint_unlocks,
                           pagination_args=pagination_args)


@admin_bp.route('/hint-logs/api')
@login_required
@admin_required
def hint_logs_api():
    """Get hint unlock logs as JSON"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)
    user_id = request.args.get('user_id', type=int)
    challenge_id = request.args.get('challenge_id', type=int)
    
    query = HintUnlock.query
    
    # Apply filters
    if user_id:
        query = query.filter_by(user_id=user_id)
    if challenge_id:
        query = query.join(Hint).filter(Hint.challenge_id == challenge_id)
    
    hint_unlocks = query.order_by(HintUnlock.unlocked_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    logs = []
    for unlock in hint_unlocks.items:
        hint = unlock.hint
        challenge = hint.challenge if hint else None
        user = unlock.user
        
        logs.append({
            'id': unlock.id,
            'user': user.public_name if user else 'Unknown',
            'reg_no': user.reg_no if user else None,
            'user_id': unlock.user_id,
            'challenge': challenge.name if challenge else 'Unknown',
            'challenge_id': challenge.id if challenge else None,
            'hint_order': hint.order if hint else 0,
            'cost': unlock.cost_paid,
            'unlocked_at': unlock.unlocked_at.isoformat()
        })
    
    return jsonify({
        'success': True,
        'logs': logs,
        'total': hint_unlocks.total,
        'pages': hint_unlocks.pages,
        'current_page': hint_unlocks.page
    })


# ==================== Backup Management ====================

@admin_bp.route('/backups')
@login_required
@admin_required
def backups():
    """Backup management page"""
    return render_template('admin/backups.html')


@admin_bp.get('/api/versions')
@login_required
@admin_required
def technology_versions():
    """Versions of every component, for checking against vulnerability advisories."""
    from services.version_inventory import collect_versions

    response = jsonify(collect_versions())
    response.headers['Cache-Control'] = 'no-store'
    return response


@admin_bp.route('/backups/api/list')
@login_required
@admin_required
def list_backups():
    """List all available backups."""
    import json
    import os
    from datetime import datetime
    
    try:
        backup_dir = backup_paths.backup_dir()
        
        backups = []
        
        if backup_dir.exists():
            for backup_file in sorted(backup_dir.glob('backup_*.sql.gz'), reverse=True):
                backup_name = backup_file.name.removesuffix('.sql.gz')
                
                # Try to read metadata if it exists
                metadata_file = backup_dir / f'{backup_name}.json'
                if metadata_file.exists():
                    try:
                        with open(metadata_file, 'r') as f:
                            metadata = json.load(f)
                            backups.append(metadata)
                    except json.JSONDecodeError:
                        # Use file modification time as fallback, convert to ISO format
                        timestamp = datetime.fromtimestamp(backup_file.stat().st_mtime).isoformat()
                        backups.append({
                            'backup_name': backup_name,
                            'timestamp': timestamp,
                            'size_mb': round(backup_file.stat().st_size / (1024 * 1024), 2)
                        })
                else:
                    # Use file modification time as fallback, convert to ISO format
                    timestamp = datetime.fromtimestamp(backup_file.stat().st_mtime).isoformat()
                    backups.append({
                        'backup_name': backup_name,
                        'timestamp': timestamp,
                        'size_mb': round(backup_file.stat().st_size / (1024 * 1024), 2)
                    })
        
        return jsonify({'success': True, 'backups': backups})
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@admin_bp.route('/backups/api/create', methods=['POST'])
@login_required
@admin_required
def create_backup():
    """Create a manual database backup"""
    import gzip
    import json
    from datetime import datetime
    from pathlib import Path
    
    try:
        # Get database connection info
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI')
        
        backup_dir = backup_paths.backup_dir()
        
        # Generate backup name
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_name = f'backup_{timestamp}'
        backup_file = backup_dir / f'{backup_name}.sql.gz'
        
        # Determine optional components requested (JSON body or form)
        include_uploads = False
        include_redis = False
        try:
            data = request.get_json(silent=True) or {}
            include_uploads = bool(data.get('include_uploads'))
            include_redis = bool(data.get('include_redis'))
        except Exception:
            include_uploads = request.form.get('include_uploads') == 'on'
            include_redis = request.form.get('include_redis') == 'on'

        # Export database to SQL dump
        import pymysql
        from urllib.parse import urlparse
        
        parsed = urlparse(db_uri)
        conn = pymysql.connect(
            host=parsed.hostname,
            port=parsed.port or 3306,
            user=parsed.username,
            password=parsed.password,
            database=parsed.path.lstrip('/')
        )
        
        cursor = conn.cursor()
        
        # Get all tables
        cursor.execute("SHOW TABLES")
        tables = [table[0] for table in cursor.fetchall()]
        
        # Create SQL dump
        sql_dump = []
        sql_dump.append(f"-- Database backup: {backup_name}")
        sql_dump.append(f"-- Timestamp: {datetime.now().isoformat()}")
        sql_dump.append("SET FOREIGN_KEY_CHECKS=0;")
        
        for table in tables:
            # Get CREATE TABLE statement
            cursor.execute(f"SHOW CREATE TABLE `{table}`")
            create_table = cursor.fetchone()[1]
            sql_dump.append(f"\n-- Table: {table}")
            sql_dump.append(f"DROP TABLE IF EXISTS `{table}`;")
            sql_dump.append(create_table + ";")
            
            # Get table data
            cursor.execute(f"SELECT * FROM `{table}`")
            rows = cursor.fetchall()
            
            if rows:
                cursor.execute(f"DESCRIBE `{table}`")
                columns = [col[0] for col in cursor.fetchall()]
                
                for row in rows:
                    values = []
                    for value in row:
                        if value is None:
                            values.append('NULL')
                        elif isinstance(value, (int, float)):
                            values.append(str(value))
                        elif isinstance(value, datetime):
                            values.append(f"'{value.isoformat()}'")
                        else:
                            # Escape single quotes
                            escaped = str(value).replace("'", "''")
                            values.append(f"'{escaped}'")
                    
                    sql_dump.append(f"INSERT INTO `{table}` VALUES ({', '.join(values)});")
        
        sql_dump.append("SET FOREIGN_KEY_CHECKS=1;")
        
        conn.close()
        
        # Write compressed backup
        with gzip.open(backup_file, 'wt', encoding='utf-8') as f:
            f.write('\n'.join(sql_dump))
        
        # Prepare components metadata
        components = {'database': True, 'uploads': False, 'redis': False}
        sizes = {
            'database_mb': round(backup_file.stat().st_size / (1024 * 1024), 2),
            'uploads_mb': 0,
            'redis_mb': 0
        }

        # Include uploads if requested
        if include_uploads:
            try:
                uploads_dir = Path(current_app.config.get('UPLOAD_FOLDER', 'static/uploads'))
                uploads_archive = backup_dir / f"{backup_name}_uploads.tar.gz"
                if uploads_dir.exists():
                    import tarfile
                    with tarfile.open(uploads_archive, 'w:gz') as tar:
                        tar.add(uploads_dir, arcname='uploads')
                    components['uploads'] = True
                    sizes['uploads_mb'] = round(uploads_archive.stat().st_size / (1024 * 1024), 2)
            except Exception as e:
                current_app.logger.warning(f"Failed to include uploads in manual backup: {e}")

        # Include redis snapshot if requested (best-effort)
        if include_redis:
            try:
                import redis as redislib
                redis_url = current_app.config.get('REDIS_URL')
                if redis_url:
                    r = redislib.from_url(redis_url)
                    try:
                        r.bgsave()
                    except Exception:
                        try:
                            r.save()
                        except Exception:
                            pass

                    try:
                        cfg = r.config_get('dir')
                        dirpath = cfg.get('dir') if isinstance(cfg, dict) else None
                        dbfile = r.config_get('dbfilename')
                        filename = dbfile.get('dbfilename') if isinstance(dbfile, dict) else None
                        if dirpath and filename:
                            dump_path = Path(dirpath) / filename
                            if dump_path.exists():
                                import shutil
                                target = backup_dir / f"{backup_name}_redis.rdb"
                                shutil.copy2(dump_path, target)
                                components['redis'] = True
                                sizes['redis_mb'] = round(target.stat().st_size / (1024 * 1024), 2)
                    except Exception:
                        current_app.logger.debug('Could not copy redis dump file; skipping')
            except Exception as e:
                current_app.logger.warning(f"Failed to include redis in manual backup: {e}")

        # Create metadata
        metadata = {
            'backup_name': backup_name,
            'timestamp': datetime.now().isoformat(),
            'database': parsed.path.lstrip('/'),
            'tables': len(tables),
            'size_mb': sizes['database_mb'],
            'components': components,
            'sizes': sizes
        }
        
        metadata_file = backup_dir / f'{backup_name}.json'
        with open(metadata_file, 'w') as f:
            json.dump(metadata, f, indent=2)

        return jsonify({
            'success': True,
            'message': 'Backup created successfully',
            'backup': metadata
        })
            
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


def _valid_backup_name(name):
    return isinstance(name, str) and re.fullmatch(r'backup_[A-Za-z0-9_-]+', name) is not None


@admin_bp.route('/backups/api/restore', methods=['POST'])
@login_required
@admin_required
def restore_backup():
    """Restore from a backup"""
    import gzip
    
    data = request.get_json()
    backup_name = data.get('backup_name')
    
    if not _valid_backup_name(backup_name):
        return jsonify({'success': False, 'error': 'Invalid backup name'})
    
    try:
        backup_dir = backup_paths.backup_dir()
        backup_file = backup_dir / f'{backup_name}.sql.gz'
        
        if not backup_file.exists():
            return jsonify({'success': False, 'error': 'Backup file not found'})
        
        # Read and execute SQL dump
        import pymysql
        from urllib.parse import urlparse
        
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI')
        parsed = urlparse(db_uri)
        
        conn = pymysql.connect(
            host=parsed.hostname,
            port=parsed.port or 3306,
            user=parsed.username,
            password=parsed.password,
            database=parsed.path.lstrip('/'),
            charset='utf8mb4'
        )
        
        cursor = conn.cursor()
        
        # Disable foreign key checks for restore
        cursor.execute('SET FOREIGN_KEY_CHECKS=0')
        
        # Read backup file
        with gzip.open(backup_file, 'rt', encoding='utf-8') as f:
            sql_content = f.read()
        
        # Parse SQL to extract only INSERT statements (skip DROP/CREATE)
        # We only want to restore DATA, not recreate table structures
        statements = []
        current_statement = []
        
        for line in sql_content.split('\n'):
            line = line.strip()
            
            # Skip comments and empty lines
            if line.startswith('--') or not line:
                continue
            
            # Skip DROP TABLE and CREATE TABLE statements
            # We only want INSERT statements (data restoration)
            if line.upper().startswith('DROP TABLE') or line.upper().startswith('CREATE TABLE'):
                continue
            
            current_statement.append(line)
            
            # Check if statement is complete (ends with semicolon)
            if line.endswith(';'):
                full_statement = ' '.join(current_statement).strip()
                if full_statement:
                    statements.append(full_statement)
                current_statement = []
        
        # Add any remaining statement
        if current_statement:
            full_statement = ' '.join(current_statement).strip()
            if full_statement and full_statement.endswith(';'):
                statements.append(full_statement)
        
        # Get list of tables to clear
        cursor.execute("SHOW TABLES")
        tables = [table[0] for table in cursor.fetchall()]
        
        # Clear all existing data from tables (DELETE, not DROP)
        tables_cleared = 0
        for table in tables:
            try:
                # Skip system/migration tables if any
                if table in ['alembic_version', 'migrations']:
                    continue
                cursor.execute(f"DELETE FROM `{table}`")
                tables_cleared += 1
            except pymysql.err.Error as e:
                # Some tables might fail, continue with others
                pass
        
        # Execute INSERT statements with proper error handling
        errors = []
        success_count = 0
        
        for i, statement in enumerate(statements):
            try:
                # Only process SET and INSERT statements
                if statement.upper().startswith('SET '):
                    cursor.execute(statement)
                    success_count += 1
                elif statement.upper().startswith('INSERT '):
                    cursor.execute(statement)
                    success_count += 1
                    
            except pymysql.err.Error as e:
                error_msg = f"Statement {i+1}: {str(e)[:100]}"
                errors.append(error_msg)
                # Continue with other statements instead of failing completely
                continue
        
        # Re-enable foreign key checks
        cursor.execute('SET FOREIGN_KEY_CHECKS=1')
        
        conn.commit()
        conn.close()
        
        # Clear all caches
        from services.cache import cache_service
        from scripts.db_schema import normalize_challenge_categories
        with db.engine.begin() as schema_conn:
            normalize_challenge_categories(schema_conn)
        cache_service.clear_all()

        if errors and success_count == 0:
            return jsonify({
                'success': False,
                'error': f'Restore failed. No data could be restored. Errors: {"; ".join(errors[:3])}'
            })
        elif errors:
            return jsonify({
                'success': True,
                'message': f'Backup restored! Cleared {tables_cleared} tables and inserted {success_count} records. Some minor errors occurred but restore succeeded. All caches cleared.',
                'warnings': errors[:5]  # Show first 5 errors
            })
        else:
            return jsonify({
                'success': True,
                'message': f'Backup restored successfully! Cleared {tables_cleared} tables and inserted {success_count} records. All caches cleared.'
            })
            
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@admin_bp.route('/backups/api/delete', methods=['POST'])
@login_required
@admin_required
def delete_backup():
    """Delete a backup"""
    data = request.get_json()
    backup_name = data.get('backup_name')
    
    if not _valid_backup_name(backup_name):
        return jsonify({'success': False, 'error': 'Invalid backup name'})
    
    try:
        backup_dir = backup_paths.backup_dir()
        backup_file = backup_dir / f'{backup_name}.sql.gz'
        metadata_file = backup_dir / f'{backup_name}.json'
        
        # Delete files, including the uploads archive and Redis snapshot taken with it
        if backup_file.exists():
            backup_file.unlink()
        if metadata_file.exists():
            metadata_file.unlink()
        for companion in (f'{backup_name}_uploads.tar.gz', f'{backup_name}_redis.rdb'):
            (backup_dir / companion).unlink(missing_ok=True)

        return jsonify({'success': True, 'message': 'Backup deleted successfully'})
            
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@admin_bp.route('/backups/api/download/<backup_name>')
@login_required
@admin_required
def download_backup(backup_name):
    """Download a backup file"""
    from flask import send_file
    
    if not _valid_backup_name(backup_name):
        flash('Invalid backup name', 'error')
        return redirect(url_for('admin.backups'))
    
    try:
        backup_dir = backup_paths.backup_dir()
        backup_file = backup_dir / f'{backup_name}.sql.gz'
        
        if not backup_file.exists():
            flash('Backup file not found', 'error')
            return redirect(url_for('admin.backups'))
        
        return send_file(
            backup_file,
            as_attachment=True,
            download_name=f'{backup_name}.sql.gz',
            mimetype='application/gzip'
        )
        
    except Exception as e:
        flash(f'Download failed: {str(e)}', 'error')
        return redirect(url_for('admin.backups'))


@admin_bp.route('/backups/api/upload', methods=['POST'])
@login_required
@admin_required
def upload_backup():
    """Upload a backup file for restoration"""
    from datetime import datetime
    import json
    
    try:
        if 'backup_file' not in request.files:
            return jsonify({'success': False, 'error': 'No file uploaded'})
        
        file = request.files['backup_file']
        
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'})
        
        filename = secure_filename(file.filename)
        if not filename.endswith('.sql.gz'):
            return jsonify({'success': False, 'error': 'Invalid file type. Must be .sql.gz'})
        
        # Generate name if not already in backup format
        backup_name = filename.removesuffix('.sql.gz')
        if not backup_name.startswith('backup_'):
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            backup_name = f'backup_uploaded_{timestamp}'

        if not _valid_backup_name(backup_name):
            return jsonify({'success': False, 'error': 'Invalid backup name'})
        
        backup_dir = backup_paths.backup_dir()
        backup_file = backup_dir / f'{backup_name}.sql.gz'
        file.save(backup_file)
        
        # Create metadata
        metadata = {
            'backup_name': backup_name,
            'timestamp': datetime.now().isoformat(),
            'uploaded': True,
            'original_filename': filename,
            'size_mb': backup_file.stat().st_size / (1024 * 1024)
        }
        
        metadata_file = backup_dir / f'{backup_name}.json'
        with open(metadata_file, 'w') as f:
            json.dump(metadata, f, indent=2)
        
        return jsonify({
            'success': True,
            'message': 'Backup uploaded successfully',
            'backup': metadata
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


# ==================== Docker Container Management ====================

@admin_bp.route('/docker/settings', methods=['GET', 'POST'])
@login_required
@admin_required
def docker_settings():
    """Configure Docker connection and settings"""
    from models.settings import DockerSettings
    from services.container_manager import container_orchestrator
    
    settings = DockerSettings.get_config()
    
    if request.method == 'POST':
        from math import isfinite

        try:
            cpu_percent = float(request.form.get('max_cpu_percent', settings.max_cpu_percent or 0))
            memory_mb = int(request.form.get('max_memory_mb', settings.max_memory_mb or 0))
            if not isfinite(cpu_percent) or not 0 <= cpu_percent <= 100 or memory_mb < 0:
                raise ValueError
        except (TypeError, ValueError):
            flash('Enter a CPU percentage from 0 to 100 and a memory limit of at least 0 MB.', 'error')
            return redirect(url_for('admin.docker_settings'))

        # Update basic settings
        settings.hostname = request.form.get('hostname') or None
        settings.tls_enabled = request.form.get('tls_enabled') == 'true'
        settings.max_containers_per_user = int(request.form.get('max_containers_per_user', 1))
        settings.container_lifetime_minutes = int(request.form.get('container_lifetime_minutes', 15))
        settings.revert_cooldown_minutes = int(request.form.get('revert_cooldown_minutes', 5))
        settings.port_range_start = int(request.form.get('port_range_start', 30000))
        settings.port_range_end = int(request.form.get('port_range_end', 60000))
        settings.auto_cleanup_on_solve = request.form.get('auto_cleanup_on_solve') == 'true'
        settings.cleanup_stale_containers = request.form.get('cleanup_stale_containers') == 'true'
        settings.stale_container_hours = int(request.form.get('stale_container_hours', 2))
        settings.allowed_repositories = request.form.get('allowed_repositories', '').strip()
        settings.max_concurrent_containers = request.form.get(
            'max_concurrent_containers', settings.max_concurrent_containers, type=int)
        settings.max_cpu_percent = cpu_percent
        settings.max_memory_mb = memory_mb
        
        try:
            for field in ('ca_cert', 'client_cert', 'client_key'):
                if not settings.tls_enabled:
                    setattr(settings, field, None)
                    continue
                upload = request.files.get(field)
                pasted = request.form.get(f'{field}_pem', '').strip()
                if upload and upload.filename:
                    setattr(settings, field, upload.read().decode('utf-8'))
                elif pasted:
                    setattr(settings, field, pasted + '\n')
        except UnicodeDecodeError:
            db.session.rollback()
            flash('TLS certificate and key files must contain UTF-8 text.', 'error')
            return redirect(url_for('admin.docker_settings'))
        
        db.session.commit()
        
        # Reinitialize Docker client
        container_orchestrator._client_initialized = False
        container_orchestrator._init_docker_client()
        
        flash('Docker settings updated successfully', 'success')
        return redirect(url_for('admin.docker_settings'))
    
    container_orchestrator._ensure_docker_client()
    client = container_orchestrator.docker_client
    return render_template('admin/docker_settings.html', docker_settings=settings,
                           docker_connected=client is not None)


@admin_bp.route('/docker/status')
@login_required
@admin_required
def docker_status():
    """View all active containers"""
    from models.container import ContainerInstance
    from models.settings import DockerSettings
    from sqlalchemy import or_
    
    now = datetime.utcnow()

    def lapsed(c):
        return c.status in ('starting', 'running') and c.expires_at is not None and c.expires_at <= now

    active = ContainerInstance.status.in_(['starting', 'running'])
    containers = ContainerInstance.query.filter(
        or_(active, ContainerInstance.status.in_(['expired', 'error']))
    ).order_by(ContainerInstance.started_at.desc()).all()
    limits = DockerSettings.get_config()
    ports = {c.host_port for c in containers
             if c.status in ('starting', 'running') and c.host_port is not None
             and limits.port_range_start <= c.host_port <= limits.port_range_end}
    stats = {
        'running': sum(c.status == 'running' and not lapsed(c) for c in containers),
        'expired': sum(c.status == 'expired' or lapsed(c) for c in containers),
        'error': sum(c.status == 'error' for c in containers),
        'ports': len(ports),
        'port_capacity': limits.port_range_end - limits.port_range_start + 1,
    }
    
    # Enrich with user and challenge info
    container_data = []
    for c in containers:
        container_data.append({
            'id': c.id,
            'user': c.user.public_name if c.user else 'Unknown',
            'reg_no': c.user.reg_no if c.user else None,
            'challenge': c.challenge.name if c.challenge else 'Unknown',
            'container_id': c.container_id[:12] if c.container_id else 'N/A',
            'host_port': c.host_port,
            'status': 'expired' if lapsed(c) else c.status,
            'started_at': c.started_at,
            'expires_at': c.expires_at,
            'remaining_time': c.get_remaining_time() if c.expires_at else 'N/A'
        })
    
    return render_template('admin/docker_status.html', containers=container_data, stats=stats,
                           has_active_containers=any(c.status in ('starting', 'running') for c in containers))


@admin_bp.route('/docker/containers/<int:container_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_container(container_id):
    """Admin force-delete a container"""
    from models.container import ContainerInstance
    from services.container_manager import container_orchestrator
    import docker
    
    try:
        container = ContainerInstance.query.get_or_404(container_id)
        
        # Stop Docker container
        try:
            if container_orchestrator.docker_client:
                docker_container = container_orchestrator.docker_client.containers.get(container.container_id)
                docker_container.stop(timeout=10)
                docker_container.remove()
        except docker.errors.NotFound:
            pass  # Already removed
        except Exception as e:
            current_app.logger.error(f"Failed to stop container: {e}")
        
        # Update database
        container.status = 'stopped'
        container.stopped_at = datetime.utcnow()
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Container deleted successfully'
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@admin_bp.route('/docker/containers/delete-all', methods=['POST'])
@login_required
@admin_required
def delete_all_containers():
    """Delete all running containers"""
    from models.container import ContainerInstance
    from services.container_manager import container_orchestrator
    import docker
    
    try:
        containers = ContainerInstance.query.filter(
            ContainerInstance.status.in_(['starting', 'running'])
        ).all()
        
        deleted_count = 0
        for container in containers:
            try:
                if container_orchestrator.docker_client:
                    docker_container = container_orchestrator.docker_client.containers.get(container.container_id)
                    docker_container.stop(timeout=10)
                    docker_container.remove()
            except docker.errors.NotFound:
                pass
            except Exception as e:
                current_app.logger.error(f"Failed to stop container {container.id}: {e}")
            
            container.status = 'stopped'
            container.stopped_at = datetime.utcnow()
            deleted_count += 1
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': f'Deleted {deleted_count} containers'
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@admin_bp.route('/docker/images')
@login_required
@admin_required
def list_docker_images():
    """List available Docker images"""
    from services.container_manager import container_orchestrator
    
    result = container_orchestrator.list_available_images(
        include_disallowed=request.args.get('include_disallowed') == '1')
    return jsonify(result)


@admin_bp.route('/dynamic-flags')
@login_required
@admin_required
def dynamic_flags_monitor():
    """Admin interface to monitor and verify dynamic flags for all active containers"""
    from models.container import ContainerInstance
    from services.cache import cache_service
    from services.container_manager import dynamic_flag_prefix
    
    # Get all active containers (running or starting)
    active_containers = ContainerInstance.query.filter(
        ContainerInstance.status.in_(['starting', 'running'])
    ).order_by(ContainerInstance.created_at.desc()).all()
    
    challenges = Challenge.query.filter_by(docker_enabled=True).order_by(Challenge.name).all()
    running_counts = dict(db.session.query(
        ContainerInstance.challenge_id, db.func.count(ContainerInstance.id)
    ).filter_by(status='running').group_by(ContainerInstance.challenge_id).all())
    users = User.query.order_by(User.username).all()
    
    # Build detailed container info with flag data
    container_data = []
    for container in active_containers:
        # Get expected flag from multiple sources
        expected_flag = container.get_expected_flag()
        
        mapping_key = f"dynamic_flag_mapping:{container.challenge_id}:user_{container.user_id}"
        cached_mapping = cache_service.get(mapping_key)
        
        # Check session cache
        session_cache = cache_service.get(f"dynamic_flag:{container.session_id}")
        
        container_data.append({
            'container': {
                'id': container.id,
                'session_id': container.session_id,
                'container_id': container.container_id,
                'docker_image': container.docker_image or '',
                'status': container.status,
                'created_at': container.created_at.isoformat() if container.created_at else None,
                'expires_at': container.expires_at.isoformat() if container.expires_at else None,
                'challenge_id': container.challenge_id,
                'user_id': container.user_id,
            },
            'challenge_name': container.challenge.name if container.challenge else 'Unknown',
            'user': container.user.public_name if container.user else 'Unknown',
            'reg_no': container.user.reg_no if container.user else None,
            'is_admin': bool(container.user and container.user.is_admin),
            'expected_flag': expected_flag,
            'flag_in_db': container.dynamic_flag,
            'flag_in_cache_mapping': cached_mapping,
            'flag_in_session_cache': session_cache,
            'flag_sources': {
                'db': bool(container.dynamic_flag),
                'mapping': bool(cached_mapping),
                'session': bool(session_cache)
            },
            'is_consistent': (
                container.dynamic_flag == expected_flag if expected_flag else True
            ),
            'remaining_time': container.get_remaining_time(),
            'is_expired': container.is_expired()
        })
    
    return render_template('admin/dynamic_flags.html', containers=container_data,
                           active_count=len(active_containers), users=users,
                           challenges=challenges, running_counts=running_counts,
                           flag_prefix=dynamic_flag_prefix)


@admin_bp.route('/dynamic-flags/verify', methods=['POST'])
@login_required
@admin_required
def verify_dynamic_flag():
    """Verify a Docker flag for a user and challenge or a specific container."""
    import hmac
    import re
    from models.container import ContainerInstance
    from services.container_manager import dynamic_flag_prefix
    from utils.flag_hmac import generate_hmac_flag

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, error='Expected a JSON object'), 400
    container_id = data.get('container_id')
    submitted_flag = data.get('submitted_flag')

    if not isinstance(submitted_flag, str) or not submitted_flag.strip():
        return jsonify(success=False, error='A submitted flag is required'), 400

    container = None
    if container_id is not None:
        if type(container_id) is not int:
            return jsonify(success=False, error='Invalid container ID'), 400
        container = db.session.get(ContainerInstance, container_id)
        if not container:
            return jsonify(success=False, error='Container not found'), 404
        user_id, challenge_id = container.user_id, container.challenge_id
    else:
        user_id, challenge_id = data.get('user_id'), data.get('challenge_id')
        if type(user_id) is not int or type(challenge_id) is not int:
            return jsonify(success=False, error='Select a user and a Docker challenge'), 400

    user = db.session.get(User, user_id)
    challenge = db.session.get(Challenge, challenge_id)
    if not user or not challenge or not challenge.docker_enabled:
        return jsonify(success=False, error='User or Docker challenge not found'), 404

    def matches(expected, submitted):
        if not challenge.flag_case_sensitive:
            expected, submitted = expected.lower(), submitted.lower()
        return hmac.compare_digest(expected.encode(), submitted.encode())

    expected = generate_hmac_flag(challenge_id, None, user_id, dynamic_flag_prefix(challenge))
    valid = matches(expected, submitted_flag.strip())
    if not valid and not re.fullmatch(r'[^{]*\{[0-9a-fA-F]{64}\}', submitted_flag.strip()):
        legacy = (container.get_expected_flag() if container else
                  cache_service.get(f'dynamic_flag_mapping:{challenge_id}:user_{user_id}'))
        if legacy and matches(legacy, submitted_flag):
            expected, valid = legacy, True

    result = {'success': True, 'verification': {
        'valid': valid, 'expected': expected, 'submitted': submitted_flag,
    }}
    if container:
        result['container'] = {
            'id': container.id,
            'challenge_name': challenge.name,
            'user': user.public_name,
            'reg_no': user.reg_no,
            'status': container.status,
            'is_expired': container.is_expired()
        }
    return jsonify(result)


@admin_bp.route('/dynamic-flags/check-uniqueness', methods=['POST'])
@login_required
@admin_required
def check_flag_uniqueness():
    """Check if dynamic flags are unique across containers and detect any collisions"""
    from models.container import ContainerInstance
    from collections import defaultdict
    
    # Get all active containers with dynamic flags
    containers = ContainerInstance.query.filter(
        ContainerInstance.status.in_(['starting', 'running']),
        ContainerInstance.dynamic_flag.isnot(None)
    ).all()
    
    # Track flags by value to detect duplicates
    flag_registry = defaultdict(list)
    
    for container in containers:
        if container.dynamic_flag:
            flag_registry[container.dynamic_flag].append({
                'container_id': container.id,
                'challenge_id': container.challenge_id,
                'challenge_name': container.challenge.name if container.challenge else 'Unknown',
                'user_id': container.user_id,
                'user': container.user.public_name if container.user else 'Unknown',
                'reg_no': container.user.reg_no if container.user else None,
                'created_at': container.created_at.isoformat()
            })
    
    # Find duplicates (flags used by multiple containers)
    duplicates = {
        flag: instances 
        for flag, instances in flag_registry.items() 
        if len(instances) > 1
    }
    
    return jsonify({
        'success': True,
        'total_active_containers': len(containers),
        'unique_flags': len(flag_registry),
        'duplicates_found': len(duplicates),
        'duplicates': duplicates,
        'is_robust': not duplicates
    })

@admin_bp.route('/submissions')
@login_required
@admin_required
def submissions():
    from models.submission import Submission
    from models.user import User
    from models.challenge import Challenge

    page = request.args.get('page', 1, type=int)
    challenge_id = request.args.get('challenge_id', None, type=int)
    user_id = request.args.get('user_id', None, type=int)
    correct_only = request.args.get('correct_only', None)

    from sqlalchemy.orm import joinedload
    from models.challenge import Challenge
    challenge_type = request.args.get('challenge_type', '')
    query = Submission.query.options(joinedload(Submission.user), joinedload(Submission.challenge))
    if challenge_type in ('dynamic', 'static'):
        query = query.filter(Submission.challenge.has(Challenge.docker_enabled == (challenge_type == 'dynamic')))

    if challenge_id:
        query = query.filter(Submission.challenge_id == challenge_id)
    if user_id:
        query = query.filter(Submission.user_id == user_id)
    if correct_only == '1':
        query = query.filter(Submission.is_correct == True)
    elif correct_only == '0':
        query = query.filter(Submission.is_correct == False)

    submissions = query.order_by(Submission.submitted_at.desc()).paginate(
        page=page, per_page=50, error_out=False
    )

    challenges = Challenge.query.order_by(Challenge.name).all()
    users = User.query.order_by(User.username).all()

    return render_template('admin/submissions.html',
                           submissions=submissions,
                           challenges=challenges,
                           users=users,
                           pagination_args={key: value for key, value in request.args.items() if key != 'page'})


@admin_bp.route('/submissions/export')
@login_required
@admin_required
def export_submissions():
    import csv
    import io
    from models.submission import Submission
    from flask import Response

    challenge_id = request.args.get('challenge_id', None, type=int)
    user_id = request.args.get('user_id', None, type=int)
    correct_only = request.args.get('correct_only', None)

    from sqlalchemy.orm import joinedload
    from models.challenge import Challenge
    challenge_type = request.args.get('challenge_type', '')
    query = Submission.query.options(joinedload(Submission.user), joinedload(Submission.challenge))
    if challenge_type in ('dynamic', 'static'):
        query = query.filter(Submission.challenge.has(Challenge.docker_enabled == (challenge_type == 'dynamic')))
    if challenge_id:
        query = query.filter(Submission.challenge_id == challenge_id)
    if correct_only == '1':
        query = query.filter(Submission.is_correct == True)
    elif correct_only == '0':
        query = query.filter(Submission.is_correct == False)

    if user_id:
        query = query.filter(Submission.user_id == user_id)
    subs = query.order_by(Submission.submitted_at.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['ID', 'Time', 'Username', 'Challenge', 'Challenge Type', 'Flag Submitted', 'Correct', 'IP Address'])

    for s in subs:
        writer.writerow([
            s.id,
            s.submitted_at.strftime('%Y-%m-%d %H:%M:%S') if s.submitted_at else '',
            s.user.username if s.user else s.user_id,
            s.challenge.name if s.challenge else s.challenge_id,
            ('Dynamic' if s.challenge.docker_enabled else 'Static') if s.challenge else '',
            s.submitted_flag,
            'Yes' if s.is_correct else 'No',
            s.ip_address or ''
        ])

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=submissions.csv'}
    )
