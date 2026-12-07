"""Derechos de los titulares (acceso y supresión) sobre los datos de un residente.

Esto implementa la mecánica; los plazos y excepciones legales (p. ej. conservar registros
contables) los define la administración con su abogado. Ver docs/PRIVACIDAD.md.
"""
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import AvisoPago, Cargo, ConversacionWA, Residente, Tag, Vehiculo
from ..operations_models import Incidencia, Notificacion, RespuestaEncuesta, SuscripcionPush, VisitaRecurrente
from ..validacion import rut_formato


def exportar(db: Session, r: Residente) -> dict:
    """Copia legible de lo que el sistema guarda de la persona y de su departamento."""
    from ..memory_models import MemoriaEpisodica
    eid = r.edificio_id
    tags = db.scalars(select(Tag).where(Tag.edificio_id == eid, Tag.residente_id == r.id)).all()
    vehiculos = db.scalars(select(Vehiculo).where(
        Vehiculo.edificio_id == eid, Vehiculo.unidad_id == r.unidad_id, Vehiculo.activo.is_(True)
    )).all()
    cargos = db.scalars(select(Cargo).where(Cargo.edificio_id == eid, Cargo.unidad_id == r.unidad_id).order_by(Cargo.periodo)).all()
    avisos = db.scalars(select(AvisoPago).where(AvisoPago.edificio_id == eid, AvisoPago.unidad_id == r.unidad_id).order_by(AvisoPago.id.desc())).all()
    recurrentes = db.scalars(select(VisitaRecurrente).where(VisitaRecurrente.edificio_id == eid, VisitaRecurrente.unidad_id == r.unidad_id)).all()
    encuestas = db.scalars(select(RespuestaEncuesta).where(RespuestaEncuesta.edificio_id == eid, RespuestaEncuesta.residente_id == r.id)).all()
    memorias = db.scalars(select(MemoriaEpisodica).where(MemoriaEpisodica.edificio_id == eid, MemoriaEpisodica.residente_id == r.id)).all()
    return {
        "residente": {"nombre": r.nombre, "rut": rut_formato(r.rut), "email": r.email, "telefono": r.telefono,
                      "rol": r.rol.value, "activo": r.activo, "unidad": r.unidad.numero},
        "tags": [{"codigo": t.uid, "tipo": t.tipo.value, "estado": str(t.estado.value if hasattr(t.estado, "value") else t.estado)} for t in tags],
        "vehiculos_de_la_unidad": [{"patente": v.patente, "descripcion": v.descripcion} for v in vehiculos],
        "cargos_de_la_unidad": [{"periodo": c.periodo, "concepto": c.concepto, "monto": float(c.monto),
                                 "saldo": float(c.saldo)} for c in cargos],
        "avisos_pago": [{"id": a.id, "monto": float(a.monto), "banco": a.banco, "estado": a.estado} for a in avisos],
        "visitas_recurrentes": [{"id": vr.id, "nombre_visita": vr.nombre_visita, "patente": vr.patente,
                                 "activa": vr.activa} for vr in recurrentes],
        "incidencias_reportadas": [{"id": i.id, "titulo": i.titulo, "estado": i.estado}
                                   for i in db.scalars(select(Incidencia).where(Incidencia.edificio_id == eid, Incidencia.autor_id == r.id))],
        "notificaciones": [{"id": n.id, "titulo": n.titulo, "canal": n.canal}
                           for n in db.scalars(select(Notificacion).where(Notificacion.edificio_id == eid, Notificacion.residente_id == r.id))],
        "encuestas_respondidas": [{"encuesta_id": e.encuesta_id, "puntaje": e.puntaje} for e in encuestas],
        "memorias_ia": [{"id": m.id, "categoria": m.categoria, "clave_tema": m.clave_tema, "resumen": m.resumen}
                        for m in memorias],
    }


