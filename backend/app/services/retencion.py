"""Retención de datos personales: borra o anonimiza lo que ya cumplió su plazo.

Plazos en config (``retencion_*_dias``). Qué se conserva y por qué: docs/PRIVACIDAD.md.
No toca residentes, vehículos, tags, cargos ni pagos: esos tienen otras reglas (contrato y contabilidad).
"""
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..config import ahora_local, settings, utcnow
from ..models import AccesoLog, ConversacionWA, Evento, IntentoLogin, LecturaPendiente, MensajeWA, Visita


def purgar(db: Session) -> dict:
    ahora = utcnow()
    res = {"accesos": 0, "eventos": 0, "intentos_login": 0, "lecturas_pendientes": 0, "visitas_anonimizadas": 0}
    if settings.retencion_accesos_dias > 0:
        res["accesos"] = db.execute(delete(AccesoLog).where(
            AccesoLog.creado < ahora - timedelta(days=settings.retencion_accesos_dias))).rowcount
    if settings.retencion_eventos_dias > 0:
        res["eventos"] = db.execute(delete(Evento).where(
            Evento.creado < ahora - timedelta(days=settings.retencion_eventos_dias))).rowcount
    if settings.retencion_intentos_login_dias > 0:
        res["intentos_login"] = db.execute(delete(IntentoLogin).where(
            IntentoLogin.creado < ahora - timedelta(days=settings.retencion_intentos_login_dias))).rowcount
    res["lecturas_pendientes"] = db.execute(delete(LecturaPendiente).where(
        LecturaPendiente.creado < ahora - timedelta(days=1))).rowcount  # nunca sirven pasada la ventana
    # Estado técnico de WhatsApp: los ids de mensajes sólo sirven para frenar reintentos del webhook.
    res["mensajes_wa"] = db.execute(delete(MensajeWA).where(MensajeWA.creado < ahora - timedelta(days=7))).rowcount
    res["conversaciones_wa"] = db.execute(delete(ConversacionWA).where(
        ConversacionWA.actualizado < ahora - timedelta(days=1))).rowcount
    if settings.retencion_visitas_dias > 0:
        # La visita se conserva sin datos personales: sirve para estadísticas de uso de cupos.
        res["visitas_anonimizadas"] = db.execute(update(Visita).where(
            Visita.hasta < ahora_local() - timedelta(days=settings.retencion_visitas_dias),
            Visita.nombre_visita != "[eliminado]").values(nombre_visita="[eliminado]", patente="")).rowcount
    db.flush()
    from ..memory_models import AuditoriaConsultaIA, MensajeMemoria, SesionMemoria
    from ..operations_models import (AdjuntoOperacion, ComandoAcceso, ErrorLog, Notificacion,
                                     RegistroPorteria, TokenRecuperacion)
    res["tokens_recuperacion"] = db.execute(delete(TokenRecuperacion).where(
        TokenRecuperacion.expira < ahora - timedelta(days=1))).rowcount
    res["comandos_expirados"] = db.execute(delete(ComandoAcceso).where(
        ComandoAcceso.expira < ahora - timedelta(days=30))).rowcount
    if settings.retencion_eventos_dias > 0:
        limite_ev = ahora - timedelta(days=settings.retencion_eventos_dias)
        res["notificaciones"] = db.execute(delete(Notificacion).where(
            Notificacion.creado < limite_ev)).rowcount
        res["errores_log"] = db.execute(delete(ErrorLog).where(
            ErrorLog.creado < limite_ev)).rowcount
        res["auditoria_ia"] = db.execute(delete(AuditoriaConsultaIA).where(
            AuditoriaConsultaIA.creado < limite_ev)).rowcount
        ses_ids = list(db.scalars(select(SesionMemoria.id).where(SesionMemoria.actualizado < limite_ev)))
        if ses_ids:
            res["mensajes_memoria"] = db.execute(delete(MensajeMemoria).where(
                MensajeMemoria.sesion_id.in_(ses_ids))).rowcount
            res["sesiones_memoria"] = db.execute(delete(SesionMemoria).where(
                SesionMemoria.id.in_(ses_ids))).rowcount
    if settings.retencion_visitas_dias > 0:
        limite_vis = ahora - timedelta(days=settings.retencion_visitas_dias)
        res["porteria_anonimizados"] = db.execute(update(RegistroPorteria).where(
            RegistroPorteria.entrada < limite_vis, RegistroPorteria.nombre != "[eliminado]",
        ).values(nombre="[eliminado]", rut="", empresa="")).rowcount
        res["adjuntos_porteria"] = db.execute(delete(AdjuntoOperacion).where(
            AdjuntoOperacion.entidad.in_(["porteria_visita", "porteria_encomienda"]),
            AdjuntoOperacion.creado < limite_vis,
        )).rowcount
    return res
