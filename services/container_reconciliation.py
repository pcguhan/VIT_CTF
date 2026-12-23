"""Reconcile platform-owned containers without retiring legitimate in-flight starts."""
import logging
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from models import db
from models.container import ContainerInstance
from models.settings import DockerSettings
from services.container_manager import container_orchestrator

logger = logging.getLogger(__name__)
START_GRACE = timedelta(minutes=5)


def reconcile_containers(app):
    with app.app_context():
        try:
            container_orchestrator._ensure_docker_client()
            client = container_orchestrator.docker_client
            if client is None:
                return
            settings = DockerSettings.get_config()
            clean_stale, clean_expired = settings.cleanup_stale_containers, settings.auto_cleanup_expired
            stale_hours = settings.stale_container_hours or 2
            rows = [(r.id, r.status, r.container_id, r.container_name, r.created_at, r.expires_at)
                    for r in ContainerInstance.query.filter(
                        ContainerInstance.status.in_(['starting', 'running', 'stopping'])).all()]
            db.session.rollback()
            containers = []
            # sparse=True avoids an inspection request for every returned container.
            for container in client.containers.list(all=True, sparse=True, filters={'name': 'ctf-challenge'}):
                attrs = container.attrs
                if isinstance(attrs, dict) and isinstance(attrs.get('State'), str):
                    container = SimpleNamespace(id=container.id, name=container.name,
                        status=attrs['State'], labels=attrs.get('Labels') or {}, attrs=attrs)
                containers.append(container)
            by_id, by_name = {c.id: c for c in containers}, {c.name: c for c in containers}
            tracked, now = set(), datetime.utcnow()
            for row_id, status, container_id, name, created, expires in rows:
                tracked.add(name)
                container = by_id.get(container_id) or by_name.get(name)
                if status == 'starting' and created and now - created < START_GRACE:
                    continue
                reason = None
                if status == 'stopping':
                    reason = 'Completed pending removal'
                elif status in ('starting', 'running'):
                    if clean_expired and expires and expires <= now:
                        reason = 'Container expired'
                    elif container is None:
                        reason = 'Container not found in Docker'
                    elif status == 'starting':
                        reason = 'Container start did not finish'
                    elif container.status in ('exited', 'dead', 'created'):
                        reason = 'Container exited'
                elif clean_stale and container is not None:
                    reason = 'Removed leftover container'
                if reason:
                    container_orchestrator.retire_instance(row_id, status, reason, force_remove=True)
            if clean_stale:
                for container in containers:
                    if container.name in tracked or not container.labels.get('ctf.session_id'):
                        continue
                    known = ContainerInstance.query.filter_by(container_name=container.name).first()
                    if known:
                        if known.is_active():
                            continue
                        container_orchestrator.retire_instance(known.id, known.status, 'Removed leftover container', force_remove=True)
                        continue
                    created = container.attrs.get('Created')
                    if not created:
                        continue
                    try:
                        created = (datetime.fromtimestamp(created, timezone.utc) if isinstance(created, (int, float))
                                   else datetime.fromisoformat(created.replace('Z', '+00:00')))
                        if created > datetime.now(timezone.utc) - timedelta(hours=stale_hours):
                            continue
                    except (ValueError, TypeError):
                        continue
                    client.containers.get(container.id).remove(force=True)
        except Exception:
            logger.exception('Container reconciliation failed')
            db.session.rollback()
        finally:
            db.session.remove()


def run_reconciliation_loop(app, interval_seconds=60):
    while True:
        reconcile_containers(app)
        time.sleep(interval_seconds)
