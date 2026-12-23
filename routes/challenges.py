from flask import Blueprint, render_template, request, jsonify, flash, redirect, url_for, current_app
from flask_login import login_required, current_user
from models import db
from models.challenge import Challenge, SolvePDF
from flask import abort, send_file, session
from io import BytesIO
from models.submission import Submission, Solve
from models.file import ChallengeFile
from models.user import User
from services.challenge_catalog import catalog_challenges_for
from services.scoring import ScoringService
from services.cache import cache_service
from services.websocket import WebSocketService
from utils.audit import log_audit_event
from utils.identity import split_vit_name
from routes.arena import arena_page
from security_utils import CSRFProtection
from datetime import datetime
import re

challenges_bp = Blueprint('challenges', __name__, url_prefix='/labs')


# Blueprint-level exception handler to ensure AJAX calls get JSON errors
@challenges_bp.errorhandler(Exception)
def _handle_challenges_exception(error):
    from werkzeug.exceptions import HTTPException
    if isinstance(error, HTTPException):
        return jsonify(success=False, message=error.description), error.code
    import traceback
    current_app.logger.error(f"Unhandled exception in challenges blueprint: {error}\n{traceback.format_exc()}")
    # Return JSON for AJAX/Fetch callers to avoid JSON.parse errors on HTML 500 pages
    return jsonify({'success': False, 'message': 'Internal server error'}), 500

@challenges_bp.route('/')
@challenges_bp.get('/api/catalog', defaults={'as_json': True}, endpoint='catalog')
@login_required
def list_challenges(as_json=False):
    from models.settings import Settings
    
    # Check CTF status
    ctf_status = Settings.get_ctf_status()
    if not as_json:
        page = arena_page()
        if page is not None:
            return page
    elif not current_user.is_admin and ctf_status != 'running':
        start = Settings.get('ctf_start_time', type='datetime')
        return jsonify(challenges=[], status=ctf_status, start=start.isoformat() + 'Z' if start else None)
    
    # Check if CTF has started (admins bypass this check)
    if not current_user.is_admin and ctf_status == 'not_started':
        start_time = Settings.get('ctf_start_time', type='datetime')
        return render_template('countdown.html', 
                             start_time=start_time,
                             page_title='Labs',
                             return_url=url_for('challenges.list_challenges'))
    
    # If CTF is paused or ended, show status page instead of challenges
    if not current_user.is_admin and ctf_status in ('paused', 'ended'):
        return render_template('ctf_status.html', status=ctf_status)
    
    challenges = catalog_challenges_for(current_user, ctf_status)
    challenge_ids = [challenge.id for challenge in challenges]
    solved_ids = {solve.challenge_id for solve in Solve.query.filter(
        Solve.user_id == current_user.id, Solve.challenge_id.in_(challenge_ids)
    )}
    file_challenge_ids = set()
    if as_json and challenge_ids:
        file_challenge_ids = {
            challenge_id for (challenge_id,) in db.session.query(ChallengeFile.challenge_id)
            .filter(ChallengeFile.challenge_id.in_(challenge_ids))
            .group_by(ChallengeFile.challenge_id)
        }

    # Group by category for the server-rendered page; the JSON catalog is a flat list.
    categories = {}
    for challenge in challenges:
        challenge_data = challenge.to_dict(include_flag=False)
        challenge_data['solved'] = challenge.id in solved_ids
        if as_json:
            challenge_data['has_files'] = challenge.id in file_challenge_ids
        categories.setdefault(challenge.category, []).append(challenge_data)

    if as_json:
        return jsonify(challenges=[challenge for items in categories.values() for challenge in items],
                       status=ctf_status)
    return render_template('challenges.html', categories=categories)


def _can_view_solution(challenge, solved):
    if current_user.is_admin:
        return challenge.id in session.get('admin_pdf_previews', [])
    return solved


