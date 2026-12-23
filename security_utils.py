"""
Security utilities for CTF Platform
Provides CSRF protection, input validation, rate limiting, and security headers
"""

import re
import html
from functools import wraps
from flask import request, jsonify, current_app, session
import secrets
import hashlib
import time

class SecurityHeaders:
    """Security headers middleware"""
    
    @staticmethod
    def add_security_headers(response):
        """Add security headers to response"""
        # Prevent clickjacking
        response.headers['X-Frame-Options'] = 'DENY'
        
        # Prevent MIME type sniffing
        response.headers['X-Content-Type-Options'] = 'nosniff'
        
        # Enable XSS protection
        response.headers['X-XSS-Protection'] = '1; mode=block'
        
        # Referrer policy
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        
        # Content Security Policy 
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net https://cdn.socket.io; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "img-src 'self' data: https:; "
            "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com; "
            "connect-src 'self' ws: wss: https://cdn.jsdelivr.net https://cdn.socket.io; "
            "frame-ancestors 'none';"
        )
        # A route may set a stricter policy of its own (e.g. sandboxed user uploads).
        response.headers.setdefault('Content-Security-Policy', csp)
        
        # HSTS
        if not current_app.debug:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        
        return response


class InputValidator:
    """Input validation utilities"""
    
    # Regex patterns
    USERNAME_PATTERN = re.compile(r'^[a-zA-Z0-9_-]{3,32}$')
    EMAIL_PATTERN = re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$')
    FLAG_PATTERN = re.compile(r'^.{1,255}$')  # Basic length check
    
    @staticmethod
    def validate_username(username):
        """Validate username format"""
        if not username or not isinstance(username, str):
            return False, "Username is required"
        
        if not InputValidator.USERNAME_PATTERN.match(username):
            return False, "Username must be 3-32 characters (letters, numbers, _, -)"
        
        return True, None
    
    @staticmethod
    def validate_email(email):
        """Validate email format"""
        if not email or not isinstance(email, str):
            return False, "Email is required"
        
        if not InputValidator.EMAIL_PATTERN.match(email):
            return False, "Invalid email format"
        
        if len(email) > 255:
            return False, "Email too long"
        
        return True, None
    
    @staticmethod
    def validate_flag(flag):
        """Validate flag format"""
        if not flag or not isinstance(flag, str):
            return False, "Flag is required"
        
        if not InputValidator.FLAG_PATTERN.match(flag):
            return False, "Flag format invalid"
        
        return True, None
    
    @staticmethod
    def sanitize_string(value, max_length=None):
        """Sanitize string input (HTML escape)"""
        if value is None:
            return None
        
        value = str(value).strip()
        
        if max_length and len(value) > max_length:
            value = value[:max_length]
        
        return html.escape(value)
    
    @staticmethod
    def validate_integer(value, min_val=None, max_val=None):
        """Validate integer input"""
        try:
            val = int(value)
            
            if min_val is not None and val < min_val:
                return False, f"Value must be at least {min_val}"
            
            if max_val is not None and val > max_val:
                return False, f"Value must be at most {max_val}"
            
            return True, val
        except (ValueError, TypeError):
            return False, "Invalid integer value"


class CSRFProtection:
    """CSRF protection utilities"""
    
    @staticmethod
    def generate_csrf_token():
        """Generate a new CSRF token"""
        if '_csrf_token' not in session:
            session['_csrf_token'] = secrets.token_hex(32)
        return session['_csrf_token']
    
    @staticmethod
    def validate_csrf_token(token):
        """Validate CSRF token"""
        if '_csrf_token' not in session or not token.isascii():
            return False
        
        return secrets.compare_digest(session['_csrf_token'], token)
    
    @staticmethod
    def csrf_protect():
        """Decorator to protect routes with CSRF validation"""
        def decorator(f):
            @wraps(f)
            def decorated_function(*args, **kwargs):
                if request.method in ['GET', 'HEAD', 'OPTIONS']:
                    return f(*args, **kwargs)
                
                token = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token')
                
                if not token or not CSRFProtection.validate_csrf_token(token):
                    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return jsonify({'success': False, 'message': 'CSRF token invalid'}), 403
                    else:
                        from flask import abort
                        abort(403, 'CSRF token invalid')
                
                return f(*args, **kwargs)
            return decorated_function
        return decorator


