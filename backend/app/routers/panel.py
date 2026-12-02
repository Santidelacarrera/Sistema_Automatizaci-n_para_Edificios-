"""Endpoints de lectura/gestión que alimentan el panel web."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import events
from ..config import ahora_local, hoy_local
from ..db import get_db
from ..models import (AccesoLog, Cargo, Edificio, Encomienda, EspacioComun, EstadoVisita, Evento, Pago, Residente,
                      ReservaEspacio, Rol, Unidad, Vehiculo, Visita)
from ..schemas import PagoIn, RecordatorioIn, VehiculoIn
from ..security import Principal, require_roles, tenant_of
from ..services import access, cobranza, diagnostico as diag, finance
from ..services.cache import cache_invalidate
from ..services.transactions import bloquear_edificio

router = APIRouter(prefix="/edificios/{edificio_id}", tags=["panel"])
Staff = Annotated[Principal, Depends(require_roles(Rol.admin, Rol.conserje))]
Admin = Annotated[Principal, Depends(require_roles(Rol.admin))]


def _ed(db: Session, user: Principal, edificio_id: str) -> Edificio:
    tenant_of(user, edificio_id)
    ed = db.get(Edificio, edificio_id)
    if not ed:
        raise HTTPException(404, "Edificio no existe")
    if not ed.activo and user.rol != Rol.superadmin:
        raise HTTPException(403, "Edificio suspendido")
    return ed


@router.get("/panel")
def panel(edificio_id: str, user: Staff, db: Session = Depends(get_db)):
    """Fachada: una entrada por unidad con deuda, residentes, vehículos y visitas activas."""
    ed = _ed(db, user, edificio_id)
    ahora = ahora_local()
    hoy = ahora.date()
    deuda = dict(db.execute(select(Cargo.unidad_id, func.sum(Cargo.saldo)).where(
        Cargo.edificio_id == ed.id, Cargo.saldo > 0).group_by(Cargo.unidad_id)).all())
    vencida = dict(db.execute(select(Cargo.unidad_id, func.sum(Cargo.saldo)).where(
        Cargo.edificio_id == ed.id, Cargo.saldo > 0, Cargo.vencimiento < hoy)
        .group_by(Cargo.unidad_id)).all())
    res, veh, vis = defaultdict(list), defaultdict(list), defaultdict(int)
    for r in db.scalars(select(Residente).where(Residente.edificio_id == ed.id, Residente.activo.is_(True))):
        res[r.unidad_id].append({"id": r.id, "nombre": r.nombre, "telefono": r.telefono, "email": r.email})
    for v in db.scalars(select(Vehiculo).where(Vehiculo.edificio_id == ed.id, Vehiculo.activo.is_(True))):
        veh[v.unidad_id].append({"id": v.id, "patente": v.patente, "descripcion": v.descripcion,
                                 "sticker": v.tag_id is not None})
    for v in db.scalars(select(Visita).where(
            Visita.edificio_id == ed.id, Visita.hasta >= ahora,
            Visita.estado.in_([EstadoVisita.reservada, EstadoVisita.llego]))):
        vis[v.unidad_id] += 1
    paquetes = dict(db.execute(select(Encomienda.unidad_id, func.count(Encomienda.id)).where(
        Encomienda.edificio_id == ed.id, Encomienda.estado == "pendiente").group_by(Encomienda.unidad_id)).all())
    unidades = db.scalars(select(Unidad).where(Unidad.edificio_id == ed.id)).all()
    ocupados = access.cupos_ocupados(db, ed.id, ahora, ahora)
    financiero = user.rol in (Rol.admin, Rol.superadmin)
    return {
        "edificio": {"id": ed.id, "nombre": ed.nombre, "cupos_visitas": ed.cupos_visitas,
                     "cupos_ocupados": ocupados},
        "unidades": [{"id": u.id, "numero": u.numero, "estacionamientos": u.estacionamientos,
                      "codigo_cobro": u.codigo_cobro if financiero else None,
                      "deuda": float(deuda.get(u.id, 0)) if financiero else None,
                      "vencida": float(vencida.get(u.id, 0)) if financiero else None, "residentes": res[u.id],
                      "vehiculos": veh[u.id], "visitas_activas": vis[u.id],
                      "encomiendas": paquetes.get(u.id, 0)} for u in unidades],
    }


@router.get("/diagnostico")
def diagnostico(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Canales configurados y advertencias de despliegue. Sólo admin; nunca incluye secretos."""
    _ed(db, user, edificio_id)
    return diag.reporte()