@challenges_bp.get('/<int:challenge_id>/solution.pdf')
@login_required
def solution_pdf(challenge_id):
    from models.settings import Settings

    challenge = Challenge.query.get_or_404(challenge_id)
    if not current_user.is_admin and (not Settings.is_ctf_running() or not challenge.is_enabled
                                      or not challenge.is_visible_to_user(current_user.id)):
        abort(404)
    if not _can_view_solution(challenge, challenge.is_solved_by_user(current_user.id)):
        abort(404)
    pdf = SolvePDF.query.get_or_404(challenge_id)
    response = send_file(BytesIO(pdf.content), mimetype='application/pdf',
                         download_name=f'challenge-{challenge_id}-solution.pdf',
                         as_attachment=request.args.get('download') == '1')
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@challenges_bp.route('/<int:challenge_id>')
@challenges_bp.get('/<int:challenge_id>/api', defaults={'as_json': True}, endpoint='challenge_data')
@login_required
def view_challenge(challenge_id, as_json=False):
    """View challenge details"""
    from models.settings import Settings
    
    challenge = Challenge.query.get_or_404(challenge_id)

    if not as_json:
        page = arena_page()
        if page is not None:
            return page
    if not current_user.is_admin and not Settings.is_ctf_running():
        if as_json:
            return jsonify(success=False, message='The event is currently unavailable.'), 403
        return redirect(url_for('challenges.list_challenges'))
    
    # Check if challenge is enabled
    if not current_user.is_admin and not challenge.is_enabled:
        if as_json:
            return jsonify(success=False, message='Challenge not found'), 404
        flash('Challenge not found', 'error')
        return redirect(url_for('challenges.list_challenges'))

    if not current_user.is_admin:
        if not challenge.is_visible_to_user(current_user.id):
            if as_json:
                return jsonify(success=False, message='Challenge not found'), 404
            flash('Challenge not found', 'error')
            return redirect(url_for('challenges.list_challenges'))
    
    solved = challenge.is_solved_by_user(current_user.id)

    challenge_data = challenge.to_dict(include_flag=False)
    challenge_data['solved'] = solved
    if _can_view_solution(challenge, solved) and challenge.solve_pdf is not None:
        challenge_data['solution_url'] = url_for('challenges.solution_pdf', challenge_id=challenge_id)
    
    # Get challenge files and images
    challenge_files = ChallengeFile.query.filter_by(challenge_id=challenge_id, is_image=False).all()
    files_data = [f.to_dict() for f in challenge_files]
    
    challenge_images = ChallengeFile.query.filter_by(challenge_id=challenge_id, is_image=True).all()
    images_data = [{'url': img.get_download_url(), 'original_filename': img.original_filename, 'id': img.id} for img in challenge_images]
    
    # Get hints
    from models.hint import Hint
    hints = Hint.query.filter_by(challenge_id=challenge_id).order_by(Hint.order).all()
    hints_data = []
    for hint in hints:
        # Check if unlocked
        unlocked = hint.is_unlocked_by_user(current_user.id)
        can_unlock, reason = hint.can_unlock(current_user.id)
        
        hint_info = {
            'id': hint.id,
            'cost': hint.cost,
            'order': hint.order,
            'unlocked': unlocked,
            'can_unlock': can_unlock,
            'locked_reason': reason,
        }
        
        if unlocked or current_user.is_admin:
            hint_info['content'] = hint.content
        
        hints_data.append(hint_info)
    
    solvers = [
        {'id': solve.id, 'name': solve.user.public_name, 'reg_no': solve.user.reg_no, 'solved_at': solve.solved_at}
        for solve in Solve.query.filter_by(challenge_id=challenge_id).join(User).order_by(Solve.solved_at)
    ]
    
    challenge_data['solvers'] = solvers
    challenge_data['solver_count'] = len(solvers)
    
    if as_json:
        first_solve = (
            challenge.participant_solves()
            .join(Solve.user)
            .with_entities(User.full_name, User.username)
            .filter(Solve.is_first_blood.is_(True))
            .order_by(Solve.solved_at, Solve.id)
            .first()
        )
        first_blood = None
        if first_solve:
            name, reg_no = split_vit_name(first_solve.full_name, first_solve.username)
            first_blood = {'name': name, 'reg_no': reg_no}

        if challenge.docker_enabled:
            from services.container_manager import dynamic_flag_prefix
            flag_prefix = dynamic_flag_prefix(challenge)
        else:
            prefix, separator, _ = (challenge.flag or '').partition('{')
            flag_prefix = prefix if separator and prefix else 'flag'
        # Only a conventional short prefix is a format hint; anything else (regex flags,
        # long phrases) could reveal part of the answer.
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,15}', flag_prefix):
            flag_prefix = 'flag'
        challenge_data.update(
            first_blood=first_blood,
            flag_case_sensitive=bool(challenge.flag_case_sensitive),
            flag_prefix=flag_prefix,
            has_files=bool(challenge_files or challenge_images),
        )
        return jsonify(challenge=challenge_data, files=files_data, images=images_data, hints=hints_data)
    return render_template('challenge_detail.html',
                          challenge=challenge_data, 
                          files=files_data,
                          images=images_data,
                          hints=hints_data)


