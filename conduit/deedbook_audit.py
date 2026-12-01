"""Intégration deedbook-sdk pour l'application Conduit (RealWorld).

Le SDK est synchrone (httpx.Client). Ce module :
- initialise un AuditClient singleton au démarrage de l'app,
- expose `emit_background` : envoie l'événement dans une BackgroundTask FastAPI
  ou, en mode synchrone, appelle directement emit() (ne lève jamais d'exception).

Toutes les erreurs d'audit sont absorbées : l'app hôte ne plante jamais.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("conduit.deedbook")

_client = None  # AuditClient | None


def get_client():
    """Retourne le singleton AuditClient (None si SDK désactivé/manquant)."""
    return _client


def init_audit_client() -> None:
    """Initialise le client deedbook depuis les variables d'environnement.

    Variables attendues :
      DEEDBOOK_ENGINE_URL  : ex. http://localhost:8000
      DEEDBOOK_API_TOKEN   : jeton dbk_...
      DEEDBOOK_APP_NAME    : nom du projet (défaut: conduit)

    Si l'une manque, le client reste None et toutes les émissions sont no-op.
    """
    global _client
    try:
        from deedbook_sdk import AuditClient

        engine_url = os.environ.get("DEEDBOOK_ENGINE_URL", "").strip()
        api_token = os.environ.get("DEEDBOOK_API_TOKEN", "").strip()
        app_name = os.environ.get("DEEDBOOK_APP_NAME", "conduit")

        if not engine_url or not api_token:
            log.warning(
                "deedbook désactivé : DEEDBOOK_ENGINE_URL ou DEEDBOOK_API_TOKEN manquant"
            )
            return

        _client = AuditClient(
            engine_url=engine_url,
            api_token=api_token,
            app_name=app_name,
            send_timeout=2.0,
        )
        log.info("deedbook AuditClient initialisé : %s (app=%s)", engine_url, app_name)
    except ImportError:
        log.warning("deedbook-sdk non installé : audit désactivé")
    except (OSError, RuntimeError, ValueError) as exc:
        log.warning("deedbook init échoué : %s", exc)


def _safe_emit(event: dict) -> None:
    """Émet et vide le lot sans jamais propager d'exception."""
    client = get_client()
    if client is None:
        return
    try:
        client.emit(event)
        client.flush()
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        log.debug("deedbook emit ignoré : %s", exc)


def emit_background(background_tasks, event: dict) -> None:
    """Ajoute l'émission en BackgroundTask FastAPI (non-bloquant)."""
    if get_client() is None:
        return
    background_tasks.add_task(_safe_emit, event)
