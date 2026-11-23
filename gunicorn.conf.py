"""Gunicorn-configuratie.

De app wordt met --preload geladen (minder geheugen). Achtergrondtaken (scheduler) mogen
NIET in het master-proces starten: threads daar zijn onveilig bij het forken. Daarom start
elke worker hem na de fork; de bestandslock zorgt dat er maar één scheduler draait.
"""

import os


def post_fork(server, worker):
    if os.environ.get("SCHEDULER_ENABLED", "").lower() not in {"1", "true", "yes", "on"}:
        return
    from app.services.scheduler import start_scheduler
    from wsgi import app

    if start_scheduler(app) is not None:
        server.log.info("scheduler gestart in worker %s", worker.pid)