def anonimizar(db: Session, r: Residente) -> None:
    """Borra los datos que identifican a la persona y le quita el acceso.

    Se conservan los cargos y pagos del departamento (obligación contable) y los vehículos, que
    pertenecen a la unidad. Los tags de la persona quedan bloqueados.
    """
    from ..models import EstadoTag
    from ..memory_models import AuditoriaConsultaIA, MemoriaEpisodica, MensajeMemoria, SesionMemoria
    eid = r.edificio_id
    tel_orig = r.telefono or ""
    for t in db.scalars(select(Tag).where(Tag.edificio_id == eid, Tag.residente_id == r.id)):
        t.estado = EstadoTag.bloqueado.value
    r.nombre, r.rut, r.email, r.telefono = "[eliminado]", "", "", ""
    r.password_hash, r.activo = "", False
    r.session_version += 1
    from ..operations_models import ComentarioIncidencia, SegundoFactor, TokenRecuperacion
    from ..commercial_models import MensajeSoporte
    factor = db.get(SegundoFactor, r.id)
    if factor:
        db.delete(factor)
    for n in db.scalars(select(Notificacion).where(Notificacion.edificio_id == eid, Notificacion.residente_id == r.id)):
        n.texto, n.titulo, n.estado = "[eliminado]", "[eliminado]", "cancelado"
    for c in db.scalars(select(ComentarioIncidencia).where(ComentarioIncidencia.edificio_id == eid, ComentarioIncidencia.autor_id == r.id)):
        c.texto = "[eliminado]"
    for m in db.scalars(select(MensajeSoporte).where(MensajeSoporte.edificio_id == eid, MensajeSoporte.autor_id == r.id)):
        m.texto = "[eliminado]"
    for tk in db.scalars(select(TokenRecuperacion).where(TokenRecuperacion.edificio_id == eid, TokenRecuperacion.residente_id == r.id)):
        db.delete(tk)
    db.execute(delete(SuscripcionPush).where(SuscripcionPush.edificio_id == eid, SuscripcionPush.residente_id == r.id))
    for re_enc in db.scalars(select(RespuestaEncuesta).where(RespuestaEncuesta.edificio_id == eid, RespuestaEncuesta.residente_id == r.id)):
        re_enc.comentario = "[eliminado]"
    for mem in db.scalars(select(MemoriaEpisodica).where(MemoriaEpisodica.edificio_id == eid, MemoriaEpisodica.residente_id == r.id)):
        mem.resumen, mem.hechos_clave_json, mem.vigente = "[eliminado]", [], False
    for aud in db.scalars(select(AuditoriaConsultaIA).where(AuditoriaConsultaIA.edificio_id == eid, AuditoriaConsultaIA.residente_id == r.id)):
        aud.pregunta_sanitizada = "[eliminado]"
    sesion_ids = list(db.scalars(select(SesionMemoria.id).where(SesionMemoria.edificio_id == eid, SesionMemoria.residente_id == r.id)))
    if sesion_ids:
        db.execute(delete(MensajeMemoria).where(MensajeMemoria.sesion_id.in_(sesion_ids)))
        db.execute(delete(SesionMemoria).where(SesionMemoria.id.in_(sesion_ids)))
    otros_activos = db.scalar(select(Residente.id).where(
        Residente.edificio_id == eid, Residente.unidad_id == r.unidad_id, Residente.id != r.id, Residente.activo.is_(True)
    ))
    if not otros_activos:
        for vr in db.scalars(select(VisitaRecurrente).where(VisitaRecurrente.edificio_id == eid, VisitaRecurrente.unidad_id == r.unidad_id)):
            vr.nombre_visita, vr.patente, vr.activa = "[eliminado]", "", False
    cola = "".join(ch for ch in tel_orig if ch.isdigit())[-9:]
    if len(cola) == 9:
        db.execute(delete(ConversacionWA).where(ConversacionWA.telefono.like(f"%{cola}")))
