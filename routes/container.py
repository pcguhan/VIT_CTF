"""
Container Management Routes
Endpoints for starting, stopping, and managing challenge containers
"""

from flask import Blueprint, request, jsonify, render_template
from flask_login import login_required, current_user
from models import db
from models.container import ContainerInstance, ContainerEvent
from models.challenge import Challenge
from models.settings import Settings
from security_utils import CSRFProtection
from services.container_manager import container_orchestrator
from datetime import datetime

container_bp = Blueprint('container', __name__, url_prefix='/container')


def container_access_error(challenge_id):
    if current_user.is_admin:
        return None
    if not Settings.is_ctf_running():
        return jsonify(success=False, error='The event is currently unavailable.'), 403
    challenge = db.session.get(Challenge, challenge_id)
    if not challenge or not challenge.is_enabled or not challenge.is_visible_to_user(current_user.id):
        return jsonify(success=False, error='Challenge not found'), 404
    return None


@container_bp.route('/start', methods=['POST'])
@login_required
@CSRFProtection.csrf_protect()
def start_container():
    """Start a Docker container for a challenge"""
    try:
        data = request.get_json()
        challenge_id = data.get('challenge_id')
        
        if not challenge_id:
            return jsonify({'success': False, 'error': 'Missing challenge_id'}), 400
        error = container_access_error(challenge_id)
        if error:
            return error
        
        # Start container
        result = container_orchestrator.start_container(
            challenge_id=challenge_id,
            user_id=current_user.id,
            ip_address=request.remote_addr or '0.0.0.0',
        )
        
        if result['success']:
            return jsonify(result), 200
        else:
            return jsonify(result), 400
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Server error: {str(e)}'
        }), 500


@container_bp.route('/stop', methods=['POST'])
@login_required
@CSRFProtection.csrf_protect()
def stop_container():
    """Stop a running container"""
    try:
        data = request.get_json()
        challenge_id = data.get('challenge_id')
        
        if not challenge_id:
            return jsonify({'success': False, 'error': 'Missing challenge_id'}), 400
        
        result = container_orchestrator.stop_container(
            challenge_id=challenge_id,
            user_id=current_user.id
        )
        
        if result['success']:
            return jsonify(result), 200
        else:
            return jsonify(result), 400
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Server error: {str(e)}'
        }), 500


@container_bp.route('/revert', methods=['POST'])
@login_required
@CSRFProtection.csrf_protect()
def revert_container():
    """Revert (restart) a container"""
    try:
        data = request.get_json()
        challenge_id = data.get('challenge_id')
        
        if not challenge_id:
            return jsonify({'success': False, 'error': 'Missing challenge_id'}), 400
        error = container_access_error(challenge_id)
        if error:
            return error
        
        result = container_orchestrator.revert_container(
            challenge_id=challenge_id,
            user_id=current_user.id,
            ip_address=request.remote_addr or '0.0.0.0',
        )
        
        if result['success']:
            return jsonify(result), 200
        else:
            return jsonify(result), 400
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Server error: {str(e)}'
        }), 500


@container_bp.route('/status', methods=['GET'])
@login_required
def get_status():
    """Get status of user's container for a challenge"""
    try:
        challenge_id = request.args.get('challenge_id', type=int)
        
        if not challenge_id:
            return jsonify({'success': False, 'error': 'Missing challenge_id'}), 400
        
        error = container_access_error(challenge_id)
        if error:
            return error

        result = container_orchestrator.get_container_status(
            challenge_id=challenge_id,
            user_id=current_user.id
        )
        
        return jsonify(result), 200
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Server error: {str(e)}'
        }), 500


@container_bp.route('/my-containers', methods=['GET'])
@login_required
def list_my_containers():
    """List all containers for current user"""
    try:
        containers = ContainerInstance.query.filter_by(
            user_id=current_user.id
        ).filter(
            ContainerInstance.status.in_(['starting', 'running'])
        ).all()
        
        result = []
        for container in containers:
            challenge = container.challenge
            if not current_user.is_admin and (
                not challenge or not challenge.is_enabled or not challenge.is_visible_to_user(current_user.id)
            ):
                continue
            connection_info = container_orchestrator._build_connection_info(
                challenge,
                container.host_ip,
                container.host_port
            ) if challenge and container.host_port else None
            
            result.append({
                **container.to_dict(),
                'challenge_name': challenge.name if challenge else 'Unknown',
                'connection_info': connection_info
            })
        
        return jsonify({
            'success': True,
            'containers': result
        }), 200
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Server error: {str(e)}'
        }), 500


@container_bp.route('/force-cleanup', methods=['POST'])
@login_required
@CSRFProtection.csrf_protect()
def force_cleanup():
    """
    Force cleanup of user's expired/stuck containers.
    Removes DB records and attempts to stop/remove Docker containers.
    """
    try:
        data = request.get_json() or {}
        challenge_id = data.get('challenge_id')
        
        query = ContainerInstance.query.filter_by(user_id=current_user.id)
        if challenge_id:
            query = query.filter_by(challenge_id=challenge_id)
        else:
            query = query.filter(db.or_(ContainerInstance.status.in_(['stopped', 'error', 'stopping']),
                                       ContainerInstance.expires_at < datetime.utcnow()))
        rows = [(r.id, r.status) for r in query.all()]
        if not rows:
            return jsonify(success=False, error='No containers found to clean up'), 404
        cleaned = sum(container_orchestrator.retire_instance(row_id, status, 'Force cleanup')
                      for row_id, status in rows)
        if cleaned == len(rows):
            return jsonify(success=True, message=f'Cleaned up {cleaned} container(s)', cleaned_count=cleaned)
        return jsonify(success=False, error=f'Cleaned up {cleaned} of {len(rows)} containers; cleanup will retry.'), 503
    except Exception:
        db.session.rollback()
        return jsonify(success=False, error='Cleanup unavailable. Please try again.'), 503
