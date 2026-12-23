from flask_socketio import SocketIO, emit, join_room, leave_room, rooms
from flask import request, session, current_app
from flask_login import current_user

# Since gunicorn.conf.py already runs worker_class = 'gevent' and app.py already monkey-patches for gevent, just make Socket.IO consistent with that instead of eventlet.
socketio = SocketIO(cors_allowed_origins="*", async_mode='gevent')
_connections = {}
_sessions = {}


def prune_connections():
    """Broadcast rooms must not outlive login sessions or account authorization."""
    if not _connections:
        return
    from services.cache import cache_service
    from services.login_sessions import PREFIX
    from services.exclusive_access import is_enabled
    from models.user import User
    from models.access_allowlist import AccessAllowlistEntry
    try:
        sockets = list(_connections)
        tokens = [_sessions.get(sid, '') for sid in sockets]
        registered = cache_service.redis_client.mget([PREFIX + token for token in tokens])
        ids = {int(value.split(':', 1)[0]) for value in _connections.values()
               if isinstance(value, str) and value.split(':', 1)[0].isdigit()}
        users = {user.id: user for user in User.query.filter(User.id.in_(ids)).all()}
        exclusive = is_enabled()
        allowed = {email for (email,) in AccessAllowlistEntry.query.with_entities(AccessAllowlistEntry.email)} if exclusive else set()
        for sid, token, identity in zip(sockets, tokens, registered):
            expected = _connections.get(sid)
            first = expected.split(':', 1)[0] if isinstance(expected, str) else ''
            user = users.get(int(first)) if first.isdigit() else None
            authorized = (token and identity == expected and user and user.is_active and user.get_id() == expected
                          and (not exclusive or user.is_admin or user.email.lower().endswith('@vit.ac.in')
                               or user.email.lower() in allowed))
            if not authorized:
                socketio.server.disconnect(sid, namespace='/live')
            elif not user.is_admin:
                socketio.server.leave_room(sid, 'scoreboard_admin', namespace='/live')
    except Exception:
        current_app.logger.warning('Live audience authorization unavailable; disconnecting clients', exc_info=True)
        for sid in list(_connections):
            socketio.server.disconnect(sid, namespace='/live')

class WebSocketService:
    """Service for managing WebSocket connections and real-time updates"""
    
    @staticmethod
    def init_app(app):
        """Initialize SocketIO with Flask app"""
        socketio.init_app(app, cors_allowed_origins="*", async_mode='gevent',
                         logger=app.debug, engineio_logger=app.debug)
    
    @staticmethod
    def emit_scoreboard_update(scoreboard_data):
        """Emit scoreboard update to all connected clients"""
        prune_connections()
        from models.settings import Settings
        from services.standings import frozen_snapshot
        public = not frozen_snapshot() and Settings.is_ctf_started() and Settings.get('scoreboard_visible', default=True, type='bool')
        socketio.emit('scoreboard_update', scoreboard_data, namespace='/live', to='scoreboard_authenticated' if public else 'scoreboard_admin')
    
    @staticmethod
    def emit_new_solve(solve_data):
        """Emit new solve notification"""
        prune_connections()
        from models.settings import Settings
        from services.standings import frozen_snapshot
        visible = not frozen_snapshot() and Settings.is_ctf_started() and Settings.get('scoreboard_visible', default=True, type='bool')
        socketio.emit('new_solve', solve_data, namespace='/live', to='scoreboard_authenticated' if visible else 'scoreboard_admin')
    
    @staticmethod
    def emit_challenge_update(challenge_data):
        """Emit challenge update (points change)"""
        prune_connections()
        # Catalog visibility can differ between participants: refresh authorized data.
        socketio.emit('challenge_update', {'refresh': True}, namespace='/live', to='scoreboard_authenticated')

    @staticmethod
    def emit_notification(notification_data):
        """Emit a generic notification to all connected clients"""
        prune_connections()
        socketio.emit('notification', notification_data, namespace='/live', to='scoreboard_authenticated')

    @staticmethod
    def emit_notification_deleted(notification_id):
        """Notify clients that a notification was deleted"""
        prune_connections()
        socketio.emit('notification_deleted', {'id': notification_id}, namespace='/live', to='scoreboard_authenticated')


# WebSocket event handlers
@socketio.on('connect', namespace='/live')
def handle_connect():
    """Handle client connection"""
    if current_user.is_authenticated:
        _connections[request.sid] = current_user.get_id()
        _sessions[request.sid] = session.get('login_session_id', '')
        join_room('scoreboard_authenticated')
        if current_user.is_admin:
            join_room('scoreboard_admin')
    emit('connected', {'data': 'Connected to live updates'})


@socketio.on('disconnect', namespace='/live')
def handle_disconnect():
    """Handle client disconnection"""
    _connections.pop(request.sid, None)
    _sessions.pop(request.sid, None)


def disconnect_identities(identities):
    for sid, identity in list(_connections.items()):
        if identity in identities:
            socketio.server.disconnect(sid, namespace='/live')


@socketio.on('join_scoreboard', namespace='/live')
def handle_join_scoreboard():
    """Client joins scoreboard room for live updates"""
    if not current_user.is_authenticated:
        return
    join_room('scoreboard')
    emit('status', {'msg': 'Joined scoreboard room'})


@socketio.on('leave_scoreboard', namespace='/live')
def handle_leave_scoreboard():
    """Client leaves scoreboard room"""
    leave_room('scoreboard')
    emit('status', {'msg': 'Left scoreboard room'})


@socketio.on('request_scoreboard', namespace='/live')
def handle_request_scoreboard():
    """Client requests current scoreboard data"""
    from services.scoring import ScoringService
    from services.cache import cache_service
    from models.settings import Settings
    
    is_admin = current_user.is_authenticated and current_user.is_admin
    if not current_user.is_authenticated or (not is_admin and (not Settings.is_ctf_started() or not Settings.get('scoreboard_visible', default=True, type='bool'))):
        emit('scoreboard_update', [])
        return

    from services.standings import standings_for
    scoreboard = standings_for(current_user)[:100]

    emit('scoreboard_update', scoreboard)


@socketio.on('ping', namespace='/live')
def handle_ping():
    """Handle ping from client"""
    emit('pong', {'timestamp': str(__import__('datetime').datetime.utcnow())})