class RateLimiter:
    """Simple in-memory rate limiter (for non-Redis deployments)"""
    
    _limits = {}
    _cleanup_interval = 60  
    _last_cleanup = time.time()
    
    @staticmethod
    def check_rate_limit(key, limit=10, window=60):
        """
        Check if rate limit is exceeded
        
        Args:
            key: Unique identifier for the rate limit (e.g., user_id:action)
            limit: Maximum number of requests
            window: Time window in seconds
        
        Returns:
            Tuple of (allowed: bool, remaining: int)
        """
        now = time.time()
        
        # Periodic cleanup
        if now - RateLimiter._last_cleanup > RateLimiter._cleanup_interval:
            RateLimiter._cleanup()
        
        # Initialize or get existing entry
        if key not in RateLimiter._limits:
            RateLimiter._limits[key] = []
        
        # Remove expired timestamps
        RateLimiter._limits[key] = [
            ts for ts in RateLimiter._limits[key]
            if now - ts < window
        ]
        
        # Check limit
        current_count = len(RateLimiter._limits[key])
        
        if current_count >= limit:
            return False, 0
        
        # Add new timestamp
        RateLimiter._limits[key].append(now)
        
        return True, limit - current_count - 1
    
    @staticmethod
    def _cleanup():
        """Clean up old rate limit entries"""
        now = time.time()
        keys_to_delete = []
        
        for key, timestamps in RateLimiter._limits.items():
            RateLimiter._limits[key] = [
                ts for ts in timestamps
                if now - ts < 300
            ]
            
            if not RateLimiter._limits[key]:
                keys_to_delete.append(key)
        
        for key in keys_to_delete:
            del RateLimiter._limits[key]
        
        RateLimiter._last_cleanup = now
    
    @staticmethod
    def rate_limit(limit=10, window=60, key_func=None):
        """
        Decorator for rate limiting routes
        
        Args:
            limit: Maximum requests
            window: Time window in seconds
            key_func: Function to generate rate limit key (default: uses IP)
        """
        def decorator(f):
            @wraps(f)
            def decorated_function(*args, **kwargs):
                if key_func:
                    key = key_func()
                else:
                    key = f"ip:{request.remote_addr}:{f.__name__}"
                
                allowed, remaining = RateLimiter.check_rate_limit(key, limit, window)
                
                if not allowed:
                    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return jsonify({
                            'success': False,
                            'message': 'Rate limit exceeded. Please try again later.'
                        }), 429
                    else:
                        from flask import abort
                        abort(429, 'Rate limit exceeded')
                
                return f(*args, **kwargs)
            return decorated_function
        return decorator


class XSSProtection:
    """XSS protection utilities"""
    
    @staticmethod
    def sanitize_html(value, allowed_tags=None):
        """
        Sanitize HTML content (basic implementation)
        For production, consider using bleach library
        """
        if not value:
            return value
        
        # If no tags allowed, escape everything
        if allowed_tags is None:
            return html.escape(value)
        
        # Basic implementation - for production use bleach
        return html.escape(value)
    
    @staticmethod
    def validate_no_scripts(value):
        """Check for script tags or javascript: URLs"""
        if not isinstance(value, str):
            return True, None
        
        dangerous_patterns = [
            r'<script[^>]*>.*?</script>',
            r'javascript:',
            r'on\w+\s*=',  # Event handlers like onclick=
            r'<iframe',
            r'<object',
            r'<embed',
        ]
        
        for pattern in dangerous_patterns:
            if re.search(pattern, value, re.IGNORECASE):
                return False, "Input contains potentially dangerous content"
        
        return True, None


def init_security(app):
    """Initialize security features for the Flask app"""
    @app.before_request
    def bound_declared_body():
        # Enforce known body sizes even when an auth redirect never reads the body.
        limit = request.max_content_length
        if limit is not None and request.content_length is not None and request.content_length > limit:
            from flask import abort
            abort(413)
    
    # Add security headers to all responses
    @app.after_request
    def add_security_headers(response):
        return SecurityHeaders.add_security_headers(response)
    
    # Make CSRF token available in templates
    @app.context_processor
    def inject_csrf_token():
        return dict(csrf_token=CSRFProtection.generate_csrf_token)
    
    app.logger.info("Security features initialized")
