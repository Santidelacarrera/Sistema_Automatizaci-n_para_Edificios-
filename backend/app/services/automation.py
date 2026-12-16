"""Automatizaciones acotadas: alertas y tareas; nunca ejecuta pagos ni abre accesos."""
from datetime import timedelta

from sqlalchemy import func, select, update

from ..config import hoy_local, utcnow
from ..models import Cargo, Evento, Residente
from ..operations_models import AutomatizacionConfig, ComandoAcceso, Dispositivo, Documento, Incidencia, PlanMantenimiento, Proveedor
from .notifications import administradores, notificar
from .transactions import bloquear_edificio


def ejecutar(db, edificio_id, hoy=None):
    hoy = hoy or hoy_local()
    ed = bloquear_edificio(db, edificio_id)
    cfg = db.get(AutomatizacionConfig, edificio_id)
    if not ed or not ed.activo or (cfg and not cfg.activa):
        return {"creadas": 0, "alertas": 0, "escaladas": 0, "desactivada": True}
    admins = administradores(db, edificio_id)
    limite = cfg.max_notificaciones if cfg else 100
    creadas, alertas, escaladas = 0, 0, 0
    # Todo destinatario cuenta para el límite lógico; habilita outbox externo cuando los canales están configurados.
    def avisar(destinatarios, titulo, texto, clave, externos=True):
        nonlocal alertas
        for r in destinatarios:
            if alertas >= limite:
                break
            creadas_aviso = notificar(db, edificio_id, [r], titulo, texto, clave, externos=externos)
            if creadas_aviso:
                alertas += 1

    db.execute(update(ComandoAcceso).where(
        ComandoAcceso.edificio_id == edificio_id,
        ComandoAcceso.estado.in_(["pendiente", "entregado"]),
        ComandoAcceso.expira < utcnow(),
    ).values(estado="expirado"))
    for d in db.scalars(select(Dispositivo).where(Dispositivo.edificio_id == edificio_id,
                        Dispositivo.activo.is_(True)).limit(500)):
        if not admins or utcnow() - (d.ultima_comunicacion or d.creado) < timedelta(minutes=5):
            continue
        previa = db.get(Incidencia, d.incidencia_id) if d.incidencia_id else None
        if previa and previa.estado not in ("resuelta", "cerrada"):
            continue
        inc = Incidencia(edificio_id=edificio_id, autor_id=admins[0].id, responsable_id=admins[0].id,
                         titulo=f"Dispositivo desconectado: {d.nombre}", descripcion=f"Sin comunicación del controlador #{d.id} en {d.punto}.",
                         prioridad="alta", estado="asignada", vencimiento=hoy)
        db.add(inc)
        db.flush()
        d.incidencia_id = inc.id
        creadas += 1
        avisar(admins, "Controlador desconectado", d.nombre, f"dispositivo:{d.id}:inc:{inc.id}", externos=False)
        db.add(Evento(edificio_id=edificio_id, tipo="incidencia.dispositivo", payload={"recurso_id": inc.id, "dispositivo_id": d.id}))

    for p in db.scalars(select(PlanMantenimiento).where(PlanMantenimiento.edificio_id == edificio_id,
                        PlanMantenimiento.activo.is_(True), PlanMantenimiento.proxima_fecha <= hoy)
                        .order_by(PlanMantenimiento.proxima_fecha).limit(100)):
        r = db.get(Residente, p.responsable_id)
        if not r or not r.activo or r.edificio_id != edificio_id:
            continue
        inc = Incidencia(edificio_id=edificio_id, autor_id=r.id, responsable_id=r.id,
                         titulo=p.titulo, descripcion="Mantenimiento preventivo programado.",
                         prioridad="alta" if p.proxima_fecha < hoy else "normal", estado="asignada",
                         vencimiento=p.proxima_fecha)
        db.add(inc)
        db.flush()
        p.ultima_incidencia_id = inc.id
        # No generar miles de atrasos: una incidencia agrupa el atraso y la próxima queda en el futuro.
        intervalo = max(1, p.intervalo_dias)
        saltos = (hoy - p.proxima_fecha).days // intervalo + 1
        p.proxima_fecha += timedelta(days=saltos * intervalo)
        avisar([r], "Mantenimiento programado", p.titulo, f"plan:{p.id}:inc:{inc.id}")
        creadas += 1
        db.add(Evento(edificio_id=edificio_id, tipo="incidencia.programada", payload={"recurso_id": inc.id, "plan_id": p.id}))
    for inc in db.scalars(select(Incidencia).where(Incidencia.edificio_id == edificio_id,
                          Incidencia.estado.not_in(["resuelta", "cerrada"]))
                          .order_by(Incidencia.id).limit(500)):
        if inc.prioridad == "critica" or (inc.vencimiento and inc.vencimiento < hoy):
            escalado = False
            if inc.vencimiento and inc.vencimiento < hoy and inc.prioridad == "alta":
                inc.prioridad = "critica"
                inc.version += 1
                inc.actualizado = utcnow()
                escalado = True
                escaladas += 1
            antes = alertas
            avisar(admins, "Incidencia requiere atención", inc.titulo, f"inc:{inc.id}:escalar:{hoy}")
            if escalado or alertas > antes:
                db.add(Evento(edificio_id=edificio_id, tipo="incidencia.escalada",
                              payload={"recurso_id": inc.id, "prioridad": inc.prioridad}))
    dias = cfg.contratos_dias if cfg else 30
    for model, campo, prefijo in ((Proveedor, Proveedor.contrato_hasta, "contrato"), (Documento, Documento.vence, "documento")):
        q_venc = select(model).where(model.edificio_id == edificio_id, campo >= hoy, campo <= hoy + timedelta(days=dias))
        if model is Proveedor:
            q_venc = q_venc.where(Proveedor.activo.is_(True))
        for obj in db.scalars(q_venc.limit(500)):
            titulo = obj.nombre if model is Proveedor else obj.titulo
            avisar(admins, "Vencimiento próximo", titulo, f"{prefijo}:{obj.id}:vence:{hoy}")
    if cfg and cfg.recordatorios_pago:
        prox_filas = db.execute(
            select(Cargo.unidad_id, func.min(Cargo.vencimiento))
            .where(Cargo.edificio_id == edificio_id, Cargo.saldo > 0,
                   Cargo.vencimiento >= hoy, Cargo.vencimiento <= hoy + timedelta(days=3))
            .group_by(Cargo.unidad_id)
        ).all()
        if prox_filas:
            prox_por_unidad = {uid: fv for uid, fv in prox_filas if fv is not None}
            if prox_por_unidad:
                for r in db.scalars(select(Residente).where(Residente.edificio_id == edificio_id,
                                                            Residente.unidad_id.in_(prox_por_unidad.keys()),
                                                            Residente.activo.is_(True))):
                    fv = prox_por_unidad[r.unidad_id]
                    avisar(
                        [r],
                        "Gastos comunes próximos a vencer",
                        f"Tiene gastos comunes con vencimiento el {fv}. Revise el detalle y código de pago en Mi Depto.",
                        f"por_vencer:{r.unidad_id}:{fv}",
                    )
        uids = db.scalars(select(Cargo.unidad_id).where(Cargo.edificio_id == edificio_id,
                          Cargo.saldo > 0, Cargo.vencimiento < hoy).distinct()).all()
        if uids:
            for r in db.scalars(select(Residente).where(Residente.edificio_id == edificio_id,
                                                        Residente.unidad_id.in_(uids),
                                                        Residente.activo.is_(True))):
                avisar([r], "Gastos comunes pendientes", "Tiene cargos vencidos. Consulte su estado de cuenta.",
                       f"deuda:{r.unidad_id}:{hoy}")
    db.add(Evento(edificio_id=edificio_id, tipo="automatizacion.ejecutada", payload={"creadas": creadas, "alertas": alertas, "escaladas": escaladas}))
    db.flush()
    return {"creadas": creadas, "alertas": alertas, "escaladas": escaladas, "desactivada": False}
