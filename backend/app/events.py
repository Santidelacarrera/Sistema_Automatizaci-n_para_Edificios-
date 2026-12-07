"""Bus de eventos: persiste el evento y despacha handlers (Celery/Redis en producción)."""
from collections import defaultdict
from typing import Callable

from sqlalchemy import event
from sqlalchemy.orm import Session

from .models import Evento
from .services.realtime import realtime_manager

_handlers: dict[str, list[Callable]] = defaultdict(list)


@event.listens_for(Session, "after_commit")
def _despachar_ws_post_commit(session: Session) -> None:
    pendientes = session.info.pop("pending_ws_events", None) or []
    for eid, payload in pendientes:
        realtime_manager.emitir_desde_sync(eid, payload)


@event.listens_for(Session, "after_rollback")
def _descartar_ws_rollback(session: Session) -> None:
    session.info.pop("pending_ws_events", None)


def on(tipo: str):
    def deco(fn):
        _handlers[tipo].append(fn)
        return fn
    return deco


def publish(db: Session, edificio_id: str, tipo: str, payload: dict) -> None:
    db.add(Evento(edificio_id=edificio_id, tipo=tipo, payload=payload))
    db.flush()
    for h in _handlers.get(tipo, []):
        h(db, edificio_id, payload)
    db.info.setdefault("pending_ws_events", []).append(
        (edificio_id, {"tipo": tipo, "edificio_id": edificio_id, "payload": payload})
    )