@router.get("/accesos")
def accesos(edificio_id: str, user: Staff, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    rows = db.scalars(select(AccesoLog).where(AccesoLog.edificio_id == ed.id)
                      .order_by(AccesoLog.id.desc()).limit(min(limit, 200))).all()
    return [{"id": a.id, "token": a.token, "punto": a.punto, "fuente": a.fuente, "permitido": a.permitido,
             "motivo": a.motivo, "creado": a.creado.isoformat() + "Z"} for a in rows]


@router.get("/visitas")
def visitas(edificio_id: str, user: Staff, limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    rows = db.execute(select(Visita, Unidad.numero).join(Unidad, Unidad.id == Visita.unidad_id).where(
        Visita.edificio_id == ed.id, Visita.hasta >= ahora_local() - timedelta(hours=6))
        .order_by(Visita.desde).limit(limit)).all()
    return [{"id": v.id, "unidad": n, "nombre": v.nombre_visita, "patente": v.patente,
             "desde": v.desde.isoformat(), "hasta": v.hasta.isoformat(),
             "estado": v.estado.value, "usa_estacionamiento": v.usa_estacionamiento} for v, n in rows]


@router.post("/vehiculos", status_code=201)
def registrar_vehiculo(edificio_id: str, body: VehiculoIn, user: Admin, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    try:
        v = access.registrar_vehiculo(db, ed, body.unidad_id, body.patente, body.descripcion, body.tag_id)
    except access.AccesoError as e:
        raise HTTPException(409, str(e))
    db.add(Evento(edificio_id=ed.id, tipo="vehiculo.registrado",
                  payload={"vehiculo_id": v.id, "patente": v.patente, "unidad_id": v.unidad_id, "por": user.residente_id}))
    db.commit()
    return {"id": v.id, "patente": v.patente}


@router.delete("/vehiculos/{vehiculo_id}")
def baja_vehiculo(edificio_id: str, vehiculo_id: int, user: Admin, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    bloquear_edificio(db, ed.id)
    v = db.get(Vehiculo, vehiculo_id)
    if not v or v.edificio_id != ed.id:
        raise HTTPException(404, "Vehículo no existe")
    v.activo = False
    v.tag_id = None
    db.add(Evento(edificio_id=ed.id, tipo="vehiculo.baja",
                  payload={"vehiculo_id": v.id, "patente": v.patente, "por": user.residente_id}))
    db.commit()
    return {"ok": True}


@router.get("/cobranza")
def ver_cobranza(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    lista = sorted(cobranza.morosos(db, ed.id), key=lambda m: -m["dias_atraso"])
    total = sum((Decimal(str(m["deuda"])) for m in lista), Decimal("0")).quantize(Decimal("0.01"))
    return {"morosos": lista, "total": float(total)}


@router.post("/cobranza/recordatorios")
def recordatorios(edificio_id: str, body: RecordatorioIn, user: Admin, db: Session = Depends(get_db)):
    ed = _ed(db, user, edificio_id)
    return cobranza.enviar_recordatorios(db, ed, body.unidad_ids, body.canales, body.mensaje_extra)


@router.post("/pagos")
def registrar_pago(edificio_id: str, body: PagoIn, user: Admin, db: Session = Depends(get_db)):
    """Entrada para el sistema de pagos ya existente: abona, es idempotente y avisa al residente."""
    ed = _ed(db, user, edificio_id)
    u = db.get(Unidad, body.unidad_id)
    if not u or u.edificio_id != ed.id:
        raise HTTPException(404, "Unidad no existe en este edificio")
    bloquear_edificio(db, ed.id)
    previo = db.scalar(select(Pago).where(Pago.edificio_id == ed.id, Pago.ref_banco == body.ref_externa))
    monto_dec = Decimal(str(body.monto)).quantize(Decimal("0.01"))
    if previo:
        if previo.unidad_id != u.id or Decimal(str(previo.monto)).quantize(Decimal("0.01")) != monto_dec:
            raise HTTPException(409, "Referencia de pago ya utilizada con otros datos")
        return {"duplicado": True}
    from ..services.reconciliation import _aplicar
    pago = Pago(edificio_id=ed.id, unidad_id=u.id, monto=body.monto, fecha=hoy_local(),
                referencia=body.referencia[:200], ref_banco=body.ref_externa, conciliado=True)
    db.add(pago)
    excedente = _aplicar(db, u.id, body.monto, pago)
    db.flush()
    db.add(Evento(edificio_id=ed.id, tipo="pago.registrado",
                  payload={"pago_id": pago.id, "unidad_id": u.id, "monto": float(monto_dec), "por": user.residente_id}))
    events.publish(db, ed.id, "pago.conciliado",
                   {"unidad_id": u.id, "monto": body.monto, "deuda": finance.deuda_unidad(db, u.id)})
    db.commit()
    cache_invalidate(f"dash:{ed.id}")
    return {"duplicado": False, "excedente": excedente}


@router.get("/reservas-espacio")
def listar_reservas(edificio_id: str, user: Staff, limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db)):
    """Reservas de espacios comunes desde hace 7 días en adelante (hora local del edificio)."""
    ed = _ed(db, user, edificio_id)
    rows = db.execute(
        select(ReservaEspacio, EspacioComun.nombre, Unidad.numero)
        .join(EspacioComun, EspacioComun.id == ReservaEspacio.espacio_id)
        .join(Unidad, Unidad.id == ReservaEspacio.unidad_id)
        .where(ReservaEspacio.edificio_id == ed.id, ReservaEspacio.hasta >= ahora_local() - timedelta(days=7))
        .order_by(ReservaEspacio.desde).limit(limit)).all()
    return [{"id": r.id, "espacio": esp, "unidad": num, "desde": r.desde.isoformat(), "hasta": r.hasta.isoformat(),
             "estado": r.estado} for r, esp, num in rows]


@router.get("/gastos-comunes")
def periodos_generados(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Períodos con gastos comunes ya generados: total emitido y saldo que aún falta cobrar."""
    ed = _ed(db, user, edificio_id)
    rows = db.execute(
        select(Cargo.periodo, func.sum(Cargo.monto), func.sum(Cargo.saldo), func.count(func.distinct(Cargo.unidad_id)))
        .where(Cargo.edificio_id == ed.id, Cargo.concepto.like("GC:%"))
        .group_by(Cargo.periodo).order_by(Cargo.periodo.desc())).all()
    return [{"periodo": p, "emitido": float(m), "pendiente": float(sal), "unidades": n} for p, m, sal, n in rows]
