from __future__ import annotations

from celery import Celery

from ..core.config import BROKER_URL, RESULT_BACKEND


celery_app = Celery("requirement_studio", broker=BROKER_URL, backend=RESULT_BACKEND)
celery_app.conf.task_track_started = True
celery_app.conf.result_expires = 3600
celery_app.conf.imports = ("src.worker.tasks",)
