"""Initialisation Sentry : erreurs, traces et logs (warning+).

Partagée par l'API (main.py) et l'agent vocal LiveKit (agent.py), distingués par le tag `component`.
Inactif si SENTRY_DSN n'est pas défini (dev local, tests).
"""

import logging
import os

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration


def init_sentry(component: str) -> None:
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        return

    sentry_sdk.init(
        dsn=dsn,
        environment=os.getenv("SENTRY_ENVIRONMENT") or os.getenv("RAILWAY_ENVIRONMENT_NAME") or "development",
        release=os.getenv("SENTRY_RELEASE") or os.getenv("RAILWAY_GIT_COMMIT_SHA"),
        # Échantillonnage des traces (FastAPI, SQLAlchemy, httpx) ; les erreurs restent à 100 %.
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.2")),
        integrations=[LoggingIntegration(level=logging.WARNING, event_level=logging.ERROR)],
    )
    sentry_sdk.set_tag("component", component)
