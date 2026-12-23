import gevent.monkey
gevent.monkey.patch_all()

from flask import Flask, Request, g, render_template, send_from_directory, send_file, abort, request, jsonify, redirect, url_for, current_app
from flask_login import LoginManager, current_user, login_required
from flask.json.provider import DefaultJSONProvider
from config import config
from models import db
from models.user import User
from services.backup_paths import migrate_legacy_backups
from services.cache import cache_service
from services.websocket import WebSocketService, socketio
from services.file_storage import file_storage
from security_utils import init_security
from utils.identity import initials, split_vit_name
import os
from decimal import Decimal

class UploadLimitedRequest(Request):
    max_form_memory_size = 1024 * 1024
    max_form_parts = 200

    @property
    def max_content_length(self):
        if self.mimetype in ('application/x-www-form-urlencoded', 'application/json'):
            limit = super().max_content_length
            return min(limit or self.max_form_memory_size, self.max_form_memory_size,
                       current_app.config['DEFAULT_MAX_CONTENT_LENGTH'])
        if self.endpoint == 'admin.start_docker_upload':
            # Leave room for multipart fields and boundaries. The route caps the archive itself.
            return current_app.config['DOCKER_UPLOAD_MAX_MB'] * 1024 ** 2 + 64 * 1024
        if self.endpoint == 'auth.profile_settings':
            return current_app.config['AVATAR_MAX_BYTES'] + 64 * 1024
        limit = super().max_content_length
        if limit is None:
            return None
        return min(limit, current_app.config['DEFAULT_MAX_CONTENT_LENGTH'])


class DecimalJSONProvider(DefaultJSONProvider):
    """Custom JSON provider to handle Decimal objects"""
    def default(self, obj):
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return super().default(obj)

