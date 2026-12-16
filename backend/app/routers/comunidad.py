"""Vida de comunidad: portal "Mi Depto", comunicados, encomiendas, avisos de pago, disponibilidad de
espacios y enlace de WhatsApp para pases de visita.

Lectura para cualquier usuario del edificio (el residente sólo ve su unidad); escritura según rol:
conserjería registra y entrega encomiendas, el administrador publica comunicados y concilia pagos.
"""
from datetime import date, datetime, timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import events, tasks
from ..config import ahora_local, hoy_local, utcnow
from ..db import get_db
from ..models import (AvisoPago, Cargo, Comunicado, Edificio, Encomienda, EspacioComun, EstadoVisita, Pago,
                      Regla, ReservaEspacio, Residente, Rol, Tag, Unidad, Vehiculo, Visita)
from ..schemas import (AvisoPagoIn, ComunicadoIn, ComunicadoPatch, EncomiendaIn, EntregaIn, EspacioPatch,
                       InteresesIn, ResolverAvisoIn)
from ..security import Principal, current_user, require_roles, tenant_of
from ..services import email, finance, notifications, whatsapp
from ..services.cache import cache_get, cache_invalidate, cache_set
from ..services.reconciliation import _aplicar, pago_de_cartola_para, pago_sin_match_para
from ..services.transactions import bloquear_edificio

router = APIRouter(prefix="/edificios/{edificio_id}", tags=["comunidad"])
User = Annotated[Principal, Depends(current_user)]
Staff = Annotated[Principal, Depends(require_roles(Rol.admin, Rol.conserje))]
Admin = Annotated[Principal, Depends(require_roles(Rol.admin))]


def _ed(db: Session, user: Principal, edificio_id: str) -> Edificio:
    tenant_of(user, edificio_id)
    ed = db.get(Edificio, edificio_id)
    if not ed:
        raise HTTPException(404, "Edificio no existe")
    return ed


def _despachar_outbox() -> None:
    """Dispara entrega outbox solo si hay algún canal externo configurado (siempre post-commit)."""
    if email.configurado() or whatsapp.configurado():
        tasks.disparar_outbox()


def _unidad(db: Session, user: Principal, ed: Edificio, unidad_id: int | None) -> Unidad:
    """Residente: sólo su unidad. Admin/conserje/superadmin: cualquiera del edificio."""
    yo = db.get(Residente, user.residente_id)
    if user.rol == Rol.residente:
        if unidad_id not in (None, yo.unidad_id):
            raise HTTPException(403, "Sólo puede operar sobre su unidad")
        unidad_id = yo.unidad_id
    if unidad_id is None:
        unidad_id = yo.unidad_id if yo and yo.edificio_id == ed.id else None
    if unidad_id is None:
        raise HTTPException(422, "unidad_id requerido")
    u = db.get(Unidad, unidad_id)
    if not u or u.edificio_id != ed.id:
        raise HTTPException(404, "Unidad no existe en este edificio")
    return u


def _z(d: datetime | None) -> str | None:
    """Instante técnico (UTC): lleva Z."""
    return d.isoformat() + "Z" if d else None


def _l(d: datetime | None) -> str | None:
    """Hora de pared del negocio (la que escribe una persona): sin zona, como en el resto de la API."""
    return d.isoformat() if d else None


# ---------------------------------------------------------------- comunicados (muro)
def _com(c: Comunicado) -> dict:
    return {"id": c.id, "titulo": c.titulo, "cuerpo": c.cuerpo, "categoria": c.categoria, "fijado": c.fijado,
            "publicado_at": _z(c.publicado_at), "vigente_hasta": _l(c.vigente_hasta)}


@router.get("/comunicados")
def listar_comunicados(edificio_id: str, user: User, todos: bool = False, db: Session = Depends(get_db)):
    """Muro: los fijados primero y luego los más recientes. Los vencidos sólo los ve el admin con ?todos=true."""
    ed = _ed(db, user, edificio_id)
    q = select(Comunicado).where(Comunicado.edificio_id == ed.id)
    if not (todos and user.rol in (Rol.admin, Rol.superadmin)):
        q = q.where(or_(Comunicado.vigente_hasta.is_(None), Comunicado.vigente_hasta >= ahora_local()))
    return [_com(c) for c in db.scalars(q.order_by(Comunicado.fijado.desc(), Comunicado.publicado_at.desc(),
                                                   Comunicado.id.desc()).limit(100))]


