from flask import Blueprint, render_template, jsonify, flash, redirect, url_for
from flask_login import login_required, current_user
from services.cache import cache_service
from routes.arena import arena_page

scoreboard_bp = Blueprint('scoreboard', __name__, url_prefix='/scoreboard')

@scoreboard_bp.route('/')
@login_required
def view_scoreboard():
    """View scoreboard page"""
    from models.settings import Settings

    page = arena_page()
    if page is not None:
        return page
    
    # Check if CTF has started (admins bypass this check)
    is_admin = current_user.is_authenticated and current_user.is_admin
    if not is_admin and not Settings.is_ctf_started():
        start_time = Settings.get('ctf_start_time', type='datetime')
        return render_template('countdown.html', 
                             start_time=start_time,
                             page_title='Scoreboard',
                             return_url=url_for('scoreboard.view_scoreboard'))
    
    # Check if scoreboard is visible to users
    scoreboard_visible = Settings.get('scoreboard_visible', default=True, type='bool')
    
    # If scoreboard is hidden and user is not admin, redirect
    if not scoreboard_visible and (not current_user.is_authenticated or not current_user.is_admin):
        flash('The scoreboard is currently hidden by the admins.', 'info')
        return redirect(url_for('index'))
    
    
    return render_template('scoreboard.html', scoreboard_visible=scoreboard_visible)


@scoreboard_bp.route('/api/data')
@login_required
def get_scoreboard_data():
    """Get scoreboard data (API endpoint)"""
    from models.settings import Settings
    
    # Check if CTF has started (admins bypass this check)
    is_admin = current_user.is_authenticated and current_user.is_admin
    if not is_admin and not Settings.is_ctf_started():
        return jsonify([])
    
    # Check if scoreboard is visible to users
    scoreboard_visible = Settings.get('scoreboard_visible', default=True, type='bool')
    
    # If scoreboard is hidden and user is not admin, return empty
    if not scoreboard_visible and (not current_user.is_authenticated or not current_user.is_admin):
        return jsonify([])
    
    
    from services.standings import standings_for
    from flask import request
    rows = standings_for(current_user)
    if request.args.get('nearby') == '1':
        entrant = current_user.id
        index = next((i for i, row in enumerate(rows) if row['id'] == entrant), None)
        return jsonify(rows[max(0, index - 2):index + 3] if index is not None else [])
    return jsonify(rows[:100])



@scoreboard_bp.route('/api/top/<int:limit>')
@login_required
def get_top_participants(limit):
    """Get top N participants"""
    from models.settings import Settings
    
    is_admin = current_user.is_authenticated and current_user.is_admin
    if not is_admin and (not Settings.is_ctf_started() or not Settings.get('scoreboard_visible', default=True, type='bool')):
        return jsonify([])
    limit = min(limit, 100)

    
    from services.standings import standings_for
    return jsonify(standings_for(current_user)[:max(0, limit)])



@scoreboard_bp.route('/api/stats')
@login_required
def get_platform_stats():
    """Get overall platform statistics"""
    stats = cache_service.get_stats()
    
    if not stats:
        from models.user import User
        from models.challenge import Challenge
        from models.submission import Submission, Solve
        
        stats = {
            'total_users': User.query.count(),
            'total_challenges': Challenge.query.filter_by(is_visible=True, is_enabled=True).count(),
            'total_submissions': Submission.query.count(),
            'total_solves': Solve.query.filter(Solve.challenge_id.isnot(None), Solve.user_id.isnot(None)).count(),
            'challenges_by_category': {}
        }
        
        # Get challenges by category
        challenges = Challenge.query.filter_by(is_visible=True, is_enabled=True).all()
        for challenge in challenges:
            cat = challenge.category
            if cat not in stats['challenges_by_category']:
                stats['challenges_by_category'][cat] = 0
            stats['challenges_by_category'][cat] += 1
        
        cache_service.set_stats(stats, ttl=300)
    
    return jsonify(stats)


@scoreboard_bp.get('/api/view')
@login_required
def scoreboard_view_data():
    from models.settings import Settings
    from services.standings import frozen_snapshot, standings_for

    visible = current_user.is_admin or Settings.get('scoreboard_visible', True, type='bool')
    snapshot = frozen_snapshot()
    rows = standings_for(current_user) if visible else []
    index = next((i for i, row in enumerate(rows) if row['id'] == current_user.id), None)
    return jsonify(
        rows=rows[:100], nearby=rows[max(0, index - 2):index + 3] if index is not None else [],
        me=rows[index] if index is not None and not current_user.is_admin else None,
        visible=visible, started=Settings.is_ctf_started(), frozen_at=snapshot['at'] if snapshot else None,
    )
