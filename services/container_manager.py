"""
Docker Container Orchestration Service
Manages container lifecycle for challenge instances
"""

import docker
import random
import hashlib
import tempfile
import json
import platform
import time
from weakref import WeakKeyDictionary
from contextlib import contextmanager
from threading import RLock, BoundedSemaphore
from uuid import uuid4
from datetime import datetime, timedelta
from math import ceil
from pathlib import Path
from flask import current_app, request, has_request_context
from sqlalchemy.orm import joinedload
from models import db
from models.container import ContainerInstance, ContainerEvent
from models.challenge import Challenge
from models.settings import DockerSettings
from services.cache import cache_service
from utils.flag_hmac import DEFAULT_FLAG_PREFIX, generate_hmac_flag

# Challenge containers live on their own bridge. The app is not attached to it,
# containers on it cannot talk to each other (enable_icc=false), and the host
# firewall (scripts/harden_challenge_network.sh) blocks outbound traffic and the
# cloud metadata address from this bridge by its fixed interface name.
CHALLENGE_NETWORK = 'cyberarena_challenges'
CHALLENGE_BRIDGE = 'ca-labs0'
CHALLENGE_NETWORK_OPTIONS = {
    'com.docker.network.bridge.name': CHALLENGE_BRIDGE,
    'com.docker.network.bridge.enable_icc': 'false',
}


_network_checks = WeakKeyDictionary()
_network_lock = RLock()


def ensure_challenge_network(client):
    """Check isolation once a minute, and create only the configured network."""
    with _network_lock:
        cached = _network_checks.get(client)
        if cached and time.monotonic() - cached[0] < 60:
            return cached[1]
        try:
            network = client.networks.get(CHALLENGE_NETWORK)
        except docker.errors.NotFound:
            network = client.networks.create(CHALLENGE_NETWORK, driver='bridge',
                options=CHALLENGE_NETWORK_OPTIONS, labels={'ctf.role': 'challenges'})
        attrs = network.attrs
        if isinstance(attrs, dict):
            options = attrs.get('Options') or {}
            if any(options.get(key) != value for key, value in CHALLENGE_NETWORK_OPTIONS.items()):
                raise RuntimeError('Challenge network isolation settings do not match; run the host firewall setup.')
        _network_checks[client] = (time.monotonic(), network)
        return network


def challenge_security_options(config, settings=None) -> dict:
    """Docker run options that confine a participant challenge container.

    Capabilities are dropped to config['CHALLENGE_CAPABILITIES'], setuid escalation is
    blocked unless CHALLENGE_NO_NEW_PRIVILEGES is false, and when a memory limit is set
    the container may not use swap beyond it.
    """
    options = {
        'cap_drop': ['ALL'],
        'cap_add': list(config.get('CHALLENGE_CAPABILITIES') or []),
        'log_config': docker.types.LogConfig(type='json-file', config={'max-size': '1m', 'max-file': '2'}),
    }
    if config.get('CHALLENGE_NO_NEW_PRIVILEGES', True):
        options['security_opt'] = ['no-new-privileges:true']
    memory = getattr(settings, 'max_memory_mb', None)
    if memory is not None and memory > 0:
        options['memswap_limit'] = f'{memory}m'
    return options


def dynamic_flag_prefix(challenge) -> str:
    flag = getattr(challenge, 'flag', None) or ''
    if '{' in flag:
        return flag.split('{', 1)[0] or DEFAULT_FLAG_PREFIX
    return DEFAULT_FLAG_PREFIX


