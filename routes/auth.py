import re
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from authlib.integrations.flask_client import OAuth
from authlib.integrations.base_client import OAuthError
from flask import Blueprint, abort, current_app, flash, g, get_flashed_messages, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from joserfc.errors import JoseError
from redis.exceptions import RedisError
from requests.exceptions import RequestException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from models import db
from models.user import User
from routes.arena import arena_page
from security_utils import CSRFProtection
from services.cache import cache_service
from services.image_sanitizer import InvalidImage, sanitize_image
from utils.audit import log_audit_event
from utils.identity import first_name, initials, split_vit_name


auth_bp = Blueprint('auth', __name__)
AVATAR_MIMETYPES = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp'}
oauth = OAuth()
oauth.register(
    'google',
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile', 'code_challenge_method': 'S256', 'default_timeout': 10},
)


def google_login_configured():
    secret = current_app.secret_key
    if not current_app.testing and (
        not secret or len(secret) < 32 or secret.startswith(('dev-secret-key', 'change-this'))
    ):
        return False
    return all(current_app.config.get(key) for key in (
        'GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET', 'GOOGLE_REDIRECT_URI',
    ))


def _local_next(value):
    if not value:
        return None
    decoded = unquote(value)
    if (not decoded.startswith('/') or decoded.startswith('//') or '\\' in decoded
            or any(ord(char) < 32 for char in decoded)):
        return None
    return value if not urlsplit(decoded).netloc else None


def _google_identity(claims):
    if not claims or claims.get('email_verified') is not True:
        return None
    email = claims.get('email')
    subject = claims.get('sub')
    if not isinstance(email, str) or len(email) > 120 or not isinstance(subject, str) or not 0 < len(subject) <= 255:
        return None
    email = email.lower()
    domain = email.rsplit('@', 1)[-1]
    if domain not in ('vitstudent.ac.in', 'vit.ac.in') or claims.get('hd') != domain:
        return None
    from services.login_allowlist import allowed
    if not allowed(email):
        return None
    return subject, email


def _sign_in_google_user(subject, email, name):
    # Google subject identifies returning users. A verified Workspace address can
    # claim a matching old participant row once, retaining its ID and progress.
    for _ in range(3):
        user = User.query.filter_by(google_sub=subject).first()
        email_matches = User.query.filter(func.lower(User.email) == email).limit(2).all()
        if len(email_matches) > 1:
            return None
        existing = next(iter(email_matches), None)
        if existing and (existing.google_sub not in (None, subject) or (user and user.id != existing.id)):
            return None
        user = user or existing
        try:
            _, reg_no = split_vit_name(name if isinstance(name, str) else None, '')
            if user is None:
                username = reg_no or email.split('@', 1)[0][:80]
                if User.query.filter_by(username=username).first():
                    username = f'{username[:67]}-{uuid4().hex[:12]}'
                user = User(username=username, email=email, google_sub=subject)
                db.session.add(user)
            elif not user.is_active:
                return None
            elif user.google_sub is None:
                linked = User.query.filter_by(id=user.id, google_sub=None).update(
                    {User.google_sub: subject, User.admin_granted: False}
                )
                if not linked:
                    db.session.rollback()
                    continue

            user.email = email
            if reg_no and user.username != reg_no:
                owner = User.query.filter_by(username=reg_no).first()
                if owner is None or owner.id == user.id:
                    user.username = reg_no
            if isinstance(name, str) and name.strip():
                user.full_name = name.strip()[:120]
            user.last_login = datetime.utcnow()
            user.last_ip_address = request.remote_addr
            db.session.commit()
            return user
        except IntegrityError:
            db.session.rollback()
    return None


@auth_bp.get('/login')
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    return arena_page() or render_template('login.html', google_enabled=google_login_configured(),
                                          next_page=_local_next(request.args.get('next')))


