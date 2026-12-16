"""Mantenimiento, proveedores y notificaciones. Autorización por tenant y recurso."""
from datetime import date as dt_date, datetime as dt_datetime, timedelta
from pathlib import PurePath
import re
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import tasks
from ..config import hoy_local, utcnow
from ..db import get_db
from ..models import Edificio, Evento, IntentoLogin, Residente, Rol, Unidad
from ..operations_models import (ComentarioIncidencia, Incidencia, Notificacion, OrdenTrabajo,
                                  PlanMantenimiento, Proveedor)
from ..operation_schemas import (ActivoIn, ComentarioIn, IncidenciaIn, IncidenciaPatch, OrdenEstado,
                                 OrdenIn, PlanIn, ProveedorIn)
from ..security import Principal, current_user, require_roles, tenant_of
from ..services import access, email, notifications, whatsapp
from ..services.cache import cache_invalidate
from ..services.notifications import administradores, notificar
from ..services.transactions import bloquear_edificio
from ..validacion import email_valido, rut_normalizar, rut_valido, telefono_normalizar, telefono_valido

router = APIRouter(prefix="/edificios/{edificio_id}", tags=["operaciones"])
User = Annotated[Principal, Depends(current_user)]
Admin = Annotated[Principal, Depends(require_roles(Rol.admin))]
Staff = Annotated[Principal, Depends(require_roles(Rol.admin, Rol.conserje))]


def edificio(db, user, eid, escribir=False):
    tenant_of(user, eid)
    ed = bloquear_edificio(db, eid) if escribir else db.get(Edificio, eid)
    if not ed:
        raise HTTPException(404, "Edificio no existe")
    if not ed.activo and user.rol != Rol.superadmin:
        raise HTTPException(403, "Edificio suspendido")
    return ed


def recurso(db, model, eid, rid):
    obj = db.scalar(select(model).where(model.id == rid, model.edificio_id == eid))
    if obj is None:
        raise HTTPException(404, "Recurso no existe en este edificio")
    return obj


def _int_val(val, nombre: str) -> int:
    if isinstance(val, (bool, float)) or val is None or (isinstance(val, str) and not val.strip()):
        raise HTTPException(422, f"{nombre} inválido")
    try:
        n = int(val)
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(422, f"{nombre} inválido") from None
    if n < -2_147_483_648 or n > 2_147_483_647:
        raise HTTPException(422, f"{nombre} fuera de rango")
    return n


def _bool_val(val, nombre: str, default: bool | None = None) -> bool:
    if val is None:
        if default is not None:
            return default
        raise HTTPException(422, f"{nombre} inválido")
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        v = val.strip().lower()
        if v in ("true", "1", "si", "sí"):
            return True
        if v in ("false", "0", "no"):
            return False
    raise HTTPException(422, f"{nombre} debe ser booleano")


def auditar(db, user, eid, tipo, recurso_id, **datos):
    db.add(Evento(edificio_id=eid, tipo=tipo,
                  payload={"actor_id": user.residente_id, "recurso_id": recurso_id, **datos}))


def ficha(obj, campos):
    # Instantes técnicos se almacenan UTC naive; las fechas de agenda siguen hora local.
    tecnicos = {"creado", "actualizado", "leido", "cerrada", "expira", "confirmado", "ultima_comunicacion", "entrada", "salida"}
    return {k: (getattr(obj, k).isoformat() + "Z" if k in tecnicos and isinstance(getattr(obj, k), dt_datetime) else getattr(obj, k))
            for k in campos.split()}


INC_CAMPOS = "id unidad_id autor_id titulo descripcion prioridad estado responsable_id vencimiento creado actualizado version"
PROV_CAMPOS = "id nombre rut contacto servicio contrato_hasta activo"
ORD_CAMPOS = "id incidencia_id proveedor_id detalle presupuesto estado aprobada_por evaluacion creado"
PLAN_CAMPOS = "id titulo responsable_id intervalo_dias proxima_fecha activo ultima_incidencia_id"


def ver_incidencia(db, user, eid, rid):
    inc = recurso(db, Incidencia, eid, rid)
    if user.rol == Rol.residente and inc.autor_id != user.residente_id:
        raise HTTPException(404, "Incidencia no existe")
    return inc


def responsable(db, eid, rid):
    r = recurso(db, Residente, eid, rid)
    if not r.activo or r.rol not in (Rol.admin, Rol.conserje):
        raise HTTPException(422, "El responsable debe ser personal activo del edificio")
    return r


