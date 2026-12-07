"""Tareas asíncronas Celery (broker Redis). Con CELERY_EAGER=true corren en proceso (dev/tests)."""
import logging
import os

from celery import Celery

from .config import settings
from .db import SessionLocal
from .models import Cargo, Edificio, Residente, Unidad
from .services import access, email
from .services.resultado import ERROR

log = logging.getLogger(__name__)

celery = Celery("edificios", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.task_always_eager = settings.celery_eager
celery.conf.task_soft_time_limit = 120
celery.conf.task_time_limit = 180
celery.conf.task_ignore_result = os.getenv("CELERY_IGNORE_RESULT", "true").lower() != "false"
celery.conf.task_acks_late = True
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
    """Encola un correo por residente con su cargo del periodo."""
    from sqlalchemy import func, select
    pendientes = []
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
        asunto = f"Gastos comunes {periodo} — {ed.nombre}"
        rows = db.execute(
            select(Unidad.id, Unidad.numero, Unidad.codigo_cobro, Residente.nombre, Residente.email)
            .join(Residente, Residente.unidad_id == Unidad.id)
            .where(
                Unidad.edificio_id == edificio_id,
                Residente.edificio_id == edificio_id,
                Residente.email != "",
                Residente.activo.is_(True),
            )
        ).all()
        for uid, numero, codigo_cobro, nom_res, mail_res in rows:
            if uid not in totales:
                continue
            monto, venc = totales[uid]
            html = email.render(email.PLANTILLA_GASTO_COMUN, edificio=ed.nombre, periodo=periodo,
                                nombre=nom_res, unidad=numero, monto=f"${float(monto):,.0f}",
                                vencimiento=venc or "Sin fecha", codigo_cobro=codigo_cobro)
            pendientes.append((mail_res, asunto, html))
    for mail_res, asunto, html in pendientes:
        enviar_email.delay(mail_res, asunto, html)
    return len(pendientes)


@celery.task(name="app.tasks.enviar_circular")
def enviar_circular(edificio_id: str, asunto: str, cuerpo_html: str) -> int:
    from sqlalchemy import select
    pendientes = []
    with SessionLocal() as db:
        ed = db.get(Edificio, edificio_id)
        if not ed or not ed.activo:
            return 0
        for r in db.scalars(select(Residente).where(Residente.edificio_id == edificio_id,
                                                    Residente.email != "", Residente.activo.is_(True))):
            html = email.render(email.PLANTILLA_CIRCULAR, edificio=ed.nombre, asunto=asunto,
                                nombre=r.nombre, cuerpo=cuerpo_html)
            pendientes.append((r.email, asunto, html))
    for mail_res, asu, html in pendientes:
        enviar_email.delay(mail_res, asu, html)
    return len(pendientes)


@celery.task(name="app.tasks.purgar_datos")
def purgar_datos() -> dict:
    from .services import retencion
    with SessionLocal() as db:
        res = retencion.purgar(db)
        db.commit()
        return res
