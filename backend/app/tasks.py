"""Tareas asíncronas Celery (broker Redis). Con CELERY_EAGER=true corren en proceso (dev/tests)."""
import hashlib
import logging
import os

from celery import Celery

from .config import settings
from .db import SessionLocal
from .models import Cargo, Edificio, Residente, Unidad
from .operations_models import Notificacion
from .services import access, email
from .services.resultado import ERROR

log = logging.getLogger(__name__)

celery = Celery("edificios", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.task_always_eager = settings.celery_eager
celery.conf.task_soft_time_limit = 120
celery.conf.task_time_limit = 180
celery.conf.task_ignore_result = os.getenv("CELERY_IGNORE_RESULT", "true").lower() != "false"
celery.conf.task_acks_late = True
celery.conf.task_reject_on_worker_lost = True
celery.conf.broker_connection_retry_on_startup = True
celery.conf.worker_prefetch_multiplier = 1
celery.conf.beat_schedule = {
    "entregar-outbox": {"task": "app.tasks.entregar_outbox", "schedule": 30.0},
    "automatizaciones": {"task": "app.tasks.automatizaciones", "schedule": 3600.0},
    "liberar-no-show": {"task": "app.tasks.liberar_no_show", "schedule": 60.0},
    "purgar-datos-vencidos": {"task": "app.tasks.purgar_datos", "schedule": 86400.0},  # una vez al día
}


@celery.task(name="app.tasks.entregar_outbox")
def entregar_outbox():
    from .services.notifications import procesar_desacoplado
    return procesar_desacoplado(SessionLocal)


def disparar_outbox() -> None:
    """Despacha entrega inmediata del outbox sin fallar el request si el broker Redis está temporalmente caído (beat reintenta en <=30s)."""
    try:
        entregar_outbox.delay()
    except Exception:
        log.warning("No se pudo despachar entregar_outbox de inmediato; beat procesará el outbox pendiente", exc_info=True)


@celery.task(name="app.tasks.automatizaciones")
def automatizaciones():
    from sqlalchemy import select
    from .services.automation import ejecutar
    from .services.cache import cache_invalidate
    with SessionLocal() as db:
        ids = db.scalars(select(Edificio.id).where(Edificio.activo.is_(True))).all()
    resultado = {}
    for eid in ids:
        with SessionLocal() as db:
            try:
                res = ejecutar(db, eid)
                resultado[eid] = res
                db.commit()
                if res.get("creadas", 0) > 0 or res.get("escaladas", 0) > 0:
                    cache_invalidate(f"dash:{eid}")
            except Exception:
                db.rollback()
                log.exception("Error ejecutando automatizaciones en %s", eid)
                resultado[eid] = {"error": True}
    return resultado


@celery.task(name="app.tasks.liberar_no_show")
def liberar_no_show() -> int:
    with SessionLocal() as db:
        n = access.liberar_no_show(db)
        db.commit()
        return n


@celery.task(name="app.tasks.enviar_email", bind=True, max_retries=5)
def enviar_email(self, destino: str, asunto: str, html: str) -> dict:
    """Reintenta sólo fallos transitorios (red, 4xx SMTP); los permanentes quedan registrados en el log."""
    res = email.enviar(destino, asunto, html)
    if res.estado == ERROR and res.transitorio:
        raise self.retry(exc=OSError(res.motivo), countdown=min(30 * 2 ** self.request.retries, 900))
    if res.estado == ERROR:
        log.error("Correo a %s no enviado: %s", destino, res.motivo)
    return res.a_dict()


@celery.task(name="app.tasks.enviar_gastos_comunes")
def enviar_gastos_comunes(edificio_id: str, periodo: str) -> int:
    """Persiste en el outbox transaccional los correos de gasto común del periodo y dispara el despacho."""
    from sqlalchemy import func, select
    clave = f"gc:{edificio_id}:{periodo}"
    nuevas: list[Notificacion] = []
    with SessionLocal() as db:
        ed = db.get(Edificio, edificio_id)
        if not ed or not ed.activo:
            return 0
        totales = {
            uid: (monto, venc)
            for uid, monto, venc in db.execute(
                select(Cargo.unidad_id, func.sum(Cargo.monto), func.max(Cargo.vencimiento))
                .where(
                    Cargo.edificio_id == edificio_id,
                    Cargo.periodo == periodo,
                    (Cargo.categoria != "reserva") | (Cargo.saldo > 0),
                )
                .group_by(Cargo.unidad_id)
            ).all()
            if monto
        }
        if not totales:
            return 0
        asunto = f"Gastos comunes {periodo} — {ed.nombre}"[:160]
        rows = db.execute(
            select(Unidad.id, Unidad.numero, Unidad.codigo_cobro, Residente.id, Residente.nombre, Residente.email)
            .join(Residente, Residente.unidad_id == Unidad.id)
            .where(
                Unidad.edificio_id == edificio_id,
                Residente.edificio_id == edificio_id,
                Residente.email != "",
                Residente.activo.is_(True),
            )
        ).all()
        existentes = set(db.scalars(select(Notificacion.residente_id).where(
            Notificacion.edificio_id == edificio_id,
            Notificacion.clave == clave,
            Notificacion.canal == "email",
        )))
        for uid, numero, codigo_cobro, rid, nom_res, mail_res in rows:
            if uid not in totales or rid in existentes or not (mail_res or "").strip():
                continue
            existentes.add(rid)
            monto, venc = totales[uid]
            html = email.render(
                email.PLANTILLA_GASTO_COMUN,
                edificio=ed.nombre,
                periodo=periodo,
                nombre=nom_res,
                unidad=numero,
                monto=f"${float(monto):,.0f}",
                vencimiento=venc or "Sin fecha",
                codigo_cobro=codigo_cobro,
            )
            nuevas.append(Notificacion(
                edificio_id=edificio_id,
                residente_id=rid,
                clave=clave,
                canal="email",
                titulo=asunto,
                texto=html,
                estado="pendiente",
            ))
        if nuevas:
            db.add_all(nuevas)
            db.commit()
    if nuevas and email.configurado():
        entregar_outbox.delay()
    return len(nuevas)


@celery.task(name="app.tasks.enviar_circular")
def enviar_circular(edificio_id: str, asunto: str, cuerpo_html: str) -> int:
    """Persiste la circular en el outbox transaccional de forma idempotente y dispara el despacho."""
    from sqlalchemy import select
    digest = hashlib.sha256(f"{asunto}\n{cuerpo_html}".encode("utf-8")).hexdigest()[:16]
    clave = f"circular:{edificio_id}:{digest}"
    asunto_limpio = str(asunto or "")[:160]
    nuevas: list[Notificacion] = []
    with SessionLocal() as db:
        ed = db.get(Edificio, edificio_id)
        if not ed or not ed.activo:
            return 0
        existentes = set(db.scalars(select(Notificacion.residente_id).where(
            Notificacion.edificio_id == edificio_id,
            Notificacion.clave == clave,
            Notificacion.canal == "email",
        )))
        for r in db.scalars(select(Residente).where(
            Residente.edificio_id == edificio_id,
            Residente.email != "",
            Residente.activo.is_(True),
        )):
            if r.id in existentes or not (r.email or "").strip():
                continue
            existentes.add(r.id)
            html = email.render(
                email.PLANTILLA_CIRCULAR,
                edificio=ed.nombre,
                asunto=asunto_limpio,
                nombre=r.nombre,
                cuerpo=cuerpo_html,
            )
            nuevas.append(Notificacion(
                edificio_id=edificio_id,
                residente_id=r.id,
                clave=clave,
                canal="email",
                titulo=asunto_limpio,
                texto=html,
                estado="pendiente",
            ))
        if nuevas:
            db.add_all(nuevas)
            db.commit()
    if nuevas and email.configurado():
        entregar_outbox.delay()
    return len(nuevas)


@celery.task(name="app.tasks.purgar_datos")
def purgar_datos() -> dict:
    from .services import retencion
    with SessionLocal() as db:
        res = retencion.purgar(db)
        db.commit()
        return res