@router.get("/notificaciones")
def notificaciones(edificio_id: str, user: User, antes: int | None = None,
                   limit: int = Query(50, ge=1, le=100), db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    q = select(Notificacion).where(Notificacion.edificio_id == edificio_id,
                                  Notificacion.residente_id == user.residente_id, Notificacion.canal == "app")
    if antes:
        q = q.where(Notificacion.id < antes)
    return [ficha(n, "id titulo texto creado leido") for n in db.scalars(q.order_by(Notificacion.id.desc()).limit(limit))]


@router.post("/notificaciones/{notificacion_id}/leer")
def leer(edificio_id: str, notificacion_id: int, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    n = recurso(db, Notificacion, edificio_id, notificacion_id)
    if n.residente_id != user.residente_id or n.canal != "app":
        raise HTTPException(404, "Notificación no existe")
    n.leido = n.leido or utcnow()
    db.commit()
    return {"leido": n.leido}


@router.get("/notificaciones/entregas")
def entregas(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    return [ficha(n, "id residente_id canal estado intentos ultimo_error creado") for n in db.scalars(
        select(Notificacion).where(Notificacion.edificio_id == edificio_id, Notificacion.canal != "app")
        .order_by(Notificacion.id.desc()).limit(100))]


@router.get("/notificaciones/entregas/resumen")
def resumen_entregas_endpoint(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    return notifications.resumen_entregas(db, edificio_id)


@router.post("/notificaciones/entregas/reintentar")
def reintentar_entregas(
    edificio_id: str,
    user: Admin,
    body: dict | None = Body(default=None),
    db: Session = Depends(get_db),
):
    edificio(db, user, edificio_id, True)
    ids: list[int] | None = None
    if body is not None:
        if not isinstance(body, dict):
            raise HTTPException(422, "Cuerpo inválido")
        raw_ids = body.get("ids")
        if raw_ids is not None:
            if not isinstance(raw_ids, list) or len(raw_ids) > 200:
                raise HTTPException(422, "ids debe ser una lista de hasta 200 identificadores")
            ids = [_int_val(x, "id") for x in raw_ids]
    reencoladas = notifications.reintentar_fallidos(db, edificio_id, ids)
    auditar(db, user, edificio_id, "notificaciones.reintento", edificio_id, reencoladas=reencoladas)
    db.commit()
    if reencoladas > 0 and (email.configurado() or whatsapp.configurado()):
        tasks.entregar_outbox.delay()
    return {"reencoladas": reencoladas}


@router.post("/comunicaciones/prueba-correo")
def prueba_correo(edificio_id: str, request: Request, user: Admin, db: Session = Depends(get_db)):
    from .auth import _bloqueado, _ip
    ed = edificio(db, user, edificio_id, False)
    ip = _ip(request)
    clave_tst = f"prueba_correo:{user.residente_id}"
    espera = _bloqueado(db, clave_tst, ip)
    if espera:
        raise HTTPException(
            429,
            f"Demasiadas pruebas de correo seguidas. Intente en {espera} minuto(s).",
            headers={"Retry-After": str(espera * 60)},
        )
    actor = db.get(Residente, user.residente_id)
    destino = (actor.email or "").strip() if actor else ""
    if not destino or not email_valido(destino):
        raise HTTPException(422, "Tu cuenta de administrador no tiene un correo válido configurado")
    db.add(IntentoLogin(clave=clave_tst, ip=ip, exitoso=False))
    html = email.render(
        email.PLANTILLA_NOTIFICACION,
        edificio=ed.nombre,
        titulo="Prueba de correo saliente",
        mensaje=f"Este es un correo de verificación enviado por {actor.nombre} desde el centro de comunicaciones.",
    )
    res = email.enviar(destino, f"Prueba de correo — {ed.nombre}", html)
    auditar(db, user, edificio_id, "comunicaciones.prueba_correo", edificio_id, estado=res.estado)
    db.commit()
    return {"estado": res.estado, "motivo": res.motivo, "destino": destino}


@router.get("/comunicaciones/cobertura")
def cobertura_comunicaciones(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    from ..services import push_sms
    edificio(db, user, edificio_id)
    residentes = db.scalars(select(Residente).where(
        Residente.edificio_id == edificio_id, Residente.activo.is_(True))).all()
    activos = len(residentes)
    con_correo = sum(1 for r in residentes if (r.email or "").strip())
    con_telefono = sum(1 for r in residentes if (r.telefono or "").strip())
    sin_contacto = sum(1 for r in residentes if not ((r.email or "").strip() or (r.telefono or "").strip()))
    return {
        "activos": activos,
        "con_correo": con_correo,
        "sin_correo": activos - con_correo,
        "con_telefono": con_telefono,
        "sin_telefono": activos - con_telefono,
        "sin_contacto": sin_contacto,
        "correo_configurado": email.configurado(),
        "whatsapp_configurado": whatsapp.configurado(),
        "sms_configurado": push_sms.sms_configurado(),
        "push_configurado": push_sms.push_configurado(),
    }


@router.get("/proveedores")
def proveedores(edificio_id: str, user: Admin, limit: int = Query(100, ge=1, le=500),
                offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    return [ficha(p, PROV_CAMPOS) for p in db.scalars(select(Proveedor).where(
        Proveedor.edificio_id == edificio_id).order_by(Proveedor.nombre).offset(offset).limit(limit))]


@router.post("/proveedores", status_code=201)
def crear_proveedor(edificio_id: str, body: ProveedorIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    if not rut_valido(body.rut):
        raise HTTPException(422, "RUT inválido")
    rut = rut_normalizar(body.rut)
    if db.scalar(select(Proveedor.id).where(Proveedor.edificio_id == edificio_id, Proveedor.rut == rut)):
        raise HTTPException(409, "Proveedor ya registrado")
    p = Proveedor(edificio_id=edificio_id, **(body.model_dump() | {"rut": rut}))
    db.add(p)
    db.flush()
    auditar(db, user, edificio_id, "proveedor.creado", p.id)
    db.commit()
    return ficha(p, PROV_CAMPOS)


@router.put("/proveedores/{proveedor_id}")
def editar_proveedor(edificio_id: str, proveedor_id: int, body: ProveedorIn, user: Admin,
                     db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    p = recurso(db, Proveedor, edificio_id, proveedor_id)
    if not rut_valido(body.rut):
        raise HTTPException(422, "RUT inválido")
    rut = rut_normalizar(body.rut)
    if db.scalar(select(Proveedor.id).where(Proveedor.edificio_id == edificio_id, Proveedor.rut == rut,
                                           Proveedor.id != p.id)):
        raise HTTPException(409, "Proveedor ya registrado")
    for k, v in (body.model_dump() | {"rut": rut}).items():
        setattr(p, k, v)
    auditar(db, user, edificio_id, "proveedor.editado", p.id)
    db.commit()
    return ficha(p, PROV_CAMPOS)


@router.post("/incidencias", status_code=201)
def crear_incidencia(edificio_id: str, body: IncidenciaIn, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    datos = body.model_dump()
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        if body.unidad_id not in (None, yo.unidad_id):
            raise HTTPException(403, "Sólo puede reportar para su unidad")
        datos["unidad_id"] = yo.unidad_id
    elif body.unidad_id:
        recurso(db, Unidad, edificio_id, body.unidad_id)
    inc = Incidencia(edificio_id=edificio_id, autor_id=user.residente_id, **datos)
    db.add(inc)
    db.flush()
    auditar(db, user, edificio_id, "incidencia.creada", inc.id)
    notificar(db, edificio_id, administradores(db, edificio_id), f"Incidencia {inc.prioridad}",
              inc.titulo, clave=f"incidencia:{inc.id}:creada")
    db.commit()
    cache_invalidate(f"dash:{edificio_id}")
    return ficha(inc, INC_CAMPOS)


@router.get("/incidencias")
def incidencias(edificio_id: str, user: User, estado: str | None = None, antes: int | None = None,
                limit: int = Query(50, ge=1, le=100), db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    q = select(Incidencia).where(Incidencia.edificio_id == edificio_id)
    if user.rol == Rol.residente:
        q = q.where(Incidencia.autor_id == user.residente_id)
    if estado:
        q = q.where(Incidencia.estado == estado)
    if antes:
        q = q.where(Incidencia.id < antes)
    return [ficha(i, INC_CAMPOS) for i in db.scalars(q.order_by(Incidencia.id.desc()).limit(limit))]


@router.get("/incidencias/{incidencia_id}")
def detalle_incidencia(edificio_id: str, incidencia_id: int, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    inc = ver_incidencia(db, user, edificio_id, incidencia_id)
    comentarios = db.scalars(select(ComentarioIncidencia).where(
        ComentarioIncidencia.edificio_id == edificio_id, ComentarioIncidencia.incidencia_id == inc.id)
        .order_by(ComentarioIncidencia.id).limit(300)).all()
    historial = db.scalars(select(Evento).where(Evento.edificio_id == edificio_id,
                                               Evento.tipo.like("incidencia.%"))
                          .order_by(Evento.id.desc()).limit(1000)).all()
    orden = db.scalar(select(OrdenTrabajo).where(OrdenTrabajo.incidencia_id == inc.id,
                                                OrdenTrabajo.edificio_id == edificio_id))
    return {**ficha(inc, INC_CAMPOS), "comentarios": [ficha(c, "id autor_id texto creado") for c in comentarios],
            "historial": [{"tipo": e.tipo, "creado": e.creado.isoformat() + "Z", **e.payload} for e in historial
                          if e.payload.get("recurso_id") == inc.id],
            "orden": ficha(orden, ORD_CAMPOS) if orden and user.rol != Rol.residente else None}


@router.patch("/incidencias/{incidencia_id}")
def actualizar_incidencia(edificio_id: str, incidencia_id: int, body: IncidenciaPatch, user: Admin,
                          db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    inc = recurso(db, Incidencia, edificio_id, incidencia_id)
    if body.version != inc.version:
        raise HTTPException(409, "La incidencia cambió; recargue antes de guardar")
    transiciones = {"abierta": {"asignada", "en_progreso", "resuelta"}, "asignada": {"en_progreso", "resuelta"},
                    "en_progreso": {"resuelta"}, "resuelta": {"cerrada", "en_progreso"}, "cerrada": set()}
    if body.estado and body.estado != inc.estado and body.estado not in transiciones[inc.estado]:
        raise HTTPException(409, "Transición de estado no permitida")
    if inc.estado == "cerrada":
        raise HTTPException(409, "La incidencia está cerrada")
    if body.responsable_id is not None:
        responsable(db, edificio_id, body.responsable_id)
    if body.estado in ("resuelta", "cerrada"):
        pendiente = db.scalar(select(OrdenTrabajo.id).where(OrdenTrabajo.incidencia_id == inc.id,
                               OrdenTrabajo.estado.not_in(["terminada", "rechazada"])))
        if pendiente:
            raise HTTPException(409, "Termine o rechace la orden de trabajo antes de cerrar la incidencia")
    cambios = body.model_dump(exclude_unset=True, exclude={"version"})
    for k, v in cambios.items():
        if v is not None or k in ("responsable_id", "vencimiento"):
            setattr(inc, k, v)
    if inc.estado == "asignada" and not inc.responsable_id:
        raise HTTPException(422, "Indique un responsable")
    inc.version += 1
    inc.actualizado = utcnow()
    auditar(db, user, edificio_id, "incidencia.actualizada", inc.id,
            cambios=body.model_dump(mode="json", exclude_unset=True))
    destinatarios = [db.get(Residente, inc.autor_id)]
    if inc.responsable_id and inc.responsable_id != inc.autor_id:
        destinatarios.append(db.get(Residente, inc.responsable_id))
    notificar(db, edificio_id, destinatarios, "Incidencia actualizada", f"{inc.titulo}: {inc.estado}",
              clave=f"incidencia:{inc.id}:v{inc.version}")
    db.commit()
    cache_invalidate(f"dash:{edificio_id}")
    return ficha(inc, INC_CAMPOS)


@router.post("/incidencias/{incidencia_id}/comentarios", status_code=201)
def comentar(edificio_id: str, incidencia_id: int, body: ComentarioIn, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    inc = ver_incidencia(db, user, edificio_id, incidencia_id)
    if inc.estado == "cerrada":
        raise HTTPException(409, "Incidencia cerrada")
    c = ComentarioIncidencia(edificio_id=edificio_id, incidencia_id=inc.id,
                            autor_id=user.residente_id, texto=body.texto)
    db.add(c)
    db.flush()
    auditar(db, user, edificio_id, "incidencia.comentario", inc.id, comentario_id=c.id)
    db.commit()
    return ficha(c, "id autor_id texto creado")


@router.post("/incidencias/{incidencia_id}/orden", status_code=201)
def crear_orden(edificio_id: str, incidencia_id: int, body: OrdenIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    inc = recurso(db, Incidencia, edificio_id, incidencia_id)
    p = recurso(db, Proveedor, edificio_id, body.proveedor_id)
    if inc.estado in ("resuelta", "cerrada") or not p.activo:
        raise HTTPException(409, "La incidencia o el proveedor no admiten trabajos")
    if db.scalar(select(OrdenTrabajo.id).where(OrdenTrabajo.incidencia_id == inc.id)):
        raise HTTPException(409, "La incidencia ya tiene una orden de trabajo")
    o = OrdenTrabajo(edificio_id=edificio_id, incidencia_id=inc.id, **body.model_dump())
    db.add(o)
    db.flush()
    auditar(db, user, edificio_id, "incidencia.orden_creada", inc.id, orden_id=o.id)
    db.commit()
    cache_invalidate(f"dash:{edificio_id}")
    return ficha(o, ORD_CAMPOS)


@router.post("/ordenes-trabajo/{orden_id}/estado")
def estado_orden(edificio_id: str, orden_id: int, body: OrdenEstado, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    o = recurso(db, OrdenTrabajo, edificio_id, orden_id)
    permitidas = {"pendiente": {"aprobada", "rechazada"}, "aprobada": {"en_progreso", "rechazada"},
                  "en_progreso": {"terminada"}, "terminada": set(), "rechazada": set()}
    if body.estado not in permitidas[o.estado]:
        raise HTTPException(409, "Transición de orden no permitida")
    if body.evaluacion is not None and body.estado != "terminada":
        raise HTTPException(422, "Evalúe sólo trabajos terminados")
    o.estado = body.estado
    if o.estado == "aprobada":
        o.aprobada_por = user.residente_id
    o.evaluacion = body.evaluacion
    auditar(db, user, edificio_id, "incidencia.orden_actualizada", o.incidencia_id,
            orden_id=o.id, estado=o.estado)
    db.commit()
    cache_invalidate(f"dash:{edificio_id}")
    return ficha(o, ORD_CAMPOS)


@router.get("/mantenimientos")
def planes(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    return [ficha(p, PLAN_CAMPOS) for p in db.scalars(select(PlanMantenimiento).where(
        PlanMantenimiento.edificio_id == edificio_id).order_by(PlanMantenimiento.proxima_fecha).limit(500))]


@router.post("/mantenimientos", status_code=201)
def crear_plan(edificio_id: str, body: PlanIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    responsable(db, edificio_id, body.responsable_id)
    p = PlanMantenimiento(edificio_id=edificio_id, **body.model_dump())
    db.add(p)
    db.flush()
    auditar(db, user, edificio_id, "mantenimiento.creado", p.id)
    db.commit()
    return ficha(p, PLAN_CAMPOS)


@router.patch("/mantenimientos/{plan_id}")
def activar_plan(edificio_id: str, plan_id: int, body: ActivoIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    p = recurso(db, PlanMantenimiento, edificio_id, plan_id)
    p.activo = body.activo
    auditar(db, user, edificio_id, "mantenimiento.configurado", p.id, activo=p.activo)
    db.commit()
    return ficha(p, PLAN_CAMPOS)


@router.get("/personal")
def listar_personal(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import TrabajadorEdificio
    edificio(db, user, edificio_id)
    return [ficha(t, "id nombre rut cargo turno telefono email activo creado")
            for t in db.scalars(select(TrabajadorEdificio).where(
                TrabajadorEdificio.edificio_id == edificio_id).order_by(TrabajadorEdificio.nombre).limit(500))]


@router.post("/personal", status_code=201)
def crear_personal(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import TrabajadorEdificio
    edificio(db, user, edificio_id, True)
    rut_crudo = str(body.get("rut") or "")
    if not rut_valido(rut_crudo):
        raise HTTPException(422, "RUT inválido")
    rut = rut_normalizar(rut_crudo)
    if db.scalar(select(TrabajadorEdificio.id).where(
            TrabajadorEdificio.edificio_id == edificio_id, TrabajadorEdificio.rut == rut)):
        raise HTTPException(409, "Trabajador ya registrado en este edificio")
    nombre = str(body.get("nombre") or "").strip()
    cargo = str(body.get("cargo") or "conserje").strip()
    if len(nombre) < 2 or not cargo:
        raise HTTPException(422, "Nombre y cargo son obligatorios")
    telefono_raw = str(body.get("telefono") or "").strip()
    if telefono_raw and not telefono_valido(telefono_raw):
        raise HTTPException(422, "Teléfono inválido: entre 8 y 15 dígitos")
    telefono = telefono_normalizar(telefono_raw) if telefono_raw else ""
    email = str(body.get("email") or "").strip()
    if email and not email_valido(email):
        raise HTTPException(422, "Correo inválido")
    t = TrabajadorEdificio(
        edificio_id=edificio_id, nombre=nombre[:120], rut=rut, cargo=cargo[:60],
        turno=str(body.get("turno") or "diurno")[:80],
        telefono=telefono[:20],
        email=email[:160],
    )
    db.add(t)
    db.flush()
    auditar(db, user, edificio_id, "personal.creado", t.id, cargo=t.cargo)
    db.commit()
    return ficha(t, "id nombre rut cargo turno telefono email activo creado")


@router.patch("/personal/{trabajador_id}")
def actualizar_personal(edificio_id: str, trabajador_id: int, body: dict, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import TrabajadorEdificio
    edificio(db, user, edificio_id, True)
    t = recurso(db, TrabajadorEdificio, edificio_id, trabajador_id)
    if "nombre" in body and body["nombre"] is not None:
        nom = str(body["nombre"]).strip()
        if len(nom) < 2:
            raise HTTPException(422, "Nombre inválido")
        t.nombre = nom[:120]
    if "cargo" in body and body["cargo"] is not None:
        cargo = str(body["cargo"]).strip()
        if not cargo:
            raise HTTPException(422, "Cargo inválido")
        t.cargo = cargo[:60]
    if "turno" in body and body["turno"] is not None:
        t.turno = str(body["turno"]).strip()[:80] or "diurno"
    if "telefono" in body and body["telefono"] is not None:
        tel = str(body["telefono"]).strip()
        if tel and not telefono_valido(tel):
            raise HTTPException(422, "Teléfono inválido: entre 8 y 15 dígitos")
        t.telefono = telefono_normalizar(tel)[:20] if tel else ""
    if "email" in body and body["email"] is not None:
        em = str(body["email"]).strip()
        if em and not email_valido(em):
            raise HTTPException(422, "Correo inválido")
        t.email = em[:160]
    if "activo" in body:
        t.activo = _bool_val(body["activo"], "activo")
    auditar(db, user, edificio_id, "personal.actualizado", t.id, activo=t.activo)
    db.commit()
    return ficha(t, "id nombre rut cargo turno telefono email activo creado")


@router.get("/personal/asistencia")
def listar_asistencia_personal(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import AsistenciaPersonal
    edificio(db, user, edificio_id)
    return [ficha(a, "id trabajador_id fecha tipo entrada salida observacion registrado_por creado")
            for a in db.scalars(select(AsistenciaPersonal).where(
                AsistenciaPersonal.edificio_id == edificio_id).order_by(AsistenciaPersonal.id.desc()).limit(200))]


@router.post("/personal/asistencia", status_code=201)
def registrar_asistencia_personal(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import AsistenciaPersonal, TrabajadorEdificio
    edificio(db, user, edificio_id, True)
    tid = _int_val(body.get("trabajador_id"), "trabajador_id")
    recurso(db, TrabajadorEdificio, edificio_id, tid)
    tipo = str(body.get("tipo") or "asistencia")
    if tipo not in ("asistencia", "turno_extra", "permiso", "licencia", "inasistencia"):
        raise HTTPException(422, "Tipo de registro inválido")
    try:
        fecha = dt_date.fromisoformat(str(body["fecha"])) if body.get("fecha") else hoy_local()
    except (ValueError, TypeError):
        raise HTTPException(422, "Fecha inválida (use YYYY-MM-DD)") from None
    re_hhmm = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
    entrada = str(body.get("entrada") or "").strip()
    salida = str(body.get("salida") or "").strip()
    if (entrada and not re_hhmm.match(entrada)) or (salida and not re_hhmm.match(salida)):
        raise HTTPException(422, "Hora de entrada/salida inválida (use HH:MM)")
    a = AsistenciaPersonal(
        edificio_id=edificio_id, trabajador_id=tid, fecha=fecha, tipo=tipo,
        entrada=entrada[:10],
        salida=salida[:10],
        observacion=str(body.get("observacion") or "")[:300],
        registrado_por=user.residente_id,
    )
    db.add(a)
    db.flush()
    auditar(db, user, edificio_id, "personal.asistencia", a.id, trabajador_id=tid, clase_asistencia=tipo)
    db.commit()
    return ficha(a, "id trabajador_id fecha tipo entrada salida observacion registrado_por creado")


@router.get("/registros-comunidad")
def listar_registros_comunidad(edificio_id: str, user: User, categoria: str | None = None,
                               unidad_id: int | None = None, db: Session = Depends(get_db)):
    from ..operations_models import RegistroComunidad
    edificio(db, user, edificio_id)
    q = select(RegistroComunidad).where(RegistroComunidad.edificio_id == edificio_id)
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        q = q.where(
            (RegistroComunidad.unidad_id == yo.unidad_id)
            | ((RegistroComunidad.unidad_id.is_(None)) & (RegistroComunidad.categoria.in_(("bien_comun", "comite"))))
        )
    elif user.rol == Rol.conserje:
        q = q.where(RegistroComunidad.categoria.not_in(["copropietario", "arrendatario"]))
    if user.rol != Rol.residente and unidad_id is not None:
        q = q.where(RegistroComunidad.unidad_id == unidad_id)
    if categoria:
        q = q.where(RegistroComunidad.categoria == categoria)
    return [ficha(r, "id unidad_id categoria titulo rut contacto detalle desde hasta activo creado")
            for r in db.scalars(q.order_by(RegistroComunidad.id.desc()).limit(300))]


@router.post("/registros-comunidad", status_code=201)
def crear_registro_comunidad(edificio_id: str, body: dict, user: User, db: Session = Depends(get_db)):
    from ..operations_models import RegistroComunidad
    edificio(db, user, edificio_id, True)
    cat = str(body.get("categoria") or "").strip()
    permitidas = ("copropietario", "arrendatario", "contacto_emergencia", "mascota", "bien_comun", "comite", "bodega_estac")
    if cat not in permitidas:
        raise HTTPException(422, f"Categoría inválida. Use una de: {', '.join(permitidas)}")
    uid = body.get("unidad_id")
    if user.rol in (Rol.residente, Rol.conserje):
        if cat not in ("contacto_emergencia", "mascota"):
            raise HTTPException(403, "Solo administración puede registrar esta categoría comunitaria")
        yo = db.get(Residente, user.residente_id)
        uid = yo.unidad_id
    elif uid is not None and uid != "":
        uid = _int_val(uid, "unidad_id")
        recurso(db, Unidad, edificio_id, uid)
    else:
        uid = None
    titulo = str(body.get("titulo") or "").strip()
    if len(titulo) < 2:
        raise HTTPException(422, "El título o nombre es obligatorio")
    rut_str = str(body.get("rut") or "").strip()
    if rut_str:
        if not rut_valido(rut_str):
            raise HTTPException(422, "RUT inválido")
        rut_str = rut_normalizar(rut_str)
    try:
        desde_dt = dt_date.fromisoformat(str(body["desde"])) if body.get("desde") else None
        hasta_dt = dt_date.fromisoformat(str(body["hasta"])) if body.get("hasta") else None
    except (ValueError, TypeError):
        raise HTTPException(422, "Fechas desde/hasta inválidas (use YYYY-MM-DD)") from None
    reg = RegistroComunidad(
        edificio_id=edificio_id,
        unidad_id=int(uid) if uid is not None else None,
        categoria=cat,
        titulo=titulo[:160],
        rut=rut_str,
        contacto=str(body.get("contacto") or "")[:160],
        detalle=str(body.get("detalle") or "")[:500],
        desde=desde_dt,
        hasta=hasta_dt,
    )
    db.add(reg)
    db.flush()
    auditar(db, user, edificio_id, "comunidad.registro_creado", reg.id, categoria=cat)
    db.commit()
    return ficha(reg, "id unidad_id categoria titulo rut contacto detalle desde hasta activo creado")


@router.get("/visitas-recurrentes")
def listar_visitas_recurrentes(edificio_id: str, user: User, db: Session = Depends(get_db)):
    from ..operations_models import VisitaRecurrente
    edificio(db, user, edificio_id)
    q = select(VisitaRecurrente).where(VisitaRecurrente.edificio_id == edificio_id, VisitaRecurrente.activa.is_(True))
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        q = q.where(VisitaRecurrente.unidad_id == yo.unidad_id)
    return [ficha(v, "id unidad_id nombre_visita patente dias_semana hora_desde hora_hasta vigente_hasta activa creado")
            for v in db.scalars(q.order_by(VisitaRecurrente.id.desc()).limit(500))]


@router.post("/visitas-recurrentes", status_code=201)
def crear_visita_recurrente(edificio_id: str, body: dict, user: User, db: Session = Depends(get_db)):
    from ..config import hoy_local
    from ..operations_models import VisitaRecurrente
    edificio(db, user, edificio_id, True)
    if user.rol == Rol.conserje:
        raise HTTPException(403, "Solo residentes o administración pueden gestionar visitas recurrentes")
    uid = body.get("unidad_id")
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        uid = yo.unidad_id
    elif uid is None or isinstance(uid, bool):
        raise HTTPException(422, "unidad_id requerido")
    uid_int = _int_val(uid, "unidad_id")
    recurso(db, Unidad, edificio_id, uid_int)
    nombre = str(body.get("nombre_visita") or "").strip()
    if len(nombre) < 2:
        raise HTTPException(422, "Nombre de visita inválido")
    raw_dias = body.get("dias_semana", [0, 1, 2, 3, 4])
    try:
        if isinstance(raw_dias, str):
            dias_iter = [int(x.strip()) for x in raw_dias.split(",") if x.strip()]
        elif isinstance(raw_dias, list):
            if len(raw_dias) > 14 or any(isinstance(x, (bool, float)) for x in raw_dias):
                raise ValueError
            dias_iter = [int(x) for x in raw_dias]
        else:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(422, "dias_semana inválido (use valores 0 a 6)") from None
    dias = sorted({d for d in dias_iter if 0 <= d <= 6})
    if not dias or len(dias) != len(set(dias_iter)):
        raise HTTPException(422, "dias_semana debe contener días válidos (0 a 6)")
    hora_desde = str(body.get("hora_desde") or "08:00").strip()
    hora_hasta = str(body.get("hora_hasta") or "20:00").strip()
    re_hhmm = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
    if not re_hhmm.match(hora_desde) or not re_hhmm.match(hora_hasta) or hora_desde >= hora_hasta:
        raise HTTPException(422, "Horario inválido (use HH:MM con hora_desde < hora_hasta)")
    patente_raw = str(body.get("patente") or "").strip()
    patente = access.normalizar_patente(patente_raw) if patente_raw else ""
    if patente and not (5 <= len(patente) <= 7):
        raise HTTPException(422, "Patente inválida (5 a 7 caracteres alfanuméricos)")
    try:
        vigente = dt_date.fromisoformat(str(body["vigente_hasta"])) if body.get("vigente_hasta") else (hoy_local() + timedelta(days=90))
    except (ValueError, TypeError):
        raise HTTPException(422, "vigente_hasta inválida (use YYYY-MM-DD)") from None
    v = VisitaRecurrente(
        edificio_id=edificio_id,
        unidad_id=uid_int,
        nombre_visita=nombre[:120],
        patente=patente,
        dias_semana=dias,
        hora_desde=hora_desde,
        hora_hasta=hora_hasta,
        vigente_hasta=vigente,
    )
    db.add(v)
    db.flush()
    auditar(db, user, edificio_id, "visita_recurrente.creada", v.id, nombre=v.nombre_visita)
    db.commit()
    return ficha(v, "id unidad_id nombre_visita patente dias_semana hora_desde hora_hasta vigente_hasta activa creado")


@router.delete("/visitas-recurrentes/{visita_id}")
def desactivar_visita_recurrente(edificio_id: str, visita_id: int, user: User, db: Session = Depends(get_db)):
    from ..operations_models import VisitaRecurrente
    edificio(db, user, edificio_id, True)
    if user.rol == Rol.conserje:
        raise HTTPException(403, "Solo residentes o administración pueden gestionar visitas recurrentes")
    v = recurso(db, VisitaRecurrente, edificio_id, visita_id)
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        if v.unidad_id != yo.unidad_id:
            raise HTTPException(403, "No autorizado")
    v.activa = False
    auditar(db, user, edificio_id, "visita_recurrente.desactivada", v.id)
    db.commit()
    return {"id": v.id, "activa": False}


def _magic_valido_mime(mime: str, raw: bytes) -> bool:
    cabeceras = {
        "image/png": (b"\x89PNG\r\n\x1a\n",),
        "image/jpeg": (b"\xff\xd8\xff",),
        "application/pdf": (b"%PDF-",),
    }
    prefijos = cabeceras.get(mime)
    return bool(prefijos and any(raw.startswith(p) for p in prefijos))


def _verificar_acceso_adjunto(db: Session, edificio_id: str, entidad: str, entidad_id: int, user: Principal,
                              escritura: bool = False) -> None:
    from ..models import Encomienda, Visita
    if entidad == "incidencia":
        inc = recurso(db, Incidencia, edificio_id, entidad_id)
        if user.rol == Rol.residente:
            yo = db.get(Residente, user.residente_id)
            if not yo or inc.unidad_id != yo.unidad_id:
                raise HTTPException(403, "No tiene acceso a adjuntos de otra unidad")
        return
    if entidad in ("porteria_visita", "porteria_encomienda"):
        if escritura and user.rol == Rol.residente:
            raise HTTPException(403, "Solo conserjería o administración puede adjuntar fotografías de portería")
        modelo = Visita if entidad == "porteria_visita" else Encomienda
        reg = recurso(db, modelo, edificio_id, entidad_id)
        if user.rol == Rol.residente:
            yo = db.get(Residente, user.residente_id)
            if not yo or reg.unidad_id != yo.unidad_id:
                raise HTTPException(403, "No tiene acceso a adjuntos de otra unidad")


@router.get("/adjuntos/{entidad}/{entidad_id}")
def listar_adjuntos(edificio_id: str, entidad: str, entidad_id: int, user: User, db: Session = Depends(get_db)):
    from ..operations_models import AdjuntoOperacion
    edificio(db, user, edificio_id)
    if entidad not in ("incidencia", "porteria_visita", "porteria_encomienda"):
        raise HTTPException(422, "Entidad inválida")
    _verificar_acceso_adjunto(db, edificio_id, entidad, entidad_id, user, escritura=False)
    rows = db.execute(
        select(
            AdjuntoOperacion.id,
            AdjuntoOperacion.entidad,
            AdjuntoOperacion.entidad_id,
            AdjuntoOperacion.nombre_archivo,
            AdjuntoOperacion.mime_type,
            func.length(AdjuntoOperacion.contenido_b64),
            AdjuntoOperacion.autorizado_por,
            AdjuntoOperacion.creado,
        ).where(
            AdjuntoOperacion.edificio_id == edificio_id,
            AdjuntoOperacion.entidad == entidad,
            AdjuntoOperacion.entidad_id == entidad_id,
        ).order_by(AdjuntoOperacion.id.desc()).limit(100)
    ).all()
    return [
        {"id": aid, "entidad": ent, "entidad_id": eid, "nombre_archivo": nombre,
         "mime_type": mime, "tamano_bytes": int(tam or 0), "autorizado_por": auth_por,
         "creado": creado.isoformat() if creado else None}
        for aid, ent, eid, nombre, mime, tam, auth_por, creado in rows
    ]


@router.post("/adjuntos/{entidad}/{entidad_id}", status_code=201)
def subir_adjunto(edificio_id: str, entidad: str, entidad_id: int, body: dict, user: User, db: Session = Depends(get_db)):
    import base64
    from ..operations_models import AdjuntoOperacion
    edificio(db, user, edificio_id, True)
    if entidad not in ("incidencia", "porteria_visita", "porteria_encomienda"):
        raise HTTPException(422, "Entidad inválida")
    _verificar_acceso_adjunto(db, edificio_id, entidad, entidad_id, user, escritura=True)
    if entidad in ("porteria_visita", "porteria_encomienda"):
        if not _bool_val(body.get("autorizacion_residente", False), "autorizacion_residente", False):
            raise HTTPException(422, "Se requiere autorización explícita para almacenar fotografías en portería")
    mime = str(body.get("mime_type") or "").strip().lower()
    if mime not in ("image/png", "image/jpeg", "application/pdf"):
        raise HTTPException(422, "Tipo de archivo no permitido (use image/png, image/jpeg o application/pdf)")
    contenido_b64 = str(body.get("contenido_base64") or "").strip()
    if not contenido_b64 or len(contenido_b64) > 2_800_000:
        raise HTTPException(422, "El adjunto debe medir entre 1 byte y 2 MiB")
    try:
        raw = base64.b64decode(contenido_b64, validate=True)
    except Exception:
        raise HTTPException(422, "Contenido base64 inválido")
    if len(raw) == 0 or len(raw) > 2 * 1024 * 1024:
        raise HTTPException(422, "El adjunto debe medir entre 1 byte y 2 MiB")
    if not _magic_valido_mime(mime, raw):
        raise HTTPException(422, "El contenido del archivo no coincide con el tipo declarado")
    nombre_base = PurePath(str(body.get("nombre_archivo") or "adjunto")).name
    nombre = re.sub(r"[^A-Za-z0-9_.-]+", "_", nombre_base)[:140] or "adjunto"
    adj = AdjuntoOperacion(
        edificio_id=edificio_id,
        entidad=entidad,
        entidad_id=entidad_id,
        nombre_archivo=nombre,
        mime_type=mime,
        contenido_b64=contenido_b64,
        autorizado_por=user.residente_id,
    )
    db.add(adj)
    db.flush()
    auditar(db, user, edificio_id, "adjunto.subido", adj.id, entidad=entidad, entidad_id=entidad_id)
    db.commit()
    return {"id": adj.id, "entidad": adj.entidad, "entidad_id": adj.entidad_id,
            "nombre_archivo": adj.nombre_archivo, "mime_type": adj.mime_type, "tamano_bytes": len(raw)}


@router.get("/adjuntos/{entidad}/{entidad_id}/{adjunto_id}/descargar")
def descargar_adjunto(edificio_id: str, entidad: str, entidad_id: int, adjunto_id: int, user: User,
                      db: Session = Depends(get_db)):
    import base64
    from ..operations_models import AdjuntoOperacion
    edificio(db, user, edificio_id)
    if entidad not in ("incidencia", "porteria_visita", "porteria_encomienda"):
        raise HTTPException(422, "Entidad inválida")
    _verificar_acceso_adjunto(db, edificio_id, entidad, entidad_id, user, escritura=False)
    adj = recurso(db, AdjuntoOperacion, edificio_id, adjunto_id)
    if adj.entidad != entidad or adj.entidad_id != entidad_id:
        raise HTTPException(404, "Adjunto no pertenece a este recurso")
    try:
        raw = base64.b64decode(adj.contenido_b64, validate=True)
    except Exception:
        raise HTTPException(500, "Contenido de adjunto corrupto") from None
    mime = adj.mime_type if adj.mime_type in ("image/png", "image/jpeg", "application/pdf") and _magic_valido_mime(adj.mime_type, raw) else "application/octet-stream"
    nombre = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(adj.nombre_archivo or "adjunto")).strip("._")[:100] or "adjunto"
    return Response(
        raw,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/push/suscribir", status_code=201)
def suscribir_push(edificio_id: str, body: dict, user: User, db: Session = Depends(get_db)):
    from ..operations_models import SuscripcionPush
    edificio(db, user, edificio_id, True)
    endpoint = str(body.get("endpoint") or body.get("token") or "").strip()
    if len(endpoint) < 10 or len(endpoint) > 500:
        raise HTTPException(422, "Endpoint o token de suscripción inválido (10 a 500 caracteres)")
    p256dh = str(body.get("p256dh") or "").strip()[:200]
    auth = str(body.get("auth") or "").strip()[:100]
    existente = db.scalar(select(SuscripcionPush).where(
        SuscripcionPush.residente_id == user.residente_id,
        SuscripcionPush.endpoint == endpoint,
    ))
    if existente:
        existente.p256dh = p256dh
        existente.auth = auth
        db.commit()
        return {"id": existente.id, "endpoint": existente.endpoint, "activo": True}
    total_subs = db.scalar(select(func.count(SuscripcionPush.id)).where(
        SuscripcionPush.residente_id == user.residente_id,
    )) or 0
    if total_subs >= 20:
        raise HTTPException(409, "Alcanzó el máximo de 20 suscripciones push por residente")
    s = SuscripcionPush(edificio_id=edificio_id, residente_id=user.residente_id, endpoint=endpoint, p256dh=p256dh, auth=auth)
    db.add(s)
    db.commit()
    return {"id": s.id, "endpoint": s.endpoint, "activo": True}


@router.post("/notificaciones/enviar-externo")
def enviar_notificacion_externa(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import SuscripcionPush
    from ..services.push_sms import enviar_push, enviar_sms
    edificio(db, user, edificio_id, False)
    canal = str(body.get("canal") or "push").strip().lower()
    titulo = str(body.get("titulo") or "").strip()
    mensaje = str(body.get("mensaje") or "").strip()
    residente_id = body.get("residente_id")
    if canal not in ("push", "sms"):
        raise HTTPException(422, "Canal debe ser 'push' o 'sms'")
    if not mensaje:
        raise HTTPException(422, "Mensaje requerido")
    rid = None
    res_obj = None
    if residente_id is not None and residente_id != "":
        rid = _int_val(residente_id, "residente_id")
        res_obj = recurso(db, Residente, edificio_id, rid)
    if canal == "push":
        q = select(SuscripcionPush).where(SuscripcionPush.edificio_id == edificio_id)
        if rid is not None:
            q = q.where(SuscripcionPush.residente_id == rid)
        tokens = [s.endpoint for s in db.scalars(q.order_by(SuscripcionPush.id.desc()).limit(500)).all()]
        resultados = [
            r.a_dict()
            for r in (enviar_push(t, titulo or "Notificación de edificio", mensaje) for t in tokens)
        ]
        return {"canal": "push", "destinatarios": len(tokens), "resultados": resultados}
    telefono_raw = str(body.get("telefono") or "").strip()
    if telefono_raw:
        if not telefono_valido(telefono_raw):
            raise HTTPException(422, "Teléfono inválido")
        telefono = telefono_normalizar(telefono_raw)
    elif res_obj is not None and res_obj.telefono:
        telefono = res_obj.telefono
    else:
        raise HTTPException(422, "Teléfono o residente_id con teléfono requerido para SMS")
    return enviar_sms(telefono, mensaje).a_dict()


@router.get("/padron-copropietarios")
def padron_copropietarios(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Padrón formal de copropietarios vinculados a unidades y alicuotas (17.06)."""
    from ..operations_models import RegistroComunidad
    edificio(db, user, edificio_id)
    unidades = {u.id: u for u in db.scalars(select(Unidad).where(Unidad.edificio_id == edificio_id)).all()}
    registros = db.scalars(select(RegistroComunidad).where(
        RegistroComunidad.edificio_id == edificio_id,
        RegistroComunidad.categoria == "copropietario",
        RegistroComunidad.activo.is_(True),
    ).order_by(RegistroComunidad.id.asc()).limit(1000)).all()
    padron = []
    for r in registros:
        u = unidades.get(r.unidad_id) if r.unidad_id else None
        padron.append({
            "registro_id": r.id,
            "unidad_id": r.unidad_id,
            "unidad": u.numero if u else None,
            "torre": u.torre if u else None,
            "alicuota": float(u.coeficiente) if u else 0.0,
            "nombre": r.titulo,
            "rut": r.rut,
            "contacto": r.contacto,
            "desde": r.desde.isoformat() if r.desde else None,
        })
    return {"total_copropietarios": len(padron), "alicuota_cubierta": round(sum(p["alicuota"] for p in padron), 4), "padron": padron}


@router.post("/contabilidad/presupuestos/{presupuesto_id}/aprobar")
def aprobar_presupuesto_asamblea(edificio_id: str, presupuesto_id: int, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Vincula formalmente un rubro presupuestario con la asamblea que lo aprobó (17.07)."""
    from ..operations_models import Asamblea, PresupuestoRubro
    edificio(db, user, edificio_id, True)
    p = recurso(db, PresupuestoRubro, edificio_id, presupuesto_id)
    asamblea_id = _int_val(body.get("asamblea_id"), "asamblea_id")
    recurso(db, Asamblea, edificio_id, asamblea_id)
    p.aprobado_asamblea_id = asamblea_id
    auditar(db, user, edificio_id, "presupuesto.aprobado_asamblea", p.id, asamblea_id=asamblea_id)
    db.commit()
    return {"id": p.id, "categoria": p.categoria, "periodo": p.periodo, "aprobado_asamblea_id": p.aprobado_asamblea_id}


@router.get("/encuestas")
def listar_encuestas(edificio_id: str, user: User, db: Session = Depends(get_db)):
    from ..operations_models import EncuestaComunidad, RespuestaEncuesta
    edificio(db, user, edificio_id)
    rows = db.execute(
        select(
            EncuestaComunidad,
            func.count(RespuestaEncuesta.id),
            func.avg(RespuestaEncuesta.puntaje),
        )
        .outerjoin(RespuestaEncuesta, RespuestaEncuesta.encuesta_id == EncuestaComunidad.id)
        .where(EncuestaComunidad.edificio_id == edificio_id)
        .group_by(EncuestaComunidad.id)
        .order_by(EncuestaComunidad.id.desc())
        .limit(200)
    ).all()
    return [
        {
            "id": e.id, "titulo": e.titulo, "pregunta": e.pregunta, "activa": e.activa,
            "total_respuestas": int(cnt or 0),
            "indice_satisfaccion": round(float(avg), 2) if cnt and avg is not None else 0.0,
            "creado": e.creado.isoformat() if e.creado else None,
        }
        for e, cnt, avg in rows
    ]


@router.post("/encuestas", status_code=201)
def crear_encuesta(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import EncuestaComunidad
    edificio(db, user, edificio_id, True)
    titulo = str(body.get("titulo") or "").strip()
    pregunta = str(body.get("pregunta") or "").strip()
    if len(titulo) < 3 or len(pregunta) < 5 or len(pregunta) > 400:
        raise HTTPException(422, "Título (>=3) y pregunta (5 a 400 caracteres) requeridos")
    e = EncuestaComunidad(edificio_id=edificio_id, titulo=titulo[:160], pregunta=pregunta[:400])
    db.add(e)
    db.commit()
    return {"id": e.id, "titulo": e.titulo, "pregunta": e.pregunta, "activa": e.activa}


@router.patch("/encuestas/{encuesta_id}")
def actualizar_encuesta(edificio_id: str, encuesta_id: int, body: dict, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import EncuestaComunidad
    edificio(db, user, edificio_id, True)
    e = recurso(db, EncuestaComunidad, edificio_id, encuesta_id)
    if "titulo" in body and body["titulo"] is not None:
        tit = str(body["titulo"]).strip()
        if len(tit) < 3:
            raise HTTPException(422, "Título demasiado corto")
        e.titulo = tit[:160]
    if "pregunta" in body and body["pregunta"] is not None:
        preg = str(body["pregunta"]).strip()
        if len(preg) < 5 or len(preg) > 400:
            raise HTTPException(422, "La pregunta debe tener entre 5 y 400 caracteres")
        e.pregunta = preg
    if "activa" in body:
        e.activa = _bool_val(body["activa"], "activa")
    auditar(db, user, edificio_id, "encuesta.actualizada", e.id, activa=e.activa)
    db.commit()
    return {"id": e.id, "titulo": e.titulo, "pregunta": e.pregunta, "activa": e.activa}


@router.post("/encuestas/{encuesta_id}/responder", status_code=201)
def responder_encuesta(edificio_id: str, encuesta_id: int, body: dict, user: User, db: Session = Depends(get_db)):
    from ..operations_models import EncuestaComunidad, RespuestaEncuesta
    edificio(db, user, edificio_id, True)
    e = recurso(db, EncuestaComunidad, edificio_id, encuesta_id)
    if not e.activa:
        raise HTTPException(409, "Encuesta cerrada")
    puntaje = _int_val(body.get("puntaje"), "puntaje")
    if puntaje < 1 or puntaje > 5:
        raise HTTPException(422, "El puntaje debe estar entre 1 y 5")
    previa = db.scalar(select(RespuestaEncuesta).where(
        RespuestaEncuesta.encuesta_id == e.id, RespuestaEncuesta.residente_id == user.residente_id))
    if previa:
        raise HTTPException(409, "Ya respondiste esta encuesta")
    r = RespuestaEncuesta(
        edificio_id=edificio_id, encuesta_id=e.id, residente_id=user.residente_id,
        puntaje=puntaje, comentario=str(body.get("comentario") or "")[:400],
    )
    db.add(r)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ya respondiste esta encuesta") from None
    return {"id": r.id, "encuesta_id": e.id, "puntaje": r.puntaje}


@router.get("/porteria/ingresos")
def listar_ingresos_porteria(edificio_id: str, user: User, tipo: str | None = None,
                             limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                             db: Session = Depends(get_db)):
    """Historial paginado de entradas y salidas en portería (07.02-07.04, 07.11, 19.21)."""
    from ..operations_models import RegistroPorteria
    edificio(db, user, edificio_id)
    if user.rol == Rol.residente:
        raise HTTPException(403, "Solo conserjería o administración puede consultar el libro de portería")
    q = select(RegistroPorteria).where(RegistroPorteria.edificio_id == edificio_id)
    if tipo:
        q = q.where(RegistroPorteria.tipo == tipo)
    rows = db.scalars(q.order_by(RegistroPorteria.id.desc()).offset(offset).limit(limit)).all()
    return [ficha(r, "id tipo nombre empresa rut unidad_id motivo entrada salida registrado_por") for r in rows]


@router.post("/porteria/ingresos", status_code=201)
def registrar_ingreso_porteria(edificio_id: str, body: dict, user: Staff, db: Session = Depends(get_db)):
    """Registra entrada en portería de proveedor, trabajador o delivery (07.02-07.04)."""
    from ..operations_models import RegistroPorteria
    edificio(db, user, edificio_id, True)
    tipo = str(body.get("tipo") or "").strip().lower()
    if tipo not in ("proveedor", "trabajador", "delivery"):
        raise HTTPException(422, "tipo debe ser 'proveedor', 'trabajador' o 'delivery'")
    nombre = str(body.get("nombre") or "").strip()
    if len(nombre) < 2:
        raise HTTPException(422, "Nombre requerido")
    uid_raw = body.get("unidad_id")
    uid_int = None
    if uid_raw is not None and uid_raw != "":
        uid_int = _int_val(uid_raw, "unidad_id")
        recurso(db, Unidad, edificio_id, uid_int)
    reg = RegistroPorteria(
        edificio_id=edificio_id,
        tipo=tipo,
        nombre=nombre[:120],
        empresa=str(body.get("empresa") or "").strip()[:120],
        rut=str(body.get("rut") or "").strip()[:20],
        unidad_id=uid_int,
        motivo=str(body.get("motivo") or "").strip()[:200],
        registrado_por=user.residente_id,
    )
    db.add(reg)
    db.flush()
    auditar(db, user, edificio_id, "porteria.ingreso", reg.id, clase=tipo, nombre=reg.nombre)
    db.commit()
    return ficha(reg, "id tipo nombre empresa rut unidad_id motivo entrada salida registrado_por")


@router.post("/porteria/ingresos/{registro_id}/salida")
def registrar_salida_porteria(edificio_id: str, registro_id: int, user: Staff, db: Session = Depends(get_db)):
    """Registra salida de un ingreso en portería (07.11)."""
    from ..operations_models import RegistroPorteria
    edificio(db, user, edificio_id, True)
    reg = recurso(db, RegistroPorteria, edificio_id, registro_id)
    if reg.salida is not None:
        raise HTTPException(409, "La salida ya fue registrada")
    reg.salida = utcnow()
    auditar(db, user, edificio_id, "porteria.salida", reg.id)
    db.commit()
    return ficha(reg, "id tipo nombre empresa rut unidad_id motivo entrada salida registrado_por")


@router.get("/proveedores/kpis")
def kpis_proveedores(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Indicadores de desempeño, evaluación y gasto por proveedor (22.08)."""
    edificio(db, user, edificio_id)
    provs = db.scalars(select(Proveedor).where(Proveedor.edificio_id == edificio_id).order_by(Proveedor.nombre).limit(500)).all()
    ordenes = db.scalars(select(OrdenTrabajo).where(OrdenTrabajo.edificio_id == edificio_id).limit(2000)).all()
    salida = []
    for p in provs:
        rel = [o for o in ordenes if o.proveedor_id == p.id]
        terminadas = [o for o in rel if o.estado == "terminada"]
        evals = [o.evaluacion for o in terminadas if o.evaluacion is not None]
        gasto = sum(float(o.presupuesto or 0) for o in terminadas)
        salida.append({
            "proveedor_id": p.id,
            "nombre": p.nombre,
            "servicio": p.servicio,
            "activo": p.activo,
            "ordenes_totales": len(rel),
            "ordenes_terminadas": len(terminadas),
            "evaluacion_promedio": round(sum(evals) / len(evals), 2) if evals else None,
            "gasto_acumulado": round(gasto, 2),
        })
    return salida


@router.get("/cotizaciones")
def listar_cotizaciones(edificio_id: str, user: Admin, incidencia_id: int | None = None,
                        limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                        db: Session = Depends(get_db)):
    """Lista cotizaciones de proveedores paginadas (16.05, 19.21)."""
    from ..operations_models import CotizacionProveedor
    edificio(db, user, edificio_id)
    q = select(CotizacionProveedor).where(CotizacionProveedor.edificio_id == edificio_id)
    if incidencia_id is not None:
        q = q.where(CotizacionProveedor.incidencia_id == incidencia_id)
    return [ficha(c, "id incidencia_id proveedor_id monto plazo_dias detalle estado creado")
            for c in db.scalars(q.order_by(CotizacionProveedor.monto.asc()).offset(offset).limit(limit))]


@router.post("/cotizaciones", status_code=201)
def crear_cotizacion(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Registra una cotización de proveedor para comparar antes de emitir orden de trabajo (16.05)."""
    from decimal import Decimal, InvalidOperation
    from ..operations_models import CotizacionProveedor
    edificio(db, user, edificio_id, True)
    inc_id = _int_val(body.get("incidencia_id"), "incidencia_id")
    prov_id = _int_val(body.get("proveedor_id"), "proveedor_id")
    inc = recurso(db, Incidencia, edificio_id, inc_id)
    prov = recurso(db, Proveedor, edificio_id, prov_id)
    if inc.estado in ("resuelta", "cerrada") or not prov.activo:
        raise HTTPException(409, "La incidencia o el proveedor no admiten cotizaciones")
    monto_raw = body.get("monto")
    if monto_raw is None or isinstance(monto_raw, bool):
        raise HTTPException(422, "Monto inválido")
    try:
        monto = Decimal(str(monto_raw).strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "Monto inválido") from None
    if not monto.is_finite() or monto <= 0 or monto > Decimal("999999999999"):
        raise HTTPException(422, "El monto de cotización debe ser mayor a 0")
    plazo_raw = body.get("plazo_dias")
    plazo = 7 if plazo_raw is None or plazo_raw == "" else _int_val(plazo_raw, "plazo_dias")
    if plazo < 1 or plazo > 3650:
        raise HTTPException(422, "El plazo en días debe estar entre 1 y 3650")
    c = CotizacionProveedor(
        edificio_id=edificio_id,
        incidencia_id=inc_id,
        proveedor_id=prov_id,
        monto=monto.quantize(Decimal("0.01")),
        plazo_dias=plazo,
        detalle=str(body.get("detalle") or "")[:400],
    )
    db.add(c)
    db.flush()
    auditar(db, user, edificio_id, "cotizacion.creada", c.id, proveedor_id=c.proveedor_id, monto=float(c.monto))
    db.commit()
    return ficha(c, "id incidencia_id proveedor_id monto plazo_dias detalle estado creado")


@router.post("/cotizaciones/{cotizacion_id}/seleccionar")
def seleccionar_cotizacion(edificio_id: str, cotizacion_id: int, user: Admin, db: Session = Depends(get_db)):
    """Selecciona la cotización ganadora y descarta las competidoras de la misma incidencia (16.05)."""
    from ..operations_models import CotizacionProveedor
    edificio(db, user, edificio_id, True)
    c = recurso(db, CotizacionProveedor, edificio_id, cotizacion_id)
    for otra in db.scalars(select(CotizacionProveedor).where(
        CotizacionProveedor.edificio_id == edificio_id,
        CotizacionProveedor.incidencia_id == c.incidencia_id,
        CotizacionProveedor.id != c.id,
    )).all():
        otra.estado = "descartada"
    c.estado = "seleccionada"
    auditar(db, user, edificio_id, "cotizacion.seleccionada", c.id, incidencia_id=c.incidencia_id)
    db.commit()
    return ficha(c, "id incidencia_id proveedor_id monto plazo_dias detalle estado creado")


@router.get("/reglamentos")
def listar_reglamentos(edificio_id: str, user: User, db: Session = Depends(get_db)):
    """Lista los reglamentos internos de la comunidad (04.14)."""
    from ..operations_models import ReglamentoInterno
    edificio(db, user, edificio_id)
    q = select(ReglamentoInterno).where(ReglamentoInterno.edificio_id == edificio_id)
    if user.rol not in (Rol.admin, Rol.superadmin):
        q = q.where(ReglamentoInterno.vigente.is_(True))
    rows = db.scalars(q.order_by(ReglamentoInterno.id.desc()).limit(200)).all()
    return [ficha(r, "id titulo version contenido vigente creado_por creado") for r in rows]


@router.post("/reglamentos", status_code=201)
def crear_reglamento(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Publica un reglamento interno versionado (04.14)."""
    from ..operations_models import ReglamentoInterno
    edificio(db, user, edificio_id, True)
    titulo = str(body.get("titulo") or "").strip()
    contenido = str(body.get("contenido") or "").strip()
    if len(titulo) < 3 or len(contenido) < 10:
        raise HTTPException(422, "Título y contenido del reglamento son obligatorios")
    if len(contenido) > 50000:
        raise HTTPException(422, "Contenido del reglamento demasiado extenso (máx. 50.000 caracteres)")
    r = ReglamentoInterno(
        edificio_id=edificio_id,
        titulo=titulo[:160],
        version=str(body.get("version") or "1.0")[:20],
        contenido=contenido,
        vigente=_bool_val(body.get("vigente", True), "vigente", True),
        creado_por=user.residente_id,
    )
    db.add(r)
    db.flush()
    auditar(db, user, edificio_id, "reglamento.creado", r.id, version=r.version)
    db.commit()
    return ficha(r, "id titulo version contenido vigente creado_por creado")


@router.patch("/reglamentos/{reglamento_id}")
def actualizar_reglamento(edificio_id: str, reglamento_id: int, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Actualiza vigencia o contenido de un reglamento interno (04.14)."""
    from ..operations_models import ReglamentoInterno
    edificio(db, user, edificio_id, True)
    r = recurso(db, ReglamentoInterno, edificio_id, reglamento_id)
    limites = {"titulo": (3, 160), "version": (1, 20), "contenido": (10, 50000)}
    for k, (min_len, max_len) in limites.items():
        if k in body and body[k] is not None:
            val = str(body[k]).strip()
            if len(val) < min_len:
                raise HTTPException(422, f"{k} debe tener al menos {min_len} caracteres")
            setattr(r, k, val[:max_len])
    if "vigente" in body:
        r.vigente = _bool_val(body["vigente"], "vigente")
    auditar(db, user, edificio_id, "reglamento.actualizado", r.id, vigente=r.vigente)
    db.commit()
    return ficha(r, "id titulo version contenido vigente creado_por creado")