def create_app(config_name=None):
    """Create and configure the Flask application"""
    
    if config_name is None:
        config_name = os.getenv('FLASK_ENV', 'development')
    
    # Explicitly set static folder path
    static_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
    
    app = Flask(__name__, static_folder=static_folder, static_url_path='/static')
    app.request_class = UploadLimitedRequest
    app.config.from_object(config[config_name])
    app.add_template_filter(initials)
    app.add_template_filter(split_vit_name)
    if not app.testing:
        with app.app_context():
            migrate_legacy_backups()
    
    # Set custom JSON provider
    app.json = DecimalJSONProvider(app)
    
    # Initialize extensions
    db.init_app(app)
    cache_service.init_app(app)
    WebSocketService.init_app(app)
    file_storage.init_app(app)
    
    # Initialize security features (CSRF, security headers, etc.)
    init_security(app)
    
    # Add ProxyFix to prevent IP spoofing.
    # Trust counts are read from env vars so each deployment can opt-in explicitly.
    # Default is 0 (disabled) — a direct gunicorn deployment with no reverse proxy
    # must NOT trust X-Forwarded-For headers, otherwise clients can spoof their IP.
    # Set PROXY_FIX_X_FOR=1 (and the others) in your environment / docker-compose
    # when running behind exactly one trusted Nginx/HAProxy reverse proxy.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=int(os.getenv('PROXY_FIX_X_FOR', 0)),
        x_proto=int(os.getenv('PROXY_FIX_X_PROTO', 0)),
        x_host=int(os.getenv('PROXY_FIX_X_HOST', 0)),
        x_prefix=int(os.getenv('PROXY_FIX_X_PREFIX', 0)),
    )
    
    # Initialize Flask-Login
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message = None

    @app.before_request
    def start_login_policy_monitor():
        from services.login_policy_monitor import start
        start(app)
    
    @login_manager.user_loader
    def load_user(identity):
        from services.login_sessions import valid
        if not valid(identity):
            return None
        user_id, separator, subject = identity.partition(':')
        if not separator or not subject or not user_id.isdecimal():
            return None
        user = User.query.filter_by(id=int(user_id), google_sub=subject, is_active=True).first()
        if user is not None:
            from services.login_allowlist import allowed
            if not allowed(user.email):
                # Reconcile immediately on a denied request as well as in the
                # background, so a later re-add cannot revive this session.
                from services.login_policy_monitor import reconcile
                try:
                    reconcile(force=True)
                except Exception:
                    app.logger.exception('Could not reconcile denied login session')
                return None
            from services.exclusive_access import blocks
            if blocks(user):
                # Exclusive Access mode: treat the account as signed out everywhere.
                # The session cookie is kept so access returns when the mode is turned off.
                g.exclusive_access_blocked = True
                return None
        return user

    @login_manager.unauthorized_handler
    def login_required_response():
        if g.get('exclusive_access_blocked'):
            from services.exclusive_access import BLOCKED_MESSAGE
            if request.accept_mimetypes.best == 'application/json' or request.path.startswith('/api/'):
                return jsonify(success=False, message=BLOCKED_MESSAGE), 403
            return redirect(url_for('auth.login'))
        if request.accept_mimetypes.best == 'application/json':
            return jsonify(success=False, message='Sign in to continue.'), 401
        return redirect(url_for('auth.login', next=request.full_path.rstrip('?')))

    @app.after_request
    def prevent_caching_signed_in_responses(response):
        if (
            request.method in ('GET', 'HEAD')
            and request.endpoint not in ('static', 'arena.assets', 'serve_logo', 'favicon')
            and current_user.is_authenticated
        ):
            response.headers['Cache-Control'] = 'no-store'
        return response
    
    # Register blueprints
    from routes.auth import auth_bp, oauth
    from routes.challenges import challenges_bp
    from routes.scoreboard import scoreboard_bp
    from routes.admin import admin_bp
    from routes.notifications import notifications_bp
    from routes.hints import hints_bp
    from routes.container import container_bp
    from routes.arena import arena_bp, arena_page
    
    oauth.init_app(app)
    app.register_blueprint(arena_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(challenges_bp)
    app.register_blueprint(challenges_bp, url_prefix='/challenges', name='legacy_challenges')

    @app.before_request
    def redirect_legacy_lab_pages():
        if request.method == 'GET' and (request.path in ('/challenges', '/challenges/') or (request.path.startswith('/challenges/') and request.path.removeprefix('/challenges/').isdigit())):
            target = '/labs' + request.path[len('/challenges'):]
            if request.query_string:
                target += '?' + request.query_string.decode('utf-8')
            return redirect(target, code=302)

    app.register_blueprint(scoreboard_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(hints_bp)
    app.register_blueprint(container_bp)
    
    # Main routes
    @app.route('/')
    def index():
        """Homepage"""
        if current_user.is_authenticated and not current_user.is_admin:
            return redirect(url_for('guide'))
        return arena_page() or render_template('index.html')

    @app.get('/leaderboard')
    def leaderboard():
        return redirect(url_for('scoreboard.view_scoreboard'))

    @app.route('/api/event-status')
    def event_status():
        from models.settings import Settings
        return app.json.response(started=Settings.is_ctf_started())

    @app.get('/about')
    def about():
        return redirect(url_for('guide'), code=301)

    @app.get('/guide')
    def guide():
        page = arena_page()
        if page is not None:
            return page
        return render_template('about.html')

    @app.get('/vdp')
    def vulnerability_disclosure():
        domain = app.config.get('PUBLIC_DOMAIN', '')
        if domain.lower() in ('localhost', '127.0.0.1', '::1'):
            domain = ''
        return render_template('vdp.html', vdp_domain=domain)
    
    @app.route('/uploads/<path:filename>')
    def serve_logo(filename):
        """Serve uploaded logo files from /var/uploads/logos"""
        logos_folder = app.config['LOGO_UPLOAD_FOLDER']
        try:
            return send_from_directory(logos_folder, filename)
        except FileNotFoundError:
            abort(404)
    
    @app.route('/files/<path:filename>')
    @login_required
    def serve_file(filename):
        """Serve challenge attachments to users who can access the challenge."""
        from models.file import ChallengeFile
        from models.settings import Settings

        upload_folder = app.config.get('UPLOAD_FOLDER', 'uploads')
        normalized_path = filename.replace('/', os.sep)
        file_record = ChallengeFile.query.filter_by(relative_path=normalized_path).first()
        if file_record is None and normalized_path != filename:
            file_record = ChallengeFile.query.filter_by(relative_path=filename).first()
        if file_record is None or file_record.relative_path not in (normalized_path, filename):
            abort(404)

        challenge = file_record.challenge
        if challenge is None or not (
            current_user.is_admin or (
                challenge.is_enabled
                and Settings.is_ctf_running()
                and challenge.is_visible_to_user(current_user.id)
            )
        ):
            abort(404)

        file_path = os.path.realpath(os.path.join(upload_folder, normalized_path))
        if not file_path.startswith(os.path.realpath(upload_folder) + os.sep):
            abort(404)
        if not os.path.isfile(file_path):
            abort(404)

        return send_file(
            file_path,
            as_attachment=True,
            download_name=file_record.original_filename or os.path.basename(file_path),
            mimetype=file_record.mime_type or 'application/octet-stream'
        )
    
    @app.route('/favicon.ico')
    def favicon():
        """Serve favicon"""
        return send_from_directory(
            os.path.join(app.root_path, 'static', 'images', 'brand'),
            'favicon.svg',
            mimetype='image/svg+xml'
        )
    
    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404
    
    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        return render_template('errors/500.html'), 500
    
    @app.route('/health')
    def health_check():
        """Health check endpoint for load balancers and monitoring"""
        from datetime import datetime
        try:
            # Check database connectivity
            db.session.execute(db.text('SELECT 1'))
            db_status = 'healthy'
        except Exception as e:
            db_status = f'unhealthy: {str(e)}'
        
        try:
            # Check Redis connectivity
            cache_service.redis_client.ping()
            redis_status = 'healthy'
        except Exception as e:
            redis_status = f'unhealthy: {str(e)}'
        
        # Overall health
        is_healthy = db_status == 'healthy' and redis_status == 'healthy'
        
        health_data = {
            'status': 'healthy' if is_healthy else 'unhealthy',
            'timestamp': datetime.utcnow().isoformat(),
            'checks': {
                'database': db_status,
                'redis': redis_status
            },
            'config': {
                'workers': os.getenv('WORKERS', '1'),
                'worker_class': os.getenv('WORKER_CLASS', 'eventlet')
            }
        }
        
        status_code = 200 if is_healthy else 503
        return app.json.response(**health_data), status_code
    
    @app.context_processor
    def inject_config():
        """Inject configuration into all templates"""
        from models.settings import Settings
        
        # Load from database settings (with fallback to config)
        ctf_name = Settings.get('ctf_name', app.config['CTF_NAME'])
        ctf_description = Settings.get('ctf_description', app.config.get('CTF_DESCRIPTION', ''))
        ctf_logo = Settings.get('ctf_logo', '')
        scoreboard_visible = Settings.get('scoreboard_visible', True, type='bool')
        
        return {
            'ctf_name': ctf_name,
            'ctf_description': ctf_description,
            'ctf_logo': ctf_logo,
            'scoreboard_visible': scoreboard_visible,
            'competition_state': Settings.get_ctf_status(),
            'settings': Settings,
            'site_palette': Settings.site_palette(),
            'site_font': Settings.site_font(),
            'site_palettes': Settings.SITE_PALETTES,
            'site_fonts': Settings.SITE_FONTS,
        }
    
    @app.template_filter('format_datetime')
    def format_datetime_filter(dt, format_str='%Y-%m-%d %H:%M:%S'):
        """Template filter to format datetime in platform timezone"""
        from utils.timezone import format_datetime
        return format_datetime(dt, format_str)
    
    @app.template_filter('to_platform_tz')
    def to_platform_tz_filter(dt):
        """Template filter to convert datetime to platform timezone"""
        from utils.timezone import convert_to_platform_tz
        return convert_to_platform_tz(dt)
    
    return app


def main():
    """Main entry point"""
    app = create_app()
    
    # Initialize backup scheduler after app is created
    with app.app_context():
        try:
            from services.backup_scheduler import init_backup_scheduler
            scheduler = init_backup_scheduler(app)
            # Trigger initial schedule setup
            scheduler.reschedule()
        except Exception as e:
            app.logger.warning(f"Could not initialize backup scheduler: {e}")
    
    socketio.run(
        app,
        host=app.config.get('HOST', '0.0.0.0'),
        port=app.config.get('PORT', 5000),
        debug=app.config.get('DEBUG', True),
        use_reloader=True
    )


app = create_app()

if not app.testing:
    with app.app_context():
        try:
            from scripts.db_schema import ensure_docker_schema
            ensure_docker_schema()
            app.logger.info("Database schema ready")
        except Exception as e:
            app.logger.warning(f"Could not ensure database schema on startup: {e}")

        try:
            from services.backup_scheduler import init_backup_scheduler
            scheduler = init_backup_scheduler(app)
            scheduler.reschedule()
        except Exception as e:
            app.logger.warning(f"Could not initialize backup scheduler during app creation: {e}")

    # Initialize container reconciliation background task
    try:
        import threading
        from services.container_reconciliation import run_reconciliation_loop

        reconciliation_thread = threading.Thread(
            target=run_reconciliation_loop,
            args=(app, 60),  # Check every 60 seconds
            daemon=True,
            name="ContainerReconciliation"
        )
        reconciliation_thread.start()
        app.logger.info("Container reconciliation background task started")
    except Exception as e:
        app.logger.warning(f"Could not start container reconciliation task: {e}")


if __name__ == '__main__':
    main()