@auth_bp.get('/api/session')
def session_info():
    from models.settings import Settings

    messages = get_flashed_messages(with_categories=True) if request.args.get('messages') else []
    user = None
    if current_user.is_authenticated:
        profile = current_user.public_profile()
        name = profile['public_name']
        user = {
            **profile, 'id': current_user.id, 'email': current_user.email, 'username': current_user.username,
            'full_name': current_user.full_name, 'is_admin': current_user.is_admin,
            'created_at': current_user.created_at.isoformat() if current_user.created_at else None,
            'first_name': first_name(name), 'initials': initials(name),
        }
    if g.get('exclusive_access_blocked'):
        from services.exclusive_access import BLOCKED_MESSAGE
        if ('error', BLOCKED_MESSAGE) not in messages:
            messages.append(('error', BLOCKED_MESSAGE))
    logo = Settings.get('ctf_logo', '')
    event = {
        'name': Settings.get('ctf_name', current_app.config['CTF_NAME']),
        'subtitle': Settings.get('event_subtitle', ''),
        'description': Settings.get('ctf_description', current_app.config['CTF_DESCRIPTION']),
        'logo': url_for('serve_logo', filename=logo) if logo else None,
        'scoreboard_visible': Settings.get('scoreboard_visible', True, type='bool'),
        'first_blood_bonus': Settings.get('first_blood_bonus', 0, type='int'),
        'theme': Settings.site_palette(),
        'font': Settings.site_font(),
    }
    response = jsonify(user=user, csrf_token=CSRFProtection.generate_csrf_token(),
                       google_enabled=google_login_configured(), messages=messages, event=event)
    response.headers['Cache-Control'] = 'no-store'
    return response


@auth_bp.get('/auth/google')
def google_login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if not google_login_configured():
        return redirect(url_for('auth.login'))
    session['google_next'] = _local_next(request.args.get('next'))
    try:
        return oauth.google.authorize_redirect(current_app.config['GOOGLE_REDIRECT_URI'],
                                               prompt='select_account')
    except (OAuthError, RequestException, ValueError):
        flash('Google sign-in is temporarily unavailable. Please try again.', 'error')
        return redirect(url_for('auth.login'))


@auth_bp.get('/auth/google/callback')
def google_callback():
    if not google_login_configured():
        return redirect(url_for('auth.login'))
    next_page = session.pop('google_next', None)
    try:
        claims = oauth.google.authorize_access_token().get('userinfo')
    except (OAuthError, JoseError, RequestException, ValueError):
        claims = None

    identity = _google_identity(claims)
    if not identity:
        log_audit_event(action='LOGIN_FAILED')
        flash('This account cannot sign in. Contact an administrator', 'error')
        return redirect(url_for('auth.login'))

    user = _sign_in_google_user(*identity, claims.get('name'))
    if user is None:
        log_audit_event(action='LOGIN_FAILED')
        flash('This account cannot sign in. Contact an administrator', 'error')
        return redirect(url_for('auth.login'))

    from services.exclusive_access import BLOCKED_MESSAGE, blocks
    if blocks(user):
        log_audit_event(user_id=user.id, action='LOGIN_FAILED')
        flash(BLOCKED_MESSAGE, 'error')
        return redirect(url_for('auth.login'))

    from services.login_sessions import create
    session.clear()
    try:
        create(user.get_id())
    except RedisError:
        current_app.logger.exception('Could not create login session')
        flash('Sign-in is temporarily unavailable. Please try again.', 'error')
        return redirect(url_for('auth.login'))
    login_user(user)
    log_audit_event(user_id=user.id, action='LOGIN_SUCCESS')
    if user.is_admin:
        return redirect(next_page or url_for('admin.dashboard'))
    return redirect(url_for('guide'))


@auth_bp.post('/logout')
@login_required
@CSRFProtection.csrf_protect()
def logout():
    user_id = current_user.id
    identity = current_user.get_id()
    from services.login_sessions import revoke
    try:
        revoke()
    except RedisError:
        current_app.logger.exception('Could not revoke login session')
        return 'Sign-out is temporarily unavailable. Please try again.', 503
    from services.websocket import disconnect_identities
    disconnect_identities({identity})
    logout_user()
    session.clear()
    log_audit_event(user_id=user_id, action='LOGOUT')
    flash('You have been logged out', 'info')
    return redirect(url_for('index'))


@auth_bp.get('/profile')
@auth_bp.get('/api/profile', defaults={'as_json': True}, endpoint='profile_data')
@login_required
def profile(as_json=False):
    from services.scoring import ScoringService

    if not as_json:
        page = arena_page()
        if page is not None:
            return page
    progress = ScoringService.get_user_progress(current_user.id)
    if as_json:
        return jsonify({**progress, **current_user.public_profile()})
    return render_template('profile.html', user=current_user, progress=progress)


