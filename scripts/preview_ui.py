"""Run a disposable local UI preview, with no MySQL, Redis or Docker required."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.ui_fixture import register_test_session, seed
from services.websocket import socketio
from flask import abort, redirect, request, session, url_for
from flask_login import login_user
from models.user import User

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=5050)
    parser.add_argument('--arena', action='store_true', help='Serve the built React frontend')
    args = parser.parse_args()
    port = args.port
    app = seed()
    app.config['SERVE_ARENA'] = args.arena
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    app.jinja_env.auto_reload = True
    @app.get('/_preview/as/<username>')
    def preview_login(username):
        if not app.testing or username not in ('preview-admin', 'preview-player'):
            abort(404)
        login_user(User.query.filter_by(username=username).first_or_404())
        register_test_session(session)
        endpoint = 'admin.dashboard' if username == 'preview-admin' else 'guide'
        nxt = request.args.get('next', '')
        if nxt.startswith('/') and not nxt.startswith('//'):
            return redirect(nxt)
        return redirect(url_for(endpoint))

    print(f'Local UI preview: http://127.0.0.1:{port}', flush=True)
    print('Disposable in-memory data. Restart to reset. Use /_preview/as/preview-player or /_preview/as/preview-admin.', flush=True)
    socketio.run(app, host='127.0.0.1', port=port, debug=False, use_reloader=False, log_output=False)
