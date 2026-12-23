import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

class Config:
    """Base configuration"""
    
    # Flask
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-production')
    FLASK_APP = os.getenv('FLASK_APP', 'app.py')
    FLASK_ENV = os.getenv('FLASK_ENV', 'development')
    DEBUG = os.getenv('DEBUG', 'true').lower() == 'true'
    # Also displayed in the public vulnerability disclosure policy at /vdp.
    PUBLIC_DOMAIN = os.getenv('DOMAIN', '').strip()
    HOURLY_BACKUPS_ENABLED = os.getenv('HOURLY_BACKUPS_ENABLED', 'false').strip().lower() == 'true'
    
    # Database
    DATABASE_USER = os.getenv('DATABASE_USER', 'blackbox_user')
    DATABASE_PASSWORD = os.getenv('DATABASE_PASSWORD', '')
    DATABASE_HOST = os.getenv('DATABASE_HOST', 'localhost')
    DATABASE_PORT = os.getenv('DATABASE_PORT', '3306')
    DATABASE_NAME = os.getenv('DATABASE_NAME', 'ctf_platform')
    
    # Support DATABASE_URL for Docker deployment
    DATABASE_URL = os.getenv('DATABASE_URL')
    if DATABASE_URL:
        SQLALCHEMY_DATABASE_URI = DATABASE_URL
    else:
        SQLALCHEMY_DATABASE_URI = (
            f"mysql+pymysql://{DATABASE_USER}:{DATABASE_PASSWORD}"
            f"@{DATABASE_HOST}:{DATABASE_PORT}/{DATABASE_NAME}?charset=utf8mb4"
        )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        # Connection pool settings (per worker)
        'pool_size': 20,             # Increased from 5 to 20 persistent connections per worker
        'max_overflow': 30,          # Increased from 10 to 30 (total = 50 per worker)
        'pool_timeout': 60,          # Increased wait time from 30s to 60s
        'pool_recycle': 1800,        # Recycle connections after 30 minutes (was 3600)
        'pool_pre_ping': True,       # Test connection before use (detect stale connections)
        
        # Critical for multi-worker deployments
        'pool_reset_on_return': 'rollback',  # Reset connection state on return to pool
        'echo_pool': False,          # Disable pool logging for performance
    }
    
    # Redis
    REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')
    REDIS_PORT = int(os.getenv('REDIS_PORT', 6379))
    REDIS_DB = int(os.getenv('REDIS_DB', 0))
    REDIS_PASSWORD = os.getenv('REDIS_PASSWORD', None)
    
    # Support REDIS_URL for Docker deployment
    REDIS_URL = os.getenv('REDIS_URL')
    if not REDIS_URL:
        REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
    
    # Cache
    CACHE_TYPE = "RedisCache"
    CACHE_REDIS_URL = REDIS_URL
    CACHE_DEFAULT_TIMEOUT = 300
    
    # Application
    CTF_NAME = os.getenv('CTF_NAME', 'CyberArena')
    CTF_DESCRIPTION = os.getenv('CTF_DESCRIPTION', 'Practice penetration testing in Web and Local labs at VIT Chennai.')
    GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID', '')
    GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET', '')
    GOOGLE_REDIRECT_URI = os.getenv('GOOGLE_REDIRECT_URI', '')
    LOGIN_ALLOWLIST_PATH = os.getenv('LOGIN_ALLOWLIST_PATH', os.path.join(os.path.dirname(__file__), 'access', 'student_allowlist.xlsx'))
    GOOGLE_ADMIN_EMAILS = frozenset(
        email.strip().lower() for email in os.getenv('GOOGLE_ADMIN_EMAILS', '').split(',') if email.strip()
    )
    ARENA_DIST = os.getenv('ARENA_DIST', os.path.join(os.path.dirname(__file__), 'frontend', 'dist'))
    SERVE_ARENA = True
    
    # Scoring
    DYNAMIC_SCORING = os.getenv('DYNAMIC_SCORING', 'true').lower() == 'true'
    MIN_CHALLENGE_POINTS = int(os.getenv('MIN_CHALLENGE_POINTS', 50))
    MAX_CHALLENGE_POINTS = int(os.getenv('MAX_CHALLENGE_POINTS', 500))
    # Decay function: 'logarithmic' (smooth decay) or 'parabolic' (CTFd-style, steeper early decay)
    DECAY_FUNCTION = os.getenv('DECAY_FUNCTION', 'logarithmic')
    
    # Server
    HOST = os.getenv('HOST', '0.0.0.0')
    PORT = int(os.getenv('PORT', 5000))
    CHALLENGE_BIND_ADDRESS = os.getenv('CHALLENGE_BIND_ADDRESS', '0.0.0.0')
    # Public host shown in challenge connection links. Empty means "the host the visitor used".
    # Set it to the server's IP when the site's domain sends HSTS, which would force https on challenge ports.
    CHALLENGE_HOST = os.getenv('CHALLENGE_HOST', '').strip()
    CHALLENGE_START_CONCURRENCY = max(1, int(os.getenv('CHALLENGE_START_CONCURRENCY', '8')))
    # Participant challenge containers start with every Linux capability dropped except
    # this list (Docker's default set minus NET_RAW, MKNOD, SYS_CHROOT, AUDIT_WRITE,
    # SETPCAP, SETFCAP and FSETID). Add one back here if a challenge image needs it.
    CHALLENGE_CAPABILITIES = [
        cap.strip().upper() for cap in os.getenv(
            'CHALLENGE_CAPABILITIES', 'CHOWN,DAC_OVERRIDE,FOWNER,SETGID,SETUID,NET_BIND_SERVICE,KILL'
        ).split(',') if cap.strip()
    ]
    # no-new-privileges stops setuid binaries (sudo, su, SUID files) from gaining
    # privileges. Set to false only for privilege-escalation challenges that need it.
    CHALLENGE_NO_NEW_PRIVILEGES = os.getenv('CHALLENGE_NO_NEW_PRIVILEGES', 'true').strip().lower() != 'false'
    
    # File Upload
    UPLOAD_FOLDER = os.getenv('UPLOAD_FOLDER', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads'))
    BACKUP_FOLDER = os.getenv('BACKUP_FOLDER', os.path.join(os.path.dirname(os.path.abspath(UPLOAD_FOLDER)), 'backups'))
    LOGO_UPLOAD_FOLDER = os.getenv('LOGO_UPLOAD_FOLDER', os.path.join(UPLOAD_FOLDER, 'logos'))
    AVATAR_UPLOAD_FOLDER = os.getenv(
        'AVATAR_UPLOAD_FOLDER', os.path.join(os.path.dirname(os.path.abspath(LOGO_UPLOAD_FOLDER)), 'avatars'))
    AVATAR_MAX_BYTES = 2 * 1024 ** 2
    DEFAULT_MAX_CONTENT_LENGTH = int(os.getenv('MAX_UPLOAD_SIZE', 10 * 1024 ** 3 + 64 * 1024))
    ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'zip', 
                         'tar', 'gz', 'bz2', '7z', 'rar', 'exe', 'bin', 
                         'pcap', 'pcapng', 'cap', 'py', 'c', 'cpp', 'java',
                         'js', 'html', 'css', 'json', 'xml', 'yaml', 'yml'}
    
    # Session
    SESSION_TYPE = 'filesystem'
    PERMANENT_SESSION_LIFETIME = 3600 * 24  # 24 hours
    SESSION_COOKIE_SECURE = False  # Set to True in production with HTTPS
    SESSION_COOKIE_HTTPONLY = True  # Prevent JavaScript access to session cookie
    SESSION_COOKIE_SAMESITE = 'Lax'  # CSRF protection
    SESSION_COOKIE_NAME = 'blackbox_google_session'
    
    # Security
    # These headers are managed by security_utils.py
    # Additional security settings can be added here

    # Docker challenge uploads (admin only). Kept outside UPLOAD_FOLDER, which is web-served.
    DOCKER_UPLOAD_FOLDER = os.getenv(
        'DOCKER_UPLOAD_FOLDER',
        os.path.join(os.path.dirname(os.path.abspath(UPLOAD_FOLDER)), 'docker_uploads'))
    DOCKER_UPLOAD_MAX_MB = int(os.getenv('DOCKER_UPLOAD_MAX_MB', 10240))
    MAX_CONTENT_LENGTH = max(DEFAULT_MAX_CONTENT_LENGTH, DOCKER_UPLOAD_MAX_MB * 1024 ** 2)
    
class DevelopmentConfig(Config):
    """Development configuration"""
    DEBUG = True
    TESTING = False
    SESSION_COOKIE_SECURE = False  # Allow HTTP in development

class ProductionConfig(Config):
    """Production configuration"""
    DEBUG = False
    TESTING = False
    SESSION_COOKIE_SECURE = True  # Require HTTPS in production
    # Force HTTPS redirects (if using Flask-Talisman or similar)
    PREFERRED_URL_SCHEME = 'https'

class TestingConfig(Config):
    """Testing configuration"""
    TESTING = True
    SERVE_ARENA = False
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_ENGINE_OPTIONS = {}
    CACHE_TYPE = 'SimpleCache'

# Configuration dictionary
config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig
}