@auth_bp.get('/profile/settings')
@login_required
def profile_settings_page():
    return arena_page() or abort(404)


def _avatar_extension(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR'):
        return 'png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'jpg'
    if data[:4] == b'RIFF' and data[8:16] in (b'WEBPVP8 ', b'WEBPVP8L', b'WEBPVP8X'):
        return 'webp'
    return None


def _delete_avatar(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning('Could not delete avatar %s', path.name, exc_info=True)


@auth_bp.get('/avatars/<filename>')
@login_required
def serve_avatar(filename):
    match = re.fullmatch(r'[0-9a-f]{32}\.(png|jpg|webp)', filename)
    if not match:
        abort(404)
    response = send_from_directory(Path(current_app.config['AVATAR_UPLOAD_FOLDER']).resolve(),
                                   filename, mimetype=AVATAR_MIMETYPES[match[1]])
    response.headers['X-Content-Type-Options'] = 'nosniff'
    # Even if a stored file were ever interpreted as a document, it gets no script, no
    # same-origin access and no network.
    response.headers['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; sandbox"
    response.headers['Content-Disposition'] = f'inline; filename="{filename}"'
    response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
    return response


@auth_bp.route('/api/profile/settings', methods=['GET', 'POST'])
@login_required
@CSRFProtection.csrf_protect()
def profile_settings():
    user = current_user
    if request.method == 'POST':
        updates = {}
        upload = request.files.get('avatar')
        remove = request.form.get('remove_avatar', '').lower() in ('1', 'true', 'on')
        folder = Path(current_app.config['AVATAR_UPLOAD_FOLDER']).resolve()
        previous = user.avatar_filename
        new_path = None
        if upload is not None and upload.filename:
            if remove:
                return jsonify(message='Choose a new picture or remove the current picture.'), 400
            suffix = Path(upload.filename).suffix.lower().removeprefix('.')
            if suffix == 'jpeg':
                suffix = 'jpg'
            if suffix not in AVATAR_MIMETYPES:
                return jsonify(message='Choose a PNG, JPEG or WebP picture.'), 400
            limit = current_app.config['AVATAR_MAX_BYTES']
            data = upload.stream.read(limit + 1)
            if len(data) > limit:
                return jsonify(message='The picture must be 2 MB or smaller.'), 413
            if _avatar_extension(data) != suffix:
                return jsonify(message='The file contents do not match the picture format.'), 400
            try:
                data, clean_suffix = sanitize_image(data)
            except InvalidImage as error:
                return jsonify(message=str(error)), 400
            if clean_suffix != suffix:
                return jsonify(message='The file contents do not match the picture format.'), 400
            filename = f'{uuid4().hex}.{suffix}'
            path = folder / filename
            try:
                folder.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as target:
                    new_path = path
                    target.write(data)
            except OSError:
                if new_path:
                    _delete_avatar(new_path)
                current_app.logger.exception('Could not store avatar')
                return jsonify(message='The picture could not be saved.'), 500
            updates['avatar_filename'] = filename
        elif remove:
            updates['avatar_filename'] = None

        if updates:
            statement = db.update(User).where(User.id == user.id)
            if 'avatar_filename' in updates:
                # A concurrent avatar change must not leave its upload behind.
                statement = statement.where(User.avatar_filename == previous)
            try:
                changed = db.session.execute(statement.values(**updates)).rowcount
                if not changed:
                    db.session.rollback()
                    if new_path:
                        _delete_avatar(new_path)
                    return jsonify(message='The picture changed in another request. Reload and try again.'), 409
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                if new_path:
                    _delete_avatar(new_path)
                raise

            if previous and 'avatar_filename' in updates:
                _delete_avatar(folder / previous)
            try:
                cache_service.invalidate_scoreboard()
                cache_service.invalidate_user(user.id)
            except RedisError:
                current_app.logger.warning('Could not invalidate profile and scoreboard caches', exc_info=True)

    return jsonify(public_name=user.public_name, avatar_url=user.avatar_url)
