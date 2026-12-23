# Gunicorn configuration file
import multiprocessing
import os

# Server socket
bind = "0.0.0.0:8000"
backlog = 2048

# Worker processes 
workers = int(os.getenv('WORKERS', '1'))
# Socket.IO needs the gevent-websocket worker for websocket upgrades. It also needs a single
# worker process (WORKERS=1) because sessions are held in process memory.
worker_class = 'geventwebsocket.gunicorn.workers.GeventWebSocketWorker'

def post_worker_init(worker):
    from app import app
    from services.login_policy_monitor import start
    start(app)
worker_connections = 2000  
timeout = 300 
keepalive = 10  
# Never recycle the worker: with WORKERS=1, a restart drops every Socket.IO
# connection and the in-memory rate-limit counters, with a gap in service.
max_requests = 0
max_requests_jitter = 0

# Logging
accesslog = os.getenv('ACCESS_LOG', '-')
errorlog = os.getenv('ERROR_LOG', '-')
loglevel = 'info'
access_log_format = '%(h)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s'

proc_name = 'ctf_platform'

# Server mechanics
daemon = False
pidfile = None
# Files the app creates (uploads, backups, logs) are not world-readable or writable.
umask = 0o027
user = None
group = None
tmp_upload_dir = None

# SSL (if needed)
# keyfile = None
# certfile = None

# Performance
preload_app = True

graceful_timeout = 30

def worker_int(worker):
    """Called when a worker receives SIGINT or SIGQUIT"""
    print(f"Worker {worker.pid} received interrupt signal")

def worker_abort(worker):
    """Called when a worker times out"""
    print(f"Worker {worker.pid} timed out and is being killed")
    import traceback
    import sys
    traceback.print_stack(file=sys.stderr)

def on_starting(server):
    """Called just before the master process is initialized."""
    print("Starting CTF Platform server...")

def on_reload(server):
    """Called to recycle workers during a reload."""
    print("Reloading CTF Platform server...")

def when_ready(server):
    """Called just after the server is started."""
    print(f"CTF Platform is ready. Listening on {bind}")

def on_exit(server):
    """Called just before exiting."""
    print("CTF Platform server shutting down...")