@router.post("/comunicados", status_code=201)
def publicar_comunicado(edificio_id: str, body: ComunicadoIn, user: Admin, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    c = Comunicado(edificio_id=ed.id, autor_id=user.residente_id, **body.model_dump())
    db.add(c)
    db.flush()
    residentes = db.scalars(select(Residente).where(Residente.edificio_id == ed.id, Residente.activo.is_(True))).all()
    notifications.notificar(db, ed.id, residentes, c.titulo, c.cuerpo, clave=f"comunicado:{c.id}", externos=True)
    events.publish(db, ed.id, "comunicado.publicado", {"comunicado_id": c.id, "titulo": c.titulo})
    db.commit()
    _despachar_outbox()
    return {"id": c.id}


@router.patch("/comunicados/{comunicado_id}")
def editar_comunicado(edificio_id: str, comunicado_id: int, body: ComunicadoPatch, user: Admin,
                      db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    c = db.get(Comunicado, comunicado_id)
    if not c or c.edificio_id != ed.id:
        raise HTTPException(404, "Comunicado no existe")
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None and k != "vigente_hasta":
            continue
        setattr(c, k, v)
    db.commit()
    return _com(c)


@router.delete("/comunicados/{comunicado_id}")
def retirar_comunicado(edificio_id: str, comunicado_id: int, user: Admin, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    c = db.get(Comunicado, comunicado_id)
    if not c or c.edificio_id != ed.id:
        raise HTTPException(404, "Comunicado no existe")
    db.delete(c)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- encomiendas
def _enc(e: Encomienda, unidad: str) -> dict:
    return {"id": e.id, "unidad_id": e.unidad_id, "unidad": unidad, "transportista": e.transportista,
            "remitente": e.remitente, "descripcion": e.descripcion, "estado": e.estado,
            "recibida_at": _z(e.recibida_at), "entregada_at": _z(e.entregada_at), "retirada_por": e.retirada_por}


@router.post("/encomiendas", status_code=201)
def recibir_encomienda(edificio_id: str, body: EncomiendaIn, user: Staff, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    u = db.get(Unidad, body.unidad_id)
    if not u or u.edificio_id != ed.id:
        raise HTTPException(404, "Unidad no existe en este edificio")
    e = Encomienda(edificio_id=ed.id, unidad_id=u.id, recibida_por_id=user.residente_id,
                   **body.model_dump(exclude={"unidad_id"}))
    db.add(e)
    db.flush()
    residentes = db.scalars(select(Residente).where(
        Residente.edificio_id == ed.id, Residente.unidad_id == u.id, Residente.activo.is_(True))).all()
    titulo_enc = f"Nueva encomienda en conserjería ({e.transportista})"[:160] if e.transportista else "Nueva encomienda en conserjería"
    partes = [f"Departamento {u.numero}: recibió encomienda"]
    if e.transportista:
        partes.append(f"vía {e.transportista}")
    if e.remitente:
        partes.append(f"de {e.remitente}")
    if e.descripcion:
        partes.append(f"({e.descripcion})")
    notifications.notificar(
        db, ed.id, residentes, titulo_enc, " ".join(partes) + ". Puede retirarla en conserjería.",
        clave=f"encomienda:{e.id}", externos=True,
    )
    events.publish(db, ed.id, "encomienda.recibida",
                   {"encomienda_id": e.id, "unidad_id": u.id, "transportista": e.transportista})
    db.commit()
    _despachar_outbox()
    cache_invalidate(f"dash:{ed.id}")
    return {"id": e.id}


@router.get("/encomiendas")
def listar_encomiendas(edificio_id: str, user: User, estado: str | None = None, unidad_id: int | None = None,
                       limit: int = Query(100, ge=1, le=300), db: Session = Depends(get_db)):
    """Conserjería ve todas; el residente sólo las de su unidad (aunque pida otra, recibe 403)."""
    ed = _ed(db, user, edificio_id)
    q = select(Encomienda, Unidad.numero).join(Unidad, Unidad.id == Encomienda.unidad_id).where(
        Encomienda.edificio_id == ed.id)
    if user.rol == Rol.residente:
        q = q.where(Encomienda.unidad_id == _unidad(db, user, ed, unidad_id).id)
    elif unidad_id:
        q = q.where(Encomienda.unidad_id == unidad_id)
    if estado in ("pendiente", "entregada"):
        q = q.where(Encomienda.estado == estado)
    rows = db.execute(q.order_by(Encomienda.estado.desc(), Encomienda.recibida_at.desc())
                      .limit(min(limit, 300))).all()
    return [_enc(e, n) for e, n in rows]


@router.post("/encomiendas/{encomienda_id}/entregar")
def entregar_encomienda(edificio_id: str, encomienda_id: int, body: EntregaIn, user: Staff,
                        db: Session = Depends(get_db)):
    """Registra fecha y hora exactas del retiro y quién firma. No se puede entregar dos veces."""
    ed = _ed(db, user, edificio_id)
    bloquear_edificio(db, ed.id)
    e = db.get(Encomienda, encomienda_id)
    if not e or e.edificio_id != ed.id:
        raise HTTPException(404, "Encomienda no existe")
    if e.estado == "entregada":
        raise HTTPException(409, "La encomienda ya fue entregada")
    e.estado, e.entregada_at, e.entregada_por_id = "entregada", utcnow(), user.residente_id
    e.retirada_por = body.retirada_por.strip()
    events.publish(db, ed.id, "encomienda.entregada", {"encomienda_id": e.id, "unidad_id": e.unidad_id})
    db.commit()
    cache_invalidate(f"dash:{ed.id}")
    return {"id": e.id, "estado": e.estado, "entregada_at": _z(e.entregada_at)}


# ---------------------------------------------------------------- avisos de pago por transferencia
def _aviso(a: AvisoPago, unidad: str) -> dict:
    return {"id": a.id, "unidad_id": a.unidad_id, "unidad": unidad, "monto": float(a.monto), "banco": a.banco,
            "nro_operacion": a.nro_operacion, "fecha_transferencia": a.fecha_transferencia.isoformat(),
            "estado": a.estado, "creado": _z(a.creado), "resuelto_at": _z(a.resuelto_at), "motivo": a.motivo}


@router.post("/avisos-pago", status_code=201)
def avisar_pago(edificio_id: str, body: AvisoPagoIn, user: User, db: Session = Depends(get_db)):
    """El residente informa banco y número de operación; el administrador lo concilia."""
    ed = _ed(db, user, edificio_id)
    if user.rol == Rol.conserje:
        raise HTTPException(403, "Permisos insuficientes")
    u = _unidad(db, user, ed, body.unidad_id)
    if body.fecha_transferencia > hoy_local():
        raise HTTPException(422, "La fecha de la transferencia no puede ser futura")
    a = AvisoPago(edificio_id=ed.id, unidad_id=u.id, residente_id=user.residente_id, monto=body.monto,
                  banco=body.banco.strip(), nro_operacion=body.nro_operacion.strip(),
                  fecha_transferencia=body.fecha_transferencia)
    db.add(a)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ese número de operación ya fue informado para ese banco")
    return {"id": a.id, "estado": a.estado}


@router.get("/avisos-pago")
def listar_avisos(edificio_id: str, user: User, estado: str | None = None, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    q = select(AvisoPago, Unidad.numero).join(Unidad, Unidad.id == AvisoPago.unidad_id).where(
        AvisoPago.edificio_id == ed.id)
    if user.rol == Rol.conserje:
        raise HTTPException(403, "Permisos insuficientes")
    if user.rol == Rol.residente:
        q = q.where(AvisoPago.unidad_id == _unidad(db, user, ed, None).id)
    if estado in ("pendiente", "aprobado", "rechazado"):
        q = q.where(AvisoPago.estado == estado)
    return [_aviso(a, n) for a, n in db.execute(q.order_by(AvisoPago.id.desc()).limit(200)).all()]


@router.post("/avisos-pago/{aviso_id}/resolver")
def resolver_aviso(edificio_id: str, aviso_id: int, body: ResolverAvisoIn, user: Admin,
                   db: Session = Depends(get_db)):
    """Aprobar abona el monto a los cargos más antiguos (idempotente por aviso) y avisa al residente."""
    ed = _ed(db, user, edificio_id)
    bloquear_edificio(db, ed.id)
    a = db.get(AvisoPago, aviso_id)
    if not a or a.edificio_id != ed.id:
        raise HTTPException(404, "Aviso no existe")
    if a.estado != "pendiente":
        raise HTTPException(409, f"El aviso ya fue {a.estado}")
    if not body.aprobar and not body.motivo.strip():
        raise HTTPException(422, "Indica el motivo del rechazo")
    a.resuelto_at, a.motivo = utcnow(), body.motivo.strip()
    excedente, ya_conciliado = 0.0, False
    if body.aprobar:
        ref = f"aviso:{a.id}"
        if pago_de_cartola_para(db, ed.id, a.unidad_id, a.nro_operacion, float(a.monto)):
            ya_conciliado = True  # la cartola ya abonó este pago: aprobar el aviso no vuelve a abonar
        elif (p_pend := pago_sin_match_para(db, ed.id, a.nro_operacion, float(a.monto))) is not None:
            p_pend.unidad_id = a.unidad_id
            p_pend.conciliado = True
            excedente = _aplicar(db, a.unidad_id, float(p_pend.monto), p_pend)
            ya_conciliado = True
            db.flush()
            events.publish(db, ed.id, "pago.conciliado", {"unidad_id": a.unidad_id, "monto": float(p_pend.monto),
                                                           "deuda": finance.deuda_unidad(db, a.unidad_id),
                                                           "clave": f"aviso_pago:{a.id}:aprobado"})
        elif not db.scalar(select(Pago.id).where(Pago.edificio_id == ed.id, Pago.ref_banco == ref)):
            pago = Pago(edificio_id=ed.id, unidad_id=a.unidad_id, monto=a.monto, fecha=a.fecha_transferencia,
                        referencia=f"Transferencia {a.banco} op. {a.nro_operacion}"[:200], ref_banco=ref,
                        conciliado=True)
            db.add(pago)
            excedente = _aplicar(db, a.unidad_id, float(a.monto), pago)
            db.flush()
            events.publish(db, ed.id, "pago.conciliado", {"unidad_id": a.unidad_id, "monto": float(a.monto),
                                                           "deuda": finance.deuda_unidad(db, a.unidad_id),
                                                           "clave": f"aviso_pago:{a.id}:aprobado"})
        a.estado = "aprobado"
    else:
        a.estado = "rechazado"
    residentes = db.scalars(select(Residente).where(
        Residente.edificio_id == ed.id, Residente.unidad_id == a.unidad_id, Residente.activo.is_(True))).all()
    if a.estado == "aprobado":
        titulo_av = "Aviso de pago aprobado"
        texto_av = f"Tu transferencia de ${float(a.monto):,.0f} ({a.banco}, op. {a.nro_operacion}) fue aprobada y aplicada a tu cuenta."
    else:
        titulo_av = "Aviso de pago rechazado"
        texto_av = f"Tu aviso de transferencia ({a.banco}, op. {a.nro_operacion}) fue rechazado. Motivo: {a.motivo}"
    notifications.notificar(
        db, ed.id, residentes, titulo_av, texto_av,
        clave=f"aviso_pago:{a.id}:{a.estado}", externos=True,
    )
    db.commit()
    _despachar_outbox()
    cache_invalidate(f"dash:{ed.id}")
    return {"id": a.id, "estado": a.estado, "excedente": excedente, "ya_conciliado": ya_conciliado}


# ---------------------------------------------------------------- portal "Mi Depto"
@router.get("/mi-depto")
def mi_depto(edificio_id: str, user: User, unidad_id: int | None = None, db: Session = Depends(get_db)):
    """Todo lo que el residente consulta en una pantalla: cuenta, vehículos y tags, paquetes y avisos."""
    from ..services import payment_gateways
    ed = _ed(db, user, edificio_id)
    if user.rol == Rol.conserje:
        raise HTTPException(403, "Permisos insuficientes")
    u = _unidad(db, user, ed, unidad_id)
    ahora = ahora_local()
    veh = db.scalars(select(Vehiculo).where(Vehiculo.unidad_id == u.id, Vehiculo.activo.is_(True))).all()
    tags_unidad = db.scalars(select(Tag).where(Tag.unidad_id == u.id)).all()
    patente_de_tag = {v.tag_id: v.patente for v in veh if v.tag_id}
    pend = db.execute(select(Encomienda).where(Encomienda.unidad_id == u.id, Encomienda.estado == "pendiente")
                      .order_by(Encomienda.recibida_at)).scalars().all()
    visitas = db.scalars(select(Visita).where(
        Visita.unidad_id == u.id, Visita.hasta >= ahora,
        Visita.estado.in_([EstadoVisita.reservada, EstadoVisita.llego])).order_by(Visita.desde)).all()
    avisos = db.execute(select(AvisoPago).where(AvisoPago.unidad_id == u.id)
                        .order_by(AvisoPago.id.desc()).limit(5)).scalars().all()
    return {
        "unidad": {"id": u.id, "numero": u.numero, "codigo_cobro": u.codigo_cobro,
                   "estacionamientos": u.estacionamientos},
        "cuenta": finance.estado_cuenta(db, u.id),
        "vehiculos": [{"id": v.id, "patente": v.patente, "descripcion": v.descripcion,
                       "sticker": v.tag_id is not None} for v in veh],
        "tags": [{"id": t.id, "uid": t.uid, "tipo": t.tipo.value, "estado": t.estado,
                  "patente": patente_de_tag.get(t.id, "")} for t in tags_unidad],
        "encomiendas_pendientes": [_enc(e, u.numero) for e in pend],
        "visitas_activas": [{"id": v.id, "nombre": v.nombre_visita, "patente": v.patente,
                             "desde": _l(v.desde), "hasta": _l(v.hasta), "estado": v.estado.value} for v in visitas],
        "avisos_pago": [_aviso(a, u.numero) for a in avisos],
        "comunicados": listar_comunicados(edificio_id, user, False, db)[:5],
        "pasarela": payment_gateways.pasarela_disponible(),
    }


# ---------------------------------------------------------------- pase de visita por WhatsApp
@router.get("/visitas/{visita_id}/whatsapp")
def compartir_visita(edificio_id: str, visita_id: int, user: User, telefono: str = "",
                     db: Session = Depends(get_db)):
    """Mensaje listo y enlace wa.me para enviar el pase a la visita con un clic."""
    ed = _ed(db, user, edificio_id)
    v = db.get(Visita, visita_id)
    if not v or v.edificio_id != ed.id:
        raise HTTPException(404, "Visita no existe")
    _unidad(db, user, ed, v.unidad_id)
    unidad = db.get(Unidad, v.unidad_id)
    fin = f"{v.hasta:%d-%m-%Y %H:%M}"
    primer_nombre = (v.nombre_visita.split() or [v.nombre_visita or "invitado"])[0]
    texto = (f"Hola {primer_nombre}, te invito al depto {unidad.numero} de {ed.nombre}. "
             f"Tu pase es válido del {v.desde:%d-%m-%Y %H:%M} al {fin}. "
             + (f"Patente registrada: {v.patente}. " if v.patente else "")
             + f"Muestra este código en la entrada: {v.codigo_qr}")
    digitos = "".join(ch for ch in telefono if ch.isdigit())
    base = f"https://wa.me/{digitos}" if digitos else "https://wa.me/"
    return {"mensaje": texto, "url": f"{base}?text={quote(texto)}", "codigo_qr": v.codigo_qr}


# ---------------------------------------------------------------- espacios: aforo y disponibilidad
@router.get("/espacios-comunes")
def espacios_comunes(edificio_id: str, user: User, db: Session = Depends(get_db)):
    """Espacios con su tarifa, aforo y horario permitido; visibles para el residente que reserva."""
    ed = _ed(db, user, edificio_id)
    if (cached := cache_get(f"espacios:{edificio_id}")) is not None:
        return cached
    horarios = {r.accion: r.params for r in db.scalars(select(Regla).where(
        Regla.edificio_id == ed.id, Regla.tipo == "horario", Regla.activa.is_(True)))}
    res = [{"id": e.id, "nombre": e.nombre, "tarifa": float(e.tarifa), "garantia": float(e.garantia), "aforo": e.aforo,
             "horario": horarios.get(e.accion)}
            for e in db.scalars(select(EspacioComun).where(EspacioComun.edificio_id == ed.id)
                                .order_by(EspacioComun.nombre))]
    cache_set(f"espacios:{ed.id}", res, ttl_s=30)
    return res


@router.get("/espacios-comunes/{espacio_id}/disponibilidad")
def disponibilidad(edificio_id: str, espacio_id: int, fecha: date, user: User, db: Session = Depends(get_db)):
    """Calendario del día: franjas ya reservadas (sin datos del vecino) y horario permitido por reglamento."""
    from ..operations_models import BloqueoEspacio
    ed = _ed(db, user, edificio_id)
    e = db.get(EspacioComun, espacio_id)
    if not e or e.edificio_id != ed.id:
        raise HTTPException(404, "Espacio no existe")
    ini = datetime.combine(fecha, datetime.min.time())
    fin = ini + timedelta(days=1)
    ocupadas_res = db.scalars(select(ReservaEspacio).where(
        ReservaEspacio.espacio_id == e.id, ReservaEspacio.estado.in_(("confirmada", "aprobada")),
        ReservaEspacio.desde < fin, ReservaEspacio.hasta > ini)
        .order_by(ReservaEspacio.desde)).all()
    bloqueos = db.scalars(select(BloqueoEspacio).where(
        BloqueoEspacio.edificio_id == ed.id, BloqueoEspacio.espacio_id == e.id,
        BloqueoEspacio.desde < fin, BloqueoEspacio.hasta > ini)
        .order_by(BloqueoEspacio.desde)).all()
    ocupadas = sorted(
        [{"desde": _l(r.desde), "hasta": _l(r.hasta)} for r in ocupadas_res]
        + [{"desde": _l(b.desde), "hasta": _l(b.hasta)} for b in bloqueos],
        key=lambda x: x["desde"],
    )
    regla = db.scalar(select(Regla).where(Regla.edificio_id == ed.id, Regla.accion == e.accion,
                                          Regla.tipo == "horario", Regla.activa.is_(True)))
    dias = regla.params.get("dias") if regla else None
    return {"espacio": e.nombre, "fecha": fecha.isoformat(), "aforo": e.aforo, "tarifa": float(e.tarifa),
            "horario": {"desde": regla.params["desde"], "hasta": regla.params["hasta"]} if regla else None,
            "abierto": dias is None or fecha.weekday() in dias,
            "ocupadas": ocupadas,
            "bloqueos": [{"desde": _l(b.desde), "hasta": _l(b.hasta), "motivo": b.motivo} for b in bloqueos]}


@router.patch("/espacios/{espacio_id}")
def editar_espacio(edificio_id: str, espacio_id: int, body: EspacioPatch, user: Admin,
                   db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    e = db.get(EspacioComun, espacio_id)
    if not e or e.edificio_id != ed.id:
        raise HTTPException(404, "Espacio no existe")
    if body.tarifa is not None:
        e.tarifa = body.tarifa
    if body.garantia is not None:
        e.garantia = body.garantia
    if body.aforo is not None:
        e.aforo = body.aforo
    db.commit()
    cache_invalidate(f"espacios:{ed.id}")
    return {"id": e.id, "tarifa": float(e.tarifa), "garantia": float(e.garantia), "aforo": e.aforo}


# ---------------------------------------------------------------- morosidad: intereses
@router.post("/cobranza/intereses")
def cobrar_intereses(edificio_id: str, body: InteresesIn, user: Admin, db: Session = Depends(get_db)):
    """Carga un interés mensual sobre el capital vencido. Repetirlo para el mismo periodo no duplica."""
    ed = _ed(db, user, edificio_id)
    res = finance.aplicar_intereses(db, ed.id, body.periodo, body.tasa_mensual_pct)
    db.commit()
    cache_invalidate(f"dash:{ed.id}")
    return res


@router.get("/finanzas/resumen")
def resumen_finanzas(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Indicadores para el administrador y el comité: deuda total, vencida, morosidad y pagos pendientes."""
    ed = _ed(db, user, edificio_id)
    hoy = hoy_local()
    unidades = db.scalar(select(func.count(Unidad.id)).where(Unidad.edificio_id == ed.id)) or 0
    deuda = float(db.scalar(select(func.coalesce(func.sum(Cargo.saldo), 0)).where(
        Cargo.edificio_id == ed.id, Cargo.saldo > 0)) or 0)
    vencida = float(db.scalar(select(func.coalesce(func.sum(Cargo.saldo), 0)).where(
        Cargo.edificio_id == ed.id, Cargo.saldo > 0, Cargo.vencimiento < hoy)) or 0)
    morosas = db.scalar(select(func.count(func.distinct(Cargo.unidad_id))).where(
        Cargo.edificio_id == ed.id, Cargo.saldo > 0, Cargo.vencimiento < hoy)) or 0
    por_aprobar = db.scalar(select(func.count(AvisoPago.id)).where(
        AvisoPago.edificio_id == ed.id, AvisoPago.estado == "pendiente")) or 0
    return {"unidades": unidades, "unidades_morosas": morosas,
            "morosidad_pct": round(morosas / unidades * 100, 1) if unidades else 0.0,
            "deuda_total": deuda, "deuda_vencida": vencida, "avisos_pago_pendientes": por_aprobar}


@router.post("/reservas-espacio/{reserva_id}/garantia")
def gestionar_garantia_reserva(edificio_id: str, reserva_id: int, body: dict, user: Admin,
                               db: Session = Depends(get_db)):
    """Gestiona garantía de reserva de espacio común (08.16): retenida, devuelta o ejecutada."""
    ed = _ed(db, user, edificio_id)
    bloquear_edificio(db, ed.id)
    r = db.scalar(select(ReservaEspacio).where(
        ReservaEspacio.id == reserva_id, ReservaEspacio.edificio_id == ed.id,
    ).with_for_update())
    if not r:
        raise HTTPException(404, "Reserva no existe")
    estado = str(body.get("estado", "")).strip().lower()
    if estado not in ("retenida", "devuelta", "ejecutada"):
        raise HTTPException(422, "Estado de garantía inválido (retenida, devuelta o ejecutada)")
    if r.garantia_estado in ("devuelta", "ejecutada"):
        raise HTTPException(409, f"La garantía de esta reserva ya fue {r.garantia_estado}")
    r.garantia_estado = estado
    espacio = db.get(EspacioComun, r.espacio_id)
    if estado == "ejecutada" and espacio and float(espacio.garantia) > 0:
        db.add(Cargo(
            edificio_id=ed.id,
            unidad_id=r.unidad_id,
            periodo=hoy_local().strftime("%Y-%m"),
            categoria="otros",
            concepto=f"Ejecución de garantía espacio {espacio.nombre} (reserva #{r.id})"[:80],
            monto=espacio.garantia,
            saldo=espacio.garantia,
            vencimiento=hoy_local() + timedelta(days=15),
        ))
    db.commit()
    cache_invalidate(f"dash:{ed.id}")
    return {"id": r.id, "garantia_estado": r.garantia_estado}


@router.post("/reservas-espacio/{reserva_id}/penalizar")
def penalizar_reserva(edificio_id: str, reserva_id: int, body: dict, user: Admin,
                      db: Session = Depends(get_db)):
    """Aplica penalización configurable a una reserva y genera cargo (08.18)."""
    from decimal import Decimal, InvalidOperation
    ed = _ed(db, user, edificio_id)
    bloquear_edificio(db, ed.id)
    r = db.scalar(select(ReservaEspacio).where(
        ReservaEspacio.id == reserva_id, ReservaEspacio.edificio_id == ed.id,
    ).with_for_update())
    if not r:
        raise HTTPException(404, "Reserva no existe")
    raw_monto = body.get("monto")
    if raw_monto is None or isinstance(raw_monto, bool) or (isinstance(raw_monto, str) and not raw_monto.strip()):
        raise HTTPException(422, "Monto de penalización inválido")
    try:
        monto = Decimal(str(raw_monto).strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "Monto de penalización inválido") from None
    if not monto.is_finite() or monto <= 0 or monto > Decimal("999999999999"):
        raise HTTPException(422, "El monto de penalización debe ser mayor a 0")
    monto = monto.quantize(Decimal("0.01"))
    motivo = str(body.get("motivo") or "Incumplimiento de reglamento de espacio común").strip()[:180]
    r.penalizacion = Decimal(str(r.penalizacion or 0)) + monto
    cargo = Cargo(
        edificio_id=ed.id,
        unidad_id=r.unidad_id,
        periodo=hoy_local().strftime("%Y-%m"),
        categoria="intereses_multas",
        concepto=f"Penalización reserva #{r.id}: {motivo}"[:80],
        monto=monto,
        saldo=monto,
        vencimiento=hoy_local() + timedelta(days=15),
    )
    db.add(cargo)
    db.commit()
    cache_invalidate(f"dash:{ed.id}")
    return {"id": r.id, "penalizacion": float(r.penalizacion), "cargo_id": cargo.id}


@router.post("/comunicados-torre", status_code=201)
def comunicado_por_torre(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Envía comunicado segmentado por torre específica (10.03)."""
    from ..services.notifications import notificar
    ed = _ed(db, user, edificio_id)
    raw_t, raw_tit, raw_c = body.get("torre"), body.get("titulo"), body.get("cuerpo")
    if not all(isinstance(v, str) for v in (raw_t, raw_tit, raw_c)):
        raise HTTPException(422, "torre, titulo y cuerpo deben ser texto")
    torre, titulo, cuerpo = raw_t.strip(), raw_tit.strip(), raw_c.strip()
    if not torre or not titulo or not cuerpo:
        raise HTTPException(422, "Se requiere torre, titulo y cuerpo")
    if len(cuerpo) > 4000:
        raise HTTPException(422, "El cuerpo del comunicado no puede superar 4000 caracteres")
    unidades = db.scalars(select(Unidad).where(Unidad.edificio_id == ed.id, Unidad.torre == torre)).all()
    if not unidades:
        raise HTTPException(404, f"No hay unidades registradas en torre '{torre}'")
    com = Comunicado(edificio_id=ed.id, autor_id=user.residente_id, titulo=f"[Torre {torre}] {titulo}"[:160], cuerpo=cuerpo)
    db.add(com)
    db.flush()
    uids = [u.id for u in unidades]
    residentes = db.scalars(select(Residente).where(
        Residente.edificio_id == ed.id, Residente.unidad_id.in_(uids), Residente.activo.is_(True))).all()
    notificar(db, ed.id, residentes, com.titulo, cuerpo, clave=f"torre:{torre}:{com.id}")
    events.publish(db, ed.id, "comunicado.publicado", {"comunicado_id": com.id, "titulo": com.titulo, "torre": torre})
    db.commit()
    _despachar_outbox()
    return {"id": com.id, "torre": torre, "unidades": len(uids), "notificados": len(residentes)}


@router.get("/espacios-comunes/estadisticas")
def estadisticas_espacios(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Estadísticas de uso, cancelaciones y recaudación de espacios comunes (22.23)."""
    ed = _ed(db, user, edificio_id)
    espacios = db.scalars(select(EspacioComun).where(EspacioComun.edificio_id == ed.id).order_by(EspacioComun.nombre)).all()
    reservas = db.scalars(select(ReservaEspacio).where(ReservaEspacio.edificio_id == ed.id).limit(2000)).all()
    salida = []
    for esp in espacios:
        rel = [r for r in reservas if r.espacio_id == esp.id]
        confirmadas = [r for r in rel if r.estado in ("confirmada", "aprobada")]
        canceladas = [r for r in rel if r.estado == "cancelada"]
        penalizaciones = sum(float(r.penalizacion or 0) for r in rel)
        recaudado = len(confirmadas) * float(esp.tarifa or 0) + penalizaciones
        salida.append({
            "espacio_id": esp.id,
            "nombre": esp.nombre,
            "total_reservas": len(rel),
            "confirmadas": len(confirmadas),
            "canceladas": len(canceladas),
            "penalizaciones": round(penalizaciones, 2),
            "recaudacion_estimada": round(recaudado, 2),
        })
    return salida


@router.post("/reservas-espacio/{reserva_id}/resolver")
def resolver_reserva(edificio_id: str, reserva_id: int, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Aprueba o rechaza una reserva de espacio común (08.14)."""
    from ..models import Cargo
    from ..operations_models import BloqueoEspacio
    ed = _ed(db, user, edificio_id)
    bloquear_edificio(db, ed.id)
    r = db.scalar(select(ReservaEspacio).where(
        ReservaEspacio.id == reserva_id, ReservaEspacio.edificio_id == ed.id,
    ).with_for_update())
    if not r:
        raise HTTPException(404, "Reserva no existe")
    decision = str(body.get("decision") or "").strip().lower()
    if decision not in ("aprobada", "rechazada", "confirmada"):
        raise HTTPException(422, "decision debe ser 'aprobada', 'confirmada' o 'rechazada'")
    if r.estado in ("cancelada", "rechazada"):
        raise HTTPException(409, f"No se puede resolver una reserva {r.estado}")
    nuevo_estado = "confirmada" if decision in ("aprobada", "confirmada") else "rechazada"
    if r.estado == nuevo_estado:
        raise HTTPException(409, f"La reserva ya se encuentra en estado {nuevo_estado}")
    if decision in ("aprobada", "confirmada"):
        choque = db.scalar(select(func.count(ReservaEspacio.id)).where(
            ReservaEspacio.espacio_id == r.espacio_id,
            ReservaEspacio.id != r.id,
            ReservaEspacio.estado.in_(("confirmada", "aprobada")),
            ReservaEspacio.desde < r.hasta,
            ReservaEspacio.hasta > r.desde,
        ))
        if choque:
            raise HTTPException(409, "Existe otra reserva activa en ese horario")
        bloqueado = db.scalar(select(func.count(BloqueoEspacio.id)).where(
            BloqueoEspacio.edificio_id == ed.id,
            BloqueoEspacio.espacio_id == r.espacio_id,
            BloqueoEspacio.desde < r.hasta,
            BloqueoEspacio.hasta > r.desde,
        ))
        if bloqueado:
            raise HTTPException(409, "Espacio bloqueado por mantenimiento en ese horario")
    elif r.cargo_id and r.desde > ahora_local():
        cargo = db.get(Cargo, r.cargo_id)
        if cargo and cargo.saldo == cargo.monto and cargo.saldo > 0:
            cargo.saldo = 0
            cargo.concepto = (cargo.concepto + " (anulada)")[:80]
            r.cargo_id = None
    r.estado = nuevo_estado
    motivo = str(body.get("motivo") or "").strip()[:160]
    residentes = db.scalars(select(Residente).where(
        Residente.edificio_id == ed.id, Residente.unidad_id == r.unidad_id, Residente.activo.is_(True))).all()
    notifications.notificar(
        db, ed.id, residentes, f"Reserva {r.estado}",
        motivo or f"Su reserva #{r.id} pasó a estado {r.estado}.",
        clave=f"reserva:{r.id}:{r.estado}", externos=True,
    )
    db.commit()
    _despachar_outbox()
    cache_invalidate(f"dash:{ed.id}")
    return {"id": r.id, "estado": r.estado}


@router.get("/espacios-comunes/{espacio_id}/bloqueos")
def listar_bloqueos_espacio(edificio_id: str, espacio_id: int, user: User, db: Session = Depends(get_db)):
    """Lista bloqueos de mantenimiento de un espacio común (08.19)."""
    from ..operations_models import BloqueoEspacio
    ed = _ed(db, user, edificio_id)
    esp = db.get(EspacioComun, espacio_id)
    if not esp or esp.edificio_id != ed.id:
        raise HTTPException(404, "Espacio no existe")
    rows = db.scalars(select(BloqueoEspacio).where(
        BloqueoEspacio.edificio_id == ed.id, BloqueoEspacio.espacio_id == espacio_id,
    ).order_by(BloqueoEspacio.desde.asc()).limit(500)).all()
    return [{"id": b.id, "espacio_id": b.espacio_id, "desde": b.desde.isoformat(),
             "hasta": b.hasta.isoformat(), "motivo": b.motivo} for b in rows]


@router.post("/espacios-comunes/{espacio_id}/bloqueos", status_code=201)
def crear_bloqueo_espacio(edificio_id: str, espacio_id: int, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Bloquea un espacio común por mantenimiento en un rango horario (08.19)."""
    from ..operations_models import BloqueoEspacio
    ed = _ed(db, user, edificio_id)
    esp = db.get(EspacioComun, espacio_id)
    if not esp or esp.edificio_id != ed.id:
        raise HTTPException(404, "Espacio no existe")
    try:
        desde = datetime.fromisoformat(str(body.get("desde")))
        hasta = datetime.fromisoformat(str(body.get("hasta")))
    except Exception:
        raise HTTPException(422, "Fechas desde/hasta inválidas (use ISO 8601)")
    if desde.tzinfo or hasta.tzinfo:
        raise HTTPException(422, "Use hora local del edificio sin desplazamiento UTC")
    if hasta <= desde:
        raise HTTPException(422, "Rango horario inválido")
    motivo = str(body.get("motivo") or "Mantenimiento programado").strip()[:180]
    b = BloqueoEspacio(edificio_id=ed.id, espacio_id=esp.id, desde=desde, hasta=hasta, motivo=motivo, creado_por=user.residente_id)
    db.add(b)
    db.commit()
    return {"id": b.id, "espacio_id": b.espacio_id, "desde": b.desde.isoformat(), "hasta": b.hasta.isoformat(), "motivo": b.motivo}


@router.delete("/espacios-comunes/bloqueos/{bloqueo_id}")
def eliminar_bloqueo_espacio(edificio_id: str, bloqueo_id: int, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import BloqueoEspacio
    ed = _ed(db, user, edificio_id)
    b = db.get(BloqueoEspacio, bloqueo_id)
    if not b or b.edificio_id != ed.id:
        raise HTTPException(404, "Bloqueo no existe")
    db.delete(b)
    db.commit()
    return {"id": bloqueo_id, "eliminado": True}