class ContainerOrchestrator:
    """Orchestrates Docker containers for CTF challenges"""
    
    def __init__(self):
        self.docker_client = None
        self._client_initialized = False
        self._lifecycle_lock = RLock()
        self._start_semaphore = None

    @contextmanager
    def admission(self):
        """Serialize short reservations; Docker calls must stay outside this block."""
        with self._lifecycle_lock:
            settings = (DockerSettings.query.order_by(DockerSettings.id)
                        .with_for_update().populate_existing().first())
            try:
                yield settings
                db.session.commit()
            except Exception:
                db.session.rollback()
                raise

    @contextmanager
    def start_slots(self):
        if self._start_semaphore is None:
            self._start_semaphore = BoundedSemaphore(current_app.config['CHALLENGE_START_CONCURRENCY'])
        with self._start_semaphore:
            yield

    def retire_instance(self, instance_id, expected_status=None, reason='Container stopped', *, force_remove=False):
        """Retain the reservation until Docker confirms removal; failures remain retryable."""
        if self.docker_client is None:
            self._ensure_docker_client()
        if not self.docker_client:
            return False
        DockerSettings.get_config()
        with self.admission():
            instance = db.session.get(ContainerInstance, instance_id, populate_existing=True)
            if instance is None or (expected_status is not None and instance.status != expected_status):
                return False
            name = instance.container_name
            identifier = name if instance.container_id.startswith('starting_') else instance.container_id
            instance.status = 'stopping'
        try:
            container = self.docker_client.containers.get(identifier)
            if container.status not in ('exited', 'dead', 'created'):
                container.stop(timeout=10)
            if force_remove:
                container.remove(force=True)
            else:
                container.remove()
        except docker.errors.NotFound:
            pass
        except Exception:
            current_app.logger.exception('Could not remove challenge container %s', name)
            return False
        with self.admission():
            instance = db.session.get(ContainerInstance, instance_id, populate_existing=True)
            if instance is None:
                return True
            instance.status = 'stopped'
            instance.stopped_at = datetime.utcnow()
            instance.error_message = reason
            session_id = instance.session_id
        self._log_event(instance_id, 'stopped', reason, event_type='stop')
        try:
            cache_service.delete(f'container_session:{session_id}')
            cache_service.delete(f'dynamic_flag:{session_id}')
        except Exception:
            current_app.logger.warning('Could not clear retired instance cache', exc_info=True)
        return True
    
    def _ensure_docker_client(self):
        """Ensure Docker client is initialized (lazy initialization)"""
        if self._client_initialized:
            return
        
        try:
            settings = DockerSettings.get_config()
            
            if not settings.hostname:
                # Use local Docker socket on Linux/macOS, but Docker Desktop on Windows
                if platform.system().lower() == 'windows':
                    self.docker_client = docker.DockerClient(base_url='npipe:////./pipe/docker_engine')
                else:
                    self.docker_client = docker.from_env()
            elif settings.tls_enabled and settings.ca_cert:
                # Use TLS connection
                tls_config = self._create_tls_config(settings)
                self.docker_client = docker.DockerClient(
                    base_url=settings.hostname,
                    tls=tls_config
                )
            else:
                # Plain TCP connection
                self.docker_client = docker.DockerClient(base_url=settings.hostname)
            
            # Test connection
            self.docker_client.ping()
            if current_app:
                current_app.logger.info("Docker client initialized successfully")
            self._client_initialized = True
            
        except Exception as e:
            if current_app:
                current_app.logger.error(f"Failed to initialize Docker client: {e}")
            self.docker_client = None
            self._client_initialized = False
    
    def _init_docker_client(self):
        """Initialize Docker client with settings (deprecated, use _ensure_docker_client)"""
        self._ensure_docker_client()
    
    def _create_tls_config(self, settings):
        """Create TLS configuration from certificates"""
        try:
            # Write certificates to temp files
            ca_file = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.pem')
            ca_file.write(settings.ca_cert)
            ca_file.close()
            
            client_cert_file = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.pem')
            client_cert_file.write(settings.client_cert)
            client_cert_file.close()
            
            client_key_file = tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.pem')
            client_key_file.write(settings.client_key)
            client_key_file.close()
            
            tls_config = docker.tls.TLSConfig(
                client_cert=(client_cert_file.name, client_key_file.name),
                ca_cert=ca_file.name,
                verify=True
            )
            
            return tls_config
        except Exception as e:
            current_app.logger.error(f"Failed to create TLS config: {e}")
            return None
    
    def start_container(self, challenge_id, user_id, ip_address, *, last_revert_time=None):
        """
        Start a Docker container for a challenge
        
        Args:
            challenge_id: Challenge ID
            user_id: User ID
            ip_address: Client IP address
            last_revert_time: Timestamp carried over when restarting an instance
        
        Returns:
            dict: Success/error response with container details
        """
        self._ensure_docker_client()
        
        if not self.docker_client:
            return {
                'success': False,
                'error': 'Docker is not configured. Please contact administrator.'
            }

        session_id = None
        unremoved_container_name = None
        try:
            # Get challenge and settings
            challenge = Challenge.query.get(challenge_id)
            if not challenge:
                return {'success': False, 'error': 'Challenge not found'}
            
            if not challenge.docker_enabled or not challenge.docker_image:
                return {'success': False, 'error': 'This challenge does not support containers'}
            
            DockerSettings.get_config()
            db.session.rollback()  # Release this request's connection before admission waits.
            with self.admission() as settings:
                challenge = db.session.get(Challenge, challenge_id, populate_existing=True)
                if not challenge or not challenge.docker_enabled or not challenge.docker_image:
                    return {'success': False, 'error': 'This challenge does not support containers'}
                # Check if image is allowed
                if not settings.is_image_allowed(challenge.docker_image):
                    return {
                        'success': False,
                        'error': 'This Docker image is not in the allowed repositories'
                    }
            
                # Use a locking read to see starts committed while this request waited for the settings row.
                active_instances = ContainerInstance.query.filter(
                    ContainerInstance.status.in_(['starting', 'running', 'stopping'])
                ).with_for_update().populate_existing().all()
                user_instances = [instance for instance in active_instances if instance.user_id == user_id]
                existing_count = len(user_instances)
                user_limit = settings.max_containers_per_user
                if user_limit is not None and existing_count >= user_limit:
                    instance_label = 'instance' if existing_count == 1 else 'instances'
                    return {
                        'success': False,
                        'error': (
                            f'You already have {existing_count} active {instance_label}. Stop one first.'
                            if user_instances else 'Starting challenge instances is currently disabled.'
                        ),
                        'existing_challenge_id': user_instances[0].challenge_id if user_instances else None
                    }

                existing_container = next((
                    instance for instance in user_instances if instance.challenge_id == challenge.id
                ), None)

                if existing_container:
                    if existing_container.status == 'starting':
                        return {
                            'success': False,
                            'error': 'An instance for this challenge is already starting.',
                            'status': 'starting'
                        }
                    # Check revert cooldown
                    if existing_container.last_revert_time:
                        cooldown_end = existing_container.last_revert_time + timedelta(
                            minutes=settings.revert_cooldown_minutes
                        )
                        if datetime.utcnow() < cooldown_end:
                            remaining = (cooldown_end - datetime.utcnow()).total_seconds()
                            return {
                                'success': False,
                                'error': f'Please wait {int(remaining)} seconds before reverting',
                                'status': 'cooldown',
                                'remaining_seconds': int(remaining)
                            }
                
                    return {
                        'success': False,
                        'error': 'Container already running. Use revert to restart.',
                        'status': 'running',
                        'container': existing_container.to_dict()
                    }

                global_limit = settings.max_concurrent_containers
                if global_limit is not None and len(active_instances) >= global_limit:
                    return {
                        'success': False,
                        'error': 'The server has reached its challenge instance limit.', 'retry_after': 10
                    }

                port = self._get_available_port(settings)
                if port is None:
                    return {'success': False, 'error': 'No available ports in range.', 'retry_after': 10}

                # Generate session ID
                session_id = uuid4().hex

                # Create container name
                container_name = f"ctf-challenge-user{user_id}-chal{challenge_id}-{session_id}"
            
                # Create database record with starting status
                instance = ContainerInstance(
                    challenge_id=challenge_id,
                    user_id=user_id,
                    session_id=session_id,
                    container_id=f"starting_{session_id}",  # Temporary, will be updated
                    container_name=container_name,
                    docker_image=challenge.docker_image,
                    port=port,
                    host_port=port,
                    status='starting',
                    host_ip=self._get_docker_host(),
                    last_revert_time=last_revert_time,
                    started_at=datetime.utcnow(),
                    expires_at=datetime.utcnow() + timedelta(minutes=settings.container_lifetime_minutes)
                )
                db.session.add(instance)
            
            # Log event
            self._log_event(instance.id, 'starting', 'Starting container', event_type='start')
            # Generate dynamic flag if docker is enabled
            dynamic_flag = None
            if challenge.docker_enabled:
                dynamic_flag = self._generate_dynamic_flag(challenge, instance.user_id)
                if dynamic_flag:
                    try:
                        if hasattr(instance, 'dynamic_flag'):
                            instance.dynamic_flag = dynamic_flag
                        else:
                            cache_service.set(f"dynamic_flag:{session_id}", dynamic_flag, ttl=settings.container_lifetime_minutes * 60)
                    except Exception:
                        cache_service.set(f"dynamic_flag:{session_id}", dynamic_flag, ttl=settings.container_lifetime_minutes * 60)

            # Start Docker container
            container = None
            launch_attempted = False
            try:
                env_vars = {
                    'CTF_USER_ID': str(user_id),
                    'CTF_CHALLENGE_ID': str(challenge_id),
                    'CTF_SESSION_ID': session_id
                }
                if dynamic_flag:
                    env_vars['FLAG'] = dynamic_flag

                # Determine which port the container expects to expose
                target_port = '80/tcp'
                try:
                    image_info = self.docker_client.images.get(challenge.docker_image)
                    exposed_ports = image_info.attrs.get('Config', {}).get('ExposedPorts', {})
                    if exposed_ports:
                        # Get the first exposed port defined in the image
                        target_port = list(exposed_ports.keys())[0]
                        if '/' not in target_port:
                            target_port += '/tcp'
                except Exception as e:
                    current_app.logger.warning(f"Failed to inspect image {challenge.docker_image} for ExposedPorts, defaulting to 80/tcp: {e}")

                run_options = dict(
                    name=container_name,
                    detach=True,
                    ports={target_port: (current_app.config['CHALLENGE_BIND_ADDRESS'], port)},
                    network=CHALLENGE_NETWORK,
                    environment=env_vars,
                    labels={
                        'ctf.challenge_id': str(challenge_id),
                        'ctf.user_id': str(user_id),
                        'ctf.session_id': session_id
                    },
                    restart_policy={'Name': 'no'},
                    remove=False,
                    pids_limit=256
                )
                if settings.max_memory_mb is not None and settings.max_memory_mb > 0:
                    run_options['mem_limit'] = f'{settings.max_memory_mb}m'
                if settings.max_cpu_percent is not None and settings.max_cpu_percent > 0:
                    run_options['nano_cpus'] = int(settings.max_cpu_percent / 100 * 1e9)
                run_options.update(challenge_security_options(current_app.config, settings))

                ensure_challenge_network(self.docker_client)
                launch_attempted = True
                with self.start_slots():
                    tried_ports = set()
                    while True:
                        try:
                            try:
                                container = self.docker_client.containers.run(challenge.docker_image, **run_options)
                            except docker.errors.ImageNotFound:
                                self.docker_client.images.pull(challenge.docker_image)
                                container = self.docker_client.containers.run(challenge.docker_image, **run_options)
                            break
                        except docker.errors.APIError as error:
                            message = str(error).lower()
                            if not any(text in message for text in ('port is already allocated', 'address already in use', 'failed to bind host port')):
                                raise
                            try:
                                self.docker_client.containers.get(container_name).remove(force=True)
                            except docker.errors.NotFound:
                                pass
                            tried_ports.add(port)
                            with self.admission() as limits:
                                reserved = db.session.get(ContainerInstance, instance.id, populate_existing=True)
                                if reserved.status != 'starting':
                                    raise RuntimeError('Instance was cancelled during startup')
                                port = self._get_available_port(limits, excluded=tried_ports)
                                if port is None:
                                    raise RuntimeError('No available ports in range')
                                reserved.port = reserved.host_port = port
                            run_options['ports'] = {target_port: (current_app.config['CHALLENGE_BIND_ADDRESS'], port)}

                with self.admission():
                    instance = db.session.get(ContainerInstance, instance.id, populate_existing=True)
                    if instance.status != 'starting':
                        raise RuntimeError('Instance was cancelled during startup')
                    # Update instance with actual container ID and running status
                    instance.container_id = container.id
                    instance.status = 'running'
                    instance.docker_info = {
                        'short_id': container.short_id,
                        'name': container.name,
                        'image': challenge.docker_image
                    }
                
                    # Debug logging for expiry time
                    current_app.logger.debug(
                        f"Container started: {container.short_id} expires_at={instance.expires_at} "
                        f"expires_at_ms={int(instance.expires_at.timestamp() * 1000)}"
                    )
                
                
                    instance.started_at = datetime.utcnow()
                    instance.expires_at = instance.started_at + timedelta(minutes=settings.container_lifetime_minutes)
                # Log success event
                self._log_event(instance.id, 'running', f'Container started on port {port}', event_type='start')
                
                # Inject dynamic flag if container exposes /flag.txt or challenge expects a flag file
                try:
                    # Determine path to write flag. ONLY inject if challenge explicitly configured a docker_flag_path.
                    docker_flag_path = getattr(challenge, 'docker_flag_path', None)
                    if challenge.docker_enabled and docker_flag_path and dynamic_flag:
                        # Attempt to write flag into the container at the configured path
                        injected = self._inject_flag_into_container(container, dynamic_flag, path=docker_flag_path)
                        if injected:
                            current_app.logger.info(f"Injected dynamic flag into container {container.short_id} at {docker_flag_path}")
                        else:
                            current_app.logger.warning(f"Failed to inject dynamic flag into container {container.short_id} at {docker_flag_path}")
                    else:
                        # No explicit path configured; do not generate or write a default /flag.txt to avoid overwriting
                        # non-dynamic challenge data. Log at debug level for visibility.
                        current_app.logger.debug(
                            f"Skipping dynamic flag generation/injection for container {container.short_id}: no docker_flag_path configured on challenge {challenge.id}"
                        )
                except Exception as inject_err:
                    current_app.logger.warning(f"Failed to inject dynamic flag into container: {inject_err}")

                # Set rate limit in Redis
                self._set_rate_limit(user_id, challenge_id)
                
                # Store container session in Redis
                cache_service.set(
                    f"container_session:{session_id}",
                    {
                        'container_id': container.id,
                        'user_id': user_id,
                        'challenge_id': challenge_id,
                        'expires_at': instance.expires_at.isoformat()
                    },
                    ttl=settings.container_lifetime_minutes * 60
                )
                
                # Build connection info
                connection_info = self._build_connection_info(
                    challenge, 
                    instance.host_ip, 
                    port
                )
                
                current_app.logger.info(
                    f"Container started: {container.short_id} for user {user_id} "
                    f"challenge {challenge_id} on port {port}"
                )
                
                return {
                    'success': True,
                    'status': 'running',
                    'container': {
                        **instance.to_dict(),
                        'connection_info': connection_info
                    }
                }
                
            except Exception:
                if launch_attempted:
                    try:
                        # Docker can create the container and then fail to start it.
                        if container is None:
                            container = self.docker_client.containers.get(container_name)
                        container.remove(force=True)
                    except docker.errors.NotFound:
                        pass
                    except Exception:
                        unremoved_container_name = container_name
                        current_app.logger.exception(f'Failed to remove container {container_name} after launch failure')
                try:
                    cache_service.delete(f'container_session:{session_id}')
                except Exception:
                    current_app.logger.exception('Failed to clear the container session after launch failure')
                raise
        
        except Exception as e:
            current_app.logger.error(f"Container start error: {e}", exc_info=True)
            db.session.rollback()
            if session_id is not None:
                try:
                    instance = ContainerInstance.query.filter_by(session_id=session_id).one_or_none()
                    if instance is not None:
                        instance.status = 'stopping' if unremoved_container_name else 'error'
                        instance.error_message = str(e)
                        if unremoved_container_name is not None and instance.container_id == f'starting_{session_id}':
                            instance.container_id = unremoved_container_name
                        db.session.commit()
                        self._log_event(instance.id, 'error', instance.error_message, event_type='error')
                except Exception:
                    db.session.rollback()
                    current_app.logger.exception(f'Failed to record launch failure for instance {session_id}')
            return {
                'success': False,
                'error': 'Could not start the challenge instance. Please try again or contact an administrator.'
            }
    
    def stop_container(self, challenge_id, user_id, force=False):
        """Stop a running container"""
        self._ensure_docker_client()
        
        try:
            instance = ContainerInstance.query.filter_by(
                challenge_id=challenge_id,
                user_id=user_id,
            ).filter(ContainerInstance.status.in_(['starting', 'running', 'stopping'])).first()
            
            if not instance:
                return {'success': False, 'error': 'No running container found'}
            
            # Check cooldown (unless force)
            if not force and instance.last_revert_time:
                settings = DockerSettings.get_config()
                cooldown_end = instance.last_revert_time + timedelta(
                    minutes=settings.revert_cooldown_minutes
                )
                if datetime.utcnow() < cooldown_end:
                    remaining = (cooldown_end - datetime.utcnow()).total_seconds()
                    return {
                        'success': False,
                        'error': f'Please wait {int(remaining)} seconds before stopping',
                        'remaining_seconds': int(remaining)
                    }
            
            if not self.retire_instance(instance.id, instance.status, 'Container stopped by user'):
                return {'success': False, 'error': 'Could not remove the instance. Cleanup will retry.'}
            return {'success': True, 'message': 'Container stopped successfully'}

        except Exception as e:
            current_app.logger.error(f"Stop container error: {e}", exc_info=True)
            return {'success': False, 'error': str(e)}
    
    def revert_container(self, challenge_id, user_id, ip_address):
        """Revert (restart) a container"""
        self._ensure_docker_client()
        if not self.docker_client:
            return {'success': False, 'error': 'Docker is unavailable. Please contact an administrator.'}

        try:
            instance = ContainerInstance.query.filter_by(
                challenge_id=challenge_id, user_id=user_id, status='running'
            ).first()
            if instance is not None:
                instance = db.session.get(ContainerInstance, instance.id, with_for_update=True, populate_existing=True)
            if instance is None or instance.status != 'running':
                return {'success': False, 'error': 'No running container found'}

            if instance.last_revert_time:
                settings = DockerSettings.get_config()
                cooldown_end = instance.last_revert_time + timedelta(minutes=settings.revert_cooldown_minutes)
                remaining = ceil((cooldown_end - datetime.utcnow()).total_seconds())
                if remaining > 0:
                    return {
                        'success': False,
                        'error': f'Please wait {remaining} seconds before reverting',
                        'status': 'cooldown',
                        'remaining_seconds': remaining,
                    }

            # Confirm removal before stop_container releases the slot and clears cached state.
            try:
                self.docker_client.containers.get(instance.container_id).remove(force=True)
            except docker.errors.NotFound:
                pass

            stop_result = self.stop_container(challenge_id, user_id, force=True)
            if not stop_result['success']:
                db.session.rollback()
                return {'success': False, 'error': 'Could not stop the current instance. Please try again.'}

            last_revert_time = datetime.utcnow()
            instance.last_revert_time = last_revert_time
            db.session.commit()

            return self.start_container(challenge_id, user_id, ip_address, last_revert_time=last_revert_time)

        except Exception:
            db.session.rollback()
            current_app.logger.exception('Could not revert the challenge instance')
            return {'success': False, 'error': 'Could not revert the challenge instance. Please try again.'}
    
    def get_container_status(self, challenge_id, user_id):
        """Get status of user's container for a challenge"""
        self._ensure_docker_client()
        
        instance = ContainerInstance.query.filter_by(
            challenge_id=challenge_id,
            user_id=user_id
        ).filter(
            ContainerInstance.status.in_(['starting', 'running'])
        ).first()
        
        if not instance:
            return {'success': True, 'status': 'none', 'container': None}
        
        # DON'T check expiry here - let the reconciliation task handle cleanup
        # This prevents timezone issues between server/client
        # The client-side countdown will show expiry status
        
        # Debug logging
        current_app.logger.debug(
            f"Container status: {instance.container_name} expires_at_ms={instance.to_dict().get('expires_at_ms')}"
        )
        
        # Build connection info
        challenge = Challenge.query.get(challenge_id)
        connection_info = self._build_connection_info(
            challenge,
            instance.host_ip,
            instance.host_port
        )
        
        return {
            'success': True,
            'status': instance.status,
            'container': {
                **instance.to_dict(),
                'connection_info': connection_info
            }
        }
    
    def cleanup_expired_containers(self):
        """Clean up expired containers (called by scheduler)"""
        self._ensure_docker_client()
        settings = DockerSettings.get_config()
        if not settings.auto_cleanup_expired:
            return
        rows = [(row.id, row.status) for row in ContainerInstance.query.filter(
            ContainerInstance.status.in_(['starting', 'running', 'stopping']),
            ContainerInstance.expires_at <= datetime.utcnow()).all()]
        for row_id, status in rows:
            self.retire_instance(row_id, status, 'Container expired', force_remove=True)

    def _get_docker_host(self):
        """Get Docker host IP"""
        settings = DockerSettings.get_config()
        
        if settings.hostname:
            # Extract hostname from tcp://host:port
            host = settings.hostname.replace('tcp://', '').replace('https://', '').split(':')[0]
            return host

        if current_app.config.get('CHALLENGE_HOST'):
            return current_app.config['CHALLENGE_HOST']

        if has_request_context():
            # If in a request context, use the host the client used to access us
            return request.host.split(':')[0]
        
        # Use local hostname (often an internal container ID if running in docker)
        import socket
        return socket.gethostname()
    
    def _get_available_port(self, settings, excluded=()):
        """Get an available port in the configured range"""
        # TOCTOU FIX: Lock running instances while reading used ports to prevent
        # two concurrent calls from picking the same port.
        used_ports = set(excluded)
        instances = ContainerInstance.query.filter_by(status='running').with_for_update().all()
        # Also include 'starting' instances to avoid conflicts with containers being provisioned
        starting_instances = ContainerInstance.query.filter(ContainerInstance.status.in_(['starting', 'stopping'])).with_for_update().all()
        for instance in instances + starting_instances:
            if instance.host_port:
                used_ports.add(instance.host_port)
        
        available_ports = [
            port for port in range(settings.port_range_start, settings.port_range_end + 1)
            if port not in used_ports
        ]
        return random.choice(available_ports) if available_ports else None

    def _generate_dynamic_flag(self, challenge, user_id):
        """Generate a deterministic HMAC flag for the participant's container."""
        try:
            flag = generate_hmac_flag(challenge.id, None, user_id, dynamic_flag_prefix(challenge))
            cache_key = f"dynamic_flag_mapping:{challenge.id}:user_{user_id}"
            cache_service.set(cache_key, flag, ttl=86400)

            return flag
        except Exception as e:
            current_app.logger.error(f"Failed to generate HMAC flag: {e}")
            return None
    
    def _inject_flag_into_container(self, container, flag_value, path='/flag.txt'):
        """Write a small file into the running container at `path` containing the flag_value using put_archive.

        This creates a tar archive in memory with the file and uses the Docker API to place it in the container.
        """
        try:
            import io, tarfile
            data = flag_value.encode('utf-8')
            tarstream = io.BytesIO()

            # Ensure parent directory exists inside the container so tar extraction can place the file
            parent_dir = '/' + '/'.join(path.lstrip('/').split('/')[:-1]) if '/' in path.lstrip('/') else '/'
            try:
                if parent_dir and parent_dir != '/':
                    # Use root to ensure permissions for creating dirs
                    container.exec_run(['mkdir', '-p', parent_dir], user='0')
            except Exception:
                # Non-fatal: continue, extraction may still create parent dirs
                pass

            with tarfile.open(fileobj=tarstream, mode='w') as tar:
                tarinfo = tarfile.TarInfo(name=path.lstrip('/'))
                tarinfo.size = len(data)
                # Use a permissive mode so non-root processes inside container can modify the file (rw-rw-rw-)
                tarinfo.mode = 0o666
                tarinfo.mtime = int(datetime.utcnow().timestamp())
                tar.addfile(tarinfo, io.BytesIO(data))

            tarstream.seek(0)
            # Put archive at root so path is resolved
            container.put_archive('/', tarstream)

            # Ensure file permissions are set correctly inside the container
            try:
                container.exec_run(['chmod', '666', path], user='0')
            except Exception:
                # If chmod fails, ignore â€” best effort
                pass

            return True
        except Exception as e:
            current_app.logger.warning(f"Failed to write flag to container: {e}")
            return False
    
    def _build_connection_info(self, challenge, host_ip, port):
        """Build connection info string with replacements"""
        if not challenge.docker_connection_info:
            return f"http://{host_ip}:{port}"
        
        # Replace placeholders
        info = challenge.docker_connection_info
        info = info.replace('{host}', host_ip)
        info = info.replace('{port}', str(port))
        
        return info
    
    def _set_rate_limit(self, user_id, challenge_id):
        """Set rate limit for container starts"""
        key = f"container_rate_limit:{user_id}:{challenge_id}"
        cache_service.set(key, 1, ttl=300)  # 5 minute cooldown
    
    def _log_event(self, instance_id, status, message, event_type='lifecycle', challenge_id=None, user_id=None, ip_address=None, container_id=None):
        """Log container event"""
        try:
            # Get instance to extract challenge_id and user_id if not provided
            if not challenge_id or not user_id:
                instance = ContainerInstance.query.get(instance_id)
                if instance:
                    challenge_id = challenge_id or instance.challenge_id
                    user_id = user_id or instance.user_id
                    container_id = container_id or instance.container_id
            
            event = ContainerEvent(
                container_instance_id=instance_id,
                challenge_id=challenge_id,
                user_id=user_id,
                event_type=event_type,
                status=status,
                message=message,
                ip_address=ip_address,
                container_id=container_id,
                timestamp=datetime.utcnow()
            )
            db.session.add(event)
            db.session.commit()
        except Exception as e:
            current_app.logger.error(f"Failed to log container event: {e}")
            # Don't let logging errors break the main flow
            db.session.rollback()
    
    def list_available_images(self, include_disallowed=False):
        """List available Docker images"""
        self._ensure_docker_client()
        
        if not self.docker_client:
            return {'success': False, 'error': 'Docker not configured'}
        
        try:
            settings = DockerSettings.get_config()
            images = self.docker_client.images.list()
            
            allowed_repos = settings.get_allowed_repositories_list()
            
            result = []
            for image in images:
                for tag in image.tags:
                    # Check if allowed
                    if not include_disallowed and allowed_repos and not any(tag.startswith(repo) for repo in allowed_repos):
                        continue
                    
                    result.append({
                        'tag': tag,
                        'id': image.short_id,
                        'size': image.attrs.get('Size', 0),
                        'created': image.attrs.get('Created', '')
                    })
            
            return {'success': True, 'images': result}
        
        except Exception as e:
            current_app.logger.error(f"Failed to list images: {e}")
            return {'success': False, 'error': str(e)}


# Global instance
container_orchestrator = ContainerOrchestrator()
