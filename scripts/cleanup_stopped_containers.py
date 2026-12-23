#!/usr/bin/env python3
"""Use the same truthful lifecycle reconciliation as the application's background task."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import app
from services.container_reconciliation import reconcile_containers

if __name__ == '__main__':
    reconcile_containers(app)
    print('Reconciliation completed; check server logs for any retryable Docker failures.')
