"""Comunicación de cobranza: estado de cuenta y recordatorios por WhatsApp y correo."""
from html import escape
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import hoy_local
from ..models import Cargo, Edificio, Residente, Unidad
from ..operations_models import Notificacion
from . import email, whatsapp
from .resultado import ENCOLADO, ERROR, NO_CONFIGURADO, ResultadoEnvio


def morosos(db: Session, edificio_id: str) -> list[dict]:
    hoy = hoy_local()
    filas = db.execute(
        select(Unidad.id, Unidad.numero, Unidad.codigo_cobro, func.sum(Cargo.saldo),
               func.min(Cargo.vencimiento), func.sum(Cargo.saldo).filter(Cargo.vencimiento < hoy))
        .join(Cargo, Cargo.unidad_id == Unidad.id)
        .where(Unidad.edificio_id == edificio_id, Cargo.edificio_id == edificio_id, Cargo.saldo > 0)
        .group_by(Unidad.id)).all()
    return [{"unidad_id": f[0], "numero": f[1], "codigo_cobro": f[2], "deuda": float(f[3]),
             "mas_antiguo": f[4].isoformat() if f[4] else None, "vencido": float(f[5] or 0),
             "dias_atraso": max(0, (hoy - f[4]).days) if f[4] else 0} for f in filas]


def texto_recordatorio(nombre: str, numero: str, deuda: float, codigo: str, extra: str = "") -> str:
    saludo = (nombre.split() or ["residente"])[0]
    t = (f"Hola {saludo}, el depto {numero} registra un saldo de ${deuda:,.0f} en gastos comunes. "
         f"Para pagar por transferencia indique el código {codigo}.")
    return f"{t} {extra}".strip()


def enviar_recordatorios(db: Session, ed: Edificio, unidad_ids: list[int] | None,
                         canales: list[str], extra: str = "") -> dict:
    """Avisa a cada residente con saldo y persiste correos en el outbox transaccional."""
    from collections import defaultdict
    from .. import tasks
    detalle, unidades, sin_contacto = [], 0, []
    contadores = {"whatsapp": 0, "email": 0}
    nuevas_outbox: list[Notificacion] = []
    filtro_uids = set(unidad_ids) if unidad_ids is not None else None
    morosos_lista = [m for m in morosos(db, ed.id) if filtro_uids is None or m["unidad_id"] in filtro_uids]
    uids_target = [m["unidad_id"] for m in morosos_lista]
    res_por_unidad: dict[int, list[Residente]] = defaultdict(list)
    if uids_target:
        for r in db.scalars(select(Residente).where(
            Residente.edificio_id == ed.id, Residente.unidad_id.in_(uids_target), Residente.activo.is_(True)
        )):
            res_por_unidad[r.unidad_id].append(r)
    asunto_correo = f"Saldo pendiente — {ed.nombre}"[:160]
    for m in morosos_lista:
        unidades += 1
        alguno_ok = False
        for r in res_por_unidad.get(m["unidad_id"], ()):
            msg = texto_recordatorio(r.nombre, m["numero"], m["deuda"], m["codigo_cobro"], extra)
            if "whatsapp" in canales:
                res = whatsapp.enviar(r.telefono, msg)
                detalle.append({"unidad": m["numero"], "residente": r.nombre, **res.a_dict()})
                alguno_ok |= res.exitoso
                contadores["whatsapp"] += res.exitoso
            if "email" in canales:
                if not email.configurado():
                    res = ResultadoEnvio(email.CANAL, NO_CONFIGURADO, email.motivo_no_configurado())
                elif not r.email:
                    res = ResultadoEnvio(email.CANAL, NO_CONFIGURADO, "El residente no tiene correo registrado")
                else:
                    html = email.render(
                        email.PLANTILLA_CIRCULAR,
                        edificio=ed.nombre,
                        asunto="Saldo pendiente",
                        nombre=r.nombre,
                        cuerpo=escape(msg),
                    )
                    nuevas_outbox.append(Notificacion(
                        edificio_id=ed.id,
                        residente_id=r.id,
                        clave=f"cobranza:{ed.id}:{r.id}:{uuid4().hex[:8]}",
                        canal="email",
                        titulo=asunto_correo,
                        texto=html,
                        estado="pendiente",
                    ))
                    res = ResultadoEnvio(email.CANAL, ENCOLADO)
                detalle.append({"unidad": m["numero"], "residente": r.nombre, **res.a_dict()})
                alguno_ok |= res.exitoso
                contadores["email"] += res.exitoso
        if not alguno_ok:
            sin_contacto.append(m["numero"])
    if nuevas_outbox:
        db.add_all(nuevas_outbox)
        db.commit()
        tasks.disparar_outbox()
    return {"unidades": unidades, "whatsapp": contadores["whatsapp"], "email": contadores["email"],
            "sin_contacto": sin_contacto, "detalle": detalle,
            "no_enviados": sum(1 for d in detalle if d["estado"] in (NO_CONFIGURADO, ERROR))}