def _test_admin_flag(challenge, submitted_flag):
    matched_flag = challenge.check_flag(submitted_flag, user_id=current_user.id) if submitted_flag else None
    is_correct = matched_flag is not None
    log_audit_event(
        user_id=current_user.id,
        action='ADMIN_TEST_FLAG',
        details={'challenge_id': challenge.id, 'is_correct': is_correct},
    )
    if is_correct:
        if challenge.solve_pdf is not None:
            # Bound the signed session cookie while supporting multiple preview tabs.
            previews = [cid for cid in session.get('admin_pdf_previews', []) if cid != challenge.id]
            session['admin_pdf_previews'] = previews[-31:] + [challenge.id]
        return jsonify(success=True, message='Correct flag (admin test, not scored)', test=True), 200
    return jsonify(success=False, message='Incorrect flag (admin test)', test=True), 400


@challenges_bp.route('/<int:challenge_id>/submit', methods=['POST'])
@login_required
@CSRFProtection.csrf_protect()
def submit_flag(challenge_id):
    """Submit a flag for a challenge"""
    from models.settings import DockerSettings, Settings
    
    # Check CTF status
    ctf_status = None if current_user.is_admin else Settings.get_ctf_status()
    
    if ctf_status == 'not_started':
        start_time = Settings.get('ctf_start_time')
        return jsonify({
            'success': False, 
            'message': f'The lab session has not started yet. Starts at: {start_time.strftime("%Y-%m-%d %H:%M UTC") if start_time else "TBD"}'
        }), 403
    
    if ctf_status == 'ended':
        end_time = Settings.get('ctf_end_time')
        return jsonify({
            'success': False, 
            'message': f'The lab session has ended. Ended at: {end_time.strftime("%Y-%m-%d %H:%M UTC") if end_time else "Unknown"}'
        }), 403
    
    if ctf_status == 'paused':
        return jsonify({
            'success': False, 
            'message': 'The lab session is currently paused by administrators. Please wait for it to resume.'
        }), 403
    
    challenge = Challenge.query.get_or_404(challenge_id)
    
    if not current_user.is_admin:
        if not challenge.is_visible_to_user(current_user.id):
            return jsonify({'success': False, 'message': 'Challenge not found'}), 404
    
    # Check if challenge is enabled
    if not challenge.is_enabled and not current_user.is_admin:
        return jsonify({
            'success': False, 
            'message': 'This challenge is temporarily disabled. Please try again later.'
        }), 403
    
    submitted_flag = request.form.get('flag', '').strip()
    
    if not submitted_flag and not current_user.is_admin:
        return jsonify({'success': False, 'message': 'Please enter a flag'}), 400
    
    
    
    solve_lock_key = f"solve_lock:{challenge_id}:{current_user.id}"
    if not cache_service.redis_client.set(solve_lock_key, "1", nx=True, ex=10):
        return jsonify({
            'success': False,
            'message': 'Please wait a moment before resubmitting.'
        }), 429
    try:
        if current_user.is_admin:
            return _test_admin_flag(challenge, submitted_flag)

        # TOCTOU FIX: Acquire row-level lock on the Challenge row BEFORE checking
        # already_solved. This serializes concurrent flag submissions for the same
        # challenge, preventing double-solve and double first-blood race conditions.
        # The lock is held until the transaction commits or rolls back.
        Challenge.query.filter_by(id=challenge_id).with_for_update().first()
        already_solved = challenge.is_solved_by_user(current_user.id)

        if already_solved:
            return jsonify({'success': False, 'message': 'This challenge has already been solved'}), 400

        # Check max attempts limit (0 means unlimited)
        if challenge.max_attempts and challenge.max_attempts > 0:
            user_attempts = Submission.query.filter_by(challenge_id=challenge_id, user_id=current_user.id).count()
            if user_attempts >= challenge.max_attempts:
                return jsonify({
                    'success': False,
                    'message': f'Maximum attempts ({challenge.max_attempts}) reached for this challenge'
                }), 400

        # Rate limiting check (prevent brute force)
        rate_limit_key = f'submissions:{current_user.id}:{challenge_id}'
        is_allowed, remaining = cache_service.check_rate_limit(rate_limit_key, limit=10, window=60)

        if not is_allowed:
            return jsonify({
                'success': False,
                'message': 'Too many attempts. Please wait before trying again.'
            }), 429

        # Check the flag
        matched_flag = challenge.check_flag(submitted_flag, user_id=current_user.id)
        is_correct = matched_flag is not None

        # Create submission record
        submission = Submission(
            user_id=current_user.id,
            challenge_id=challenge_id,
            submitted_flag=submitted_flag,
            is_correct=is_correct,
            ip_address=request.remote_addr
        )
        db.session.add(submission)

        log_audit_event(
            user_id=current_user.id,
            action='SUBMIT_FLAG',
            details={'challenge_id': challenge_id, 'is_correct': is_correct}
        )

        if is_correct:
            participant_solves = challenge.participant_solves()
            current_solve_count = participant_solves.count()
            points = ScoringService.calculate_dynamic_points(challenge, solve_count=current_solve_count)

            # Check if flag has a points override
            if hasattr(matched_flag, 'points_override') and matched_flag.points_override:
                points = matched_flag.points_override

            # Check if this is first blood (first solve of this challenge)
            is_first_blood = False
            first_blood_bonus = Settings.get('first_blood_bonus', 0, type='int')

            existing_solve = participant_solves.with_for_update().first()
            if existing_solve is None:
                is_first_blood = True
                points += max(first_blood_bonus, 0)

            solve = Solve(
                user_id=current_user.id,
                challenge_id=challenge_id,
                flag_id=matched_flag.id if hasattr(matched_flag, 'id') else None,
                points_earned=points,
                is_first_blood=is_first_blood
            )
            db.session.add(solve)

            # Auto-stop container if challenge has one (cleanup after solve)
            if challenge.docker_enabled:
                try:
                    if DockerSettings.get_config().auto_cleanup_on_solve:
                        from services.container_manager import container_orchestrator
                        stop_result = container_orchestrator.stop_container(challenge_id, current_user.id, force=True)
                        if stop_result.get('success'):
                            current_app.logger.info(f"Auto-stopped container for solved challenge {challenge_id} by user {current_user.id}")
                        else:
                            current_app.logger.warning(f"Failed to auto-stop container for solved challenge {challenge_id}: {stop_result.get('error', 'Unknown error')}")
                except Exception as e:
                    current_app.logger.error(f"Error auto-stopping container for solved challenge {challenge_id}: {e}")

            # Scores are automatically calculated from Solve records

            try:
                db.session.commit()
            except Exception as commit_err:
                db.session.rollback()
                # Handle duplicate solve (race condition with concurrent submissions)
                err_msg = str(commit_err).lower()
                if 'unique' in err_msg or 'duplicate' in err_msg or 'integrity' in err_msg:
                    return jsonify({'success': False, 'message': 'This challenge has already been solved'}), 400
                raise

            # Invalidate caches
            cache_service.invalidate_scoreboard()
            cache_service.invalidate_challenge(challenge_id)
            cache_service.invalidate_user(current_user.id)

            # Emit WebSocket events for live updates
            solve_data = {
                'user': current_user.public_name,
                'reg_no': current_user.reg_no,
                'challenge': challenge.name,
                'category': challenge.category,
                'points': points,
                'timestamp': datetime.utcnow().isoformat()
            }
            if challenge.is_visible and challenge.is_enabled:
                WebSocketService.emit_new_solve(solve_data)

            # Update challenge points (may have changed)
            new_points = challenge.get_current_points()
            if challenge.is_visible and challenge.is_enabled and new_points != points:
                WebSocketService.emit_challenge_update({
                    'id': challenge.id,
                    'name': challenge.name,
                    'points': new_points
                })

            WebSocketService.emit_scoreboard_update(ScoringService.get_scoreboard(limit=100))

            return jsonify({
                'success': True,
                'message': 'Correct flag! Challenge solved!',
                'points': points,
                'first_blood': is_first_blood,
            })
        else:
            db.session.commit()

            # Calculate remaining attempts if limited
            attempts_remaining = None
            if challenge.max_attempts and challenge.max_attempts > 0:
                attempts_used = Submission.query.filter_by(challenge_id=challenge_id, user_id=current_user.id).count()
                attempts_remaining = challenge.max_attempts - attempts_used

            response = {
                'success': False,
                'message': 'Incorrect flag'
            }

            if attempts_remaining is not None:
                response['attempts_remaining'] = attempts_remaining
                if attempts_remaining > 0:
                    response['message'] += f' ({attempts_remaining} attempts remaining)'

            return jsonify(response), 400
    finally:
        cache_service.redis_client.delete(solve_lock_key)


@challenges_bp.route('/solves/<int:challenge_id>')
@login_required
def challenge_solves(challenge_id):
    """Get list of users who solved a challenge (Admin only)"""
    # Restrict to admin only - removed public access
    if not current_user.is_admin:
        return jsonify({'error': 'Admin access required'}), 403
    
    challenge = Challenge.query.get_or_404(challenge_id)
    
    solves = Solve.query.filter_by(challenge_id=challenge_id)\
        .order_by(Solve.solved_at.asc()).all()
    
    solve_list = []
    for solve in solves:
        if solve.user:
            solve_list.append({
                'name': solve.user.public_name,
                'reg_no': solve.user.reg_no,
                'type': 'user',
                'solved_at': solve.solved_at.isoformat(),
                'points': solve.points_earned,
                'is_first_blood': solve.is_first_blood
            })
    return jsonify({
        'challenge': challenge.name,
        'solves': solve_list
    })
