"""Register the bundled Roman puzzle after building its Blackbox-compatible image."""

from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import app
from models import db
from models.challenge import Challenge
from models.settings import DockerSettings
from services.container_manager import container_orchestrator
from utils.flag_hmac import DEFAULT_FLAG_PREFIX


NAME = 'Roman Challenge'
IMAGE = 'ctf-cyberarena-roman:local'


def import_roman_challenge():
    existing = Challenge.query.filter_by(name=NAME).first()
    if existing:
        if existing.docker_image != IMAGE:
            raise SystemExit(f'A different challenge named {NAME!r} already exists.')
        return existing.id

    container_orchestrator._ensure_docker_client()
    if not container_orchestrator.docker_client:
        raise SystemExit('The Docker engine is unavailable.')
    container_orchestrator.docker_client.images.get(IMAGE)

    config = DockerSettings.get_config()
    if not config.is_image_allowed(IMAGE):
        config.allowed_repositories = '\n'.join([*config.get_allowed_repositories_list(), IMAGE])

    challenge = Challenge(
        name=NAME,
        description='Recover the original message from a Roman archive fragment.',
        category='Web',
        difficulty='easy',
        author='CyberArena',
        initial_points=50,
        is_dynamic=False,
        docker_enabled=True,
        docker_image=IMAGE,
        docker_connection_info='http://{host}:{port}',
        flag=f'{DEFAULT_FLAG_PREFIX}{{{secrets.token_hex(24)}}}',
        is_enabled=True,
        is_visible=True,
    )
    db.session.add(challenge)
    db.session.commit()
    return challenge.id


if __name__ == '__main__':
    with app.app_context():
        print(f'{NAME} is registered as challenge {import_roman_challenge()}.')
