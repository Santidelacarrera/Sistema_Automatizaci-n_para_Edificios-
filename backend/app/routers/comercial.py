"""Gestión comercial interna: no procesa pagos ni emite documentos tributarios."""
from datetime import date
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..commercial_models import ClienteSaaS, CobroSaaS, MensajeSoporte, PlanComercial, Suscripcion, TicketSoporte
from ..config import hoy_local, settings, utcnow
from ..db import get_db
from ..models import Edificio, Rol
from ..operation_schemas import ActivoIn, Entrada
from ..services.commercial import uso
from ..services.notifications import administradores, notificar
from ..validacion import email_valido, rut_normalizar, rut_valido
from .gestion import Global
from .operaciones import Admin, auditar, edificio, ficha, recurso

router = APIRouter(tags=["comercial-y-soporte"])
PLAN = "id nombre precio_mensual max_unidades max_residentes max_dispositivos activo"
SUB = "edificio_id cliente_id plan_id estado vigente_hasta version"
COBRO = "id edificio_id cliente_id plan_id periodo monto vencimiento estado referencia creado"
TICKET = "id edificio_id autor_id titulo estado creado actualizado"


class ClienteIn(Entrada):
    nombre: str = Field(min_length=2, max_length=160)
    rut: str = Field(min_length=3, max_length=15)
    contacto: str = Field(min_length=3, max_length=160)


class PlanIn(Entrada):
    nombre: str = Field(min_length=3, max_length=100)
    precio_mensual: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    max_unidades: int = Field(ge=1, le=100000)
    max_residentes: int = Field(ge=1, le=1000000)
    max_dispositivos: int = Field(ge=0, le=10000)


class SuscripcionIn(Entrada):
    cliente_id: int
    plan_id: int
    estado: Literal["prueba", "activa", "suspendida", "cancelada"]
    vigente_hasta: date
    version: int = Field(ge=0)
    motivo: str = Field(min_length=10, max_length=500)


class CobroIn(Entrada):
    periodo: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    vencimiento: date


class ResolverCobro(Entrada):
    estado: Literal["pagado", "anulado"]
    referencia: str = Field(min_length=3, max_length=120)
    motivo: str = Field(min_length=10, max_length=500)


class TicketIn(Entrada):
    titulo: str = Field(min_length=3, max_length=160)
    texto: str = Field(min_length=3, max_length=6000)


class RespuestaIn(Entrada):
    texto: str = Field(min_length=3, max_length=6000)
    estado: Literal["abierto", "en_progreso", "resuelto"]


@router.get("/saas/clientes")
def clientes(user: Global, db: Session = Depends(get_db)):
    return [ficha(c, "id nombre rut contacto creado") for c in db.scalars(select(ClienteSaaS).order_by(ClienteSaaS.id).limit(1000))]


@router.post("/saas/clientes", status_code=201)
def crear_cliente(body: ClienteIn, user: Global, db: Session = Depends(get_db)):
    if not rut_valido(body.rut) or not email_valido(body.contacto):
        raise HTTPException(422, "RUT o correo de contacto inválido")
    c = ClienteSaaS(**{**body.model_dump(), "rut": rut_normalizar(body.rut)})
    db.add(c)
    db.flush()
    auditar(db, user, "__saas__", "saas.cliente_creado", c.id)
    db.commit()
    return ficha(c, "id nombre rut contacto creado")


@router.get("/saas/planes")
def planes(user: Global, db: Session = Depends(get_db)):
    return [ficha(p, PLAN) for p in db.scalars(select(PlanComercial).order_by(PlanComercial.id).limit(200))]


@router.post("/saas/planes", status_code=201)
def crear_plan(body: PlanIn, user: Global, db: Session = Depends(get_db)):
    p = PlanComercial(**body.model_dump())
    db.add(p)
    db.flush()
    auditar(db, user, "__saas__", "saas.plan_creado", p.id)
    db.commit()
    return ficha(p, PLAN)


@router.patch("/saas/planes/{plan_id}")
def disponibilidad_plan(plan_id: int, body: ActivoIn, user: Global, db: Session = Depends(get_db)):
    p = db.scalar(select(PlanComercial).where(PlanComercial.id == plan_id).with_for_update())
    if not p:
        raise HTTPException(404, "Plan no existe")
    # Los precios y límites son inmutables: nuevas condiciones requieren otro plan y cambio auditado de contrato.
    p.activo = body.activo
    auditar(db, user, "__saas__", "saas.plan_disponibilidad", p.id, activo=p.activo)
    db.commit()
    return ficha(p, PLAN)


def resumen_sub(db, eid):
    s = db.get(Suscripcion, eid)
    return {"edificio_id": eid, "uso": uso(db, eid), "contrato": ficha(s, SUB) if s else None,
            "plan": ficha(db.get(PlanComercial, s.plan_id), PLAN) if s else None,
            "vigente": bool(s and s.estado in ("prueba", "activa") and s.vigente_hasta >= hoy_local())}


@router.get("/saas/suscripciones")
def suscripciones(user: Global, db: Session = Depends(get_db)):
    from ..models import Residente, Unidad
    from ..operations_models import Dispositivo
    eids = db.scalars(select(Edificio.id).order_by(Edificio.id).limit(1000)).all()
    if not eids:
        return []
    u_cnt = dict(db.execute(select(Unidad.edificio_id, func.count(Unidad.id)).where(
        Unidad.edificio_id.in_(eids)).group_by(Unidad.edificio_id)).all())
    r_cnt = dict(db.execute(select(Residente.edificio_id, func.count(Residente.id)).where(
        Residente.edificio_id.in_(eids)).group_by(Residente.edificio_id)).all())
    d_cnt = dict(db.execute(select(Dispositivo.edificio_id, func.count(Dispositivo.id)).where(
        Dispositivo.edificio_id.in_(eids)).group_by(Dispositivo.edificio_id)).all())
    subs = {s.edificio_id: s for s in db.scalars(select(Suscripcion).where(Suscripcion.edificio_id.in_(eids))).all()}
    plan_ids = {s.plan_id for s in subs.values()}
    planes = {p.id: p for p in db.scalars(select(PlanComercial).where(PlanComercial.id.in_(plan_ids))).all()} if plan_ids else {}
    hoy = hoy_local()
    salida = []
    for eid in eids:
        s = subs.get(eid)
        p = planes.get(s.plan_id) if s else None
        salida.append({
            "edificio_id": eid,
            "uso": {
                "unidades": int(u_cnt.get(eid, 0) or 0),
                "residentes": int(r_cnt.get(eid, 0) or 0),
                "dispositivos": int(d_cnt.get(eid, 0) or 0),
            },
            "contrato": ficha(s, SUB) if s else None,
            "plan": ficha(p, PLAN) if p else None,
            "vigente": bool(s and s.estado in ("prueba", "activa") and s.vigente_hasta >= hoy),
        })
    return salida


@router.get("/edificios/{edificio_id}/suscripcion")
def mi_suscripcion(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    return resumen_sub(db, edificio_id)


@router.put("/saas/suscripciones/{edificio_id}")
def contratar(edificio_id: str, body: SuscripcionIn, user: Global, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    p = db.scalar(select(PlanComercial).where(PlanComercial.id == body.plan_id).with_for_update())
    s = db.get(Suscripcion, edificio_id)
    if not p or (not p.activo and (not s or s.plan_id != p.id)) or not db.get(ClienteSaaS, body.cliente_id):
        raise HTTPException(422, "Cliente o plan activo no existe")
    if body.version != (s.version if s else 0):
        raise HTTPException(409, "El contrato cambió; recargue antes de guardar")
    if body.estado in ("activa", "prueba") and body.vigente_hasta < hoy_local():
        raise HTTPException(422, "La vigencia no puede finalizar en el pasado")
    if any(valor > getattr(p, "max_" + nombre) for nombre, valor in uso(db, edificio_id).items()):
        raise HTTPException(409, "El uso actual supera los límites del plan elegido")
    if not s:
        s = Suscripcion(edificio_id=edificio_id, version=0)
        db.add(s)
    for k in ("cliente_id", "plan_id", "estado", "vigente_hasta"):
        setattr(s, k, getattr(body, k))
    s.version += 1
    auditar(db, user, edificio_id, "saas.suscripcion_configurada", edificio_id,
            motivo=body.motivo, estado=s.estado, plan_id=s.plan_id, version=s.version)
    db.commit()
    return resumen_sub(db, edificio_id)


@router.get("/saas/cobros")
def cobros(user: Global, antes: int | None = None, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    q = select(CobroSaaS)
    if antes is not None:
        q = q.where(CobroSaaS.id < antes)
    return [ficha(c, COBRO) for c in db.scalars(q.order_by(CobroSaaS.id.desc()).limit(limit))]


@router.post("/saas/suscripciones/{edificio_id}/cobros", status_code=201)
def emitir_cobro(edificio_id: str, body: CobroIn, user: Global, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    s = db.get(Suscripcion, edificio_id)
    if not s or s.estado != "activa" or s.vigente_hasta < hoy_local():
        raise HTTPException(409, "Se requiere una suscripción activa y vigente")
    tz_local = ZoneInfo(settings.zona_horaria)
    creado_local = (s.creado.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz_local) if s.creado.tzinfo is None else s.creado.astimezone(tz_local))
    if not creado_local.strftime("%Y-%m") <= body.periodo <= s.vigente_hasta.strftime("%Y-%m"):
        raise HTTPException(422, "Período fuera de la vigencia contratada")
    anterior = db.scalar(select(CobroSaaS).where(
        CobroSaaS.edificio_id == edificio_id,
        CobroSaaS.periodo == body.periodo,
        CobroSaaS.estado != "anulado",
    ))
    if anterior:
        if anterior.vencimiento != body.vencimiento:
            raise HTTPException(409, "El período ya tiene un cobro con otro vencimiento")
        return ficha(anterior, COBRO)
    p = db.get(PlanComercial, s.plan_id)
    c = CobroSaaS(edificio_id=edificio_id, cliente_id=s.cliente_id, plan_id=s.plan_id,
                 monto=p.precio_mensual, **body.model_dump())
    db.add(c)
    db.flush()
    auditar(db, user, edificio_id, "saas.cobro_emitido", c.id)
    db.commit()
    return ficha(c, COBRO)


@router.post("/saas/cobros/{cobro_id}/resolver")
def resolver_cobro(cobro_id: int, body: ResolverCobro, user: Global, db: Session = Depends(get_db)):
    c = db.scalar(select(CobroSaaS).where(CobroSaaS.id == cobro_id).with_for_update())
    if not c:
        raise HTTPException(404, "Cobro no existe")
    if c.estado != "pendiente":
        if (c.estado, c.referencia) == (body.estado, body.referencia):
            return ficha(c, COBRO)
        raise HTTPException(409, "Cobro ya resuelto; no se puede reescribir")
    c.estado, c.referencia = body.estado, body.referencia
    auditar(db, user, c.edificio_id, "saas.cobro_" + c.estado, c.id, motivo=body.motivo, referencia=body.referencia)
    db.commit()
    return ficha(c, COBRO)


@router.get("/saas/metricas")
def metricas(user: Global, db: Session = Depends(get_db)):
    estados = dict(db.execute(select(Suscripcion.estado, func.count()).group_by(Suscripcion.estado)).all())
    mrr = db.scalar(select(func.coalesce(func.sum(PlanComercial.precio_mensual), 0)).join(
        Suscripcion, Suscripcion.plan_id == PlanComercial.id).where(Suscripcion.estado == "activa", Suscripcion.vigente_hasta >= hoy_local()))
    return {"clientes": db.scalar(select(func.count(ClienteSaaS.id))),
            "edificios": db.scalar(select(func.count(Edificio.id))), "suscripciones": estados,
            "ingreso_mensual_contratado": mrr, "tickets_abiertos": db.scalar(select(func.count(TicketSoporte.id)).where(
                TicketSoporte.estado != "resuelto"))}


@router.get("/saas/soporte")
def soporte_global(user: Global, antes: int | None = None, db: Session = Depends(get_db)):
    q = select(TicketSoporte)
    if antes is not None:
        q = q.where(TicketSoporte.id < antes)
    return [ficha(t, TICKET) for t in db.scalars(q.order_by(TicketSoporte.id.desc()).limit(200))]


@router.get("/edificios/{edificio_id}/soporte")
def soporte(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    return [ficha(t, TICKET) for t in db.scalars(select(TicketSoporte).where(
        TicketSoporte.edificio_id == edificio_id).order_by(TicketSoporte.id.desc()).limit(200))]


@router.get("/saas/organizaciones")
def listar_organizaciones(user: Global, db: Session = Depends(get_db)):
    """Lista organizaciones SaaS y cantidad de miembros (24.03)."""
    from ..operations_models import MiembroOrganizacion, Organizacion
    orgs = db.scalars(select(Organizacion).order_by(Organizacion.id.desc()).limit(200)).all()
    conteo = dict(db.execute(
        select(MiembroOrganizacion.organizacion_id, func.count(MiembroOrganizacion.id))
        .group_by(MiembroOrganizacion.organizacion_id)
    ).all())
    return [{"id": o.id, "nombre": o.nombre, "slug": o.slug, "activo": o.activo, "miembros": conteo.get(o.id, 0)} for o in orgs]


@router.post("/saas/organizaciones", status_code=201)
def crear_organizacion(body: dict, user: Global, db: Session = Depends(get_db)):
    """Crea una organización SaaS con slug único (24.03)."""
    import re
    from ..operations_models import Organizacion
    raw_nombre, raw_slug = body.get("nombre"), body.get("slug")
    if not isinstance(raw_nombre, str) or not isinstance(raw_slug, str):
        raise HTTPException(422, "nombre y slug alfanumérico válido son obligatorios")
    nombre = raw_nombre.strip()
    slug = raw_slug.strip().lower()
    if len(nombre) < 2 or not re.fullmatch(r"[a-z0-9-]{2,60}", slug):
        raise HTTPException(422, "nombre y slug alfanumérico válido son obligatorios")
    if db.scalar(select(Organizacion).where(Organizacion.slug == slug)):
        raise HTTPException(409, "Slug de organización ya existe")
    org = Organizacion(nombre=nombre[:160], slug=slug[:60])
    db.add(org)
    db.flush()
    auditar(db, user, "__saas__", "saas.organizacion_creada", org.id, slug=org.slug)
    db.commit()
    return {"id": org.id, "nombre": org.nombre, "slug": org.slug, "activo": org.activo}


@router.post("/saas/organizaciones/{org_id}/miembros", status_code=201)
def agregar_miembro_organizacion(org_id: int, body: dict, user: Global, db: Session = Depends(get_db)):
    """Agrega un miembro con rol interno a una organización SaaS (24.03)."""
    from ..operations_models import MiembroOrganizacion, Organizacion
    org = db.scalar(select(Organizacion).where(Organizacion.id == org_id).with_for_update())
    if not org:
        raise HTTPException(404, "Organización no existe")
    if not org.activo:
        raise HTTPException(409, "Organización inactiva")
    raw_email = body.get("email")
    raw_rol = body.get("rol", "gestor")
    if not isinstance(raw_email, str) or not isinstance(raw_rol, str):
        raise HTTPException(422, "Email o rol de organización inválido")
    email = raw_email.strip().lower()
    rol = raw_rol.strip().lower()
    if not email_valido(email) or rol not in ("propietario", "gestor", "lectura"):
        raise HTTPException(422, "Email o rol de organización inválido")
    if db.scalar(select(MiembroOrganizacion).where(MiembroOrganizacion.organizacion_id == org.id, MiembroOrganizacion.email == email)):
        raise HTTPException(409, "Miembro ya registrado en la organización")
    m = MiembroOrganizacion(organizacion_id=org.id, email=email[:160], rol=rol)
    db.add(m)
    db.flush()
    auditar(db, user, "__saas__", "saas.organizacion_miembro", m.id, organizacion_id=org.id, rol=m.rol)
    db.commit()
    return {"id": m.id, "organizacion_id": m.organizacion_id, "email": m.email, "rol": m.rol}


@router.post("/saas/onboarding", status_code=201)
def onboarding_edificio(body: dict, user: Global, db: Session = Depends(get_db)):
    """Onboarding atómico de nuevo edificio, unidades iniciales y administrador (24.05)."""
    import hashlib
    import re
    import secrets
    from ..models import Residente, Rol, Unidad
    from ..security import hash_clave_dispositivo, hash_password
    for req_str in ("edificio_id", "nombre", "admin_email"):
        if not isinstance(body.get(req_str), str):
            raise HTTPException(422, "Datos de onboarding incompletos, repetidos o inválidos")
    ed_id = body["edificio_id"].strip().lower()
    nombre_ed = body["nombre"].strip()
    admin_email = body["admin_email"].strip().lower()
    raw_nombre_adm = body.get("admin_nombre")
    if raw_nombre_adm is None:
        admin_nombre = "Administrador"
    elif isinstance(raw_nombre_adm, str):
        admin_nombre = raw_nombre_adm.strip() or "Administrador"
    else:
        raise HTTPException(422, "Nombre del administrador inválido")
    if len(admin_nombre) < 2:
        raise HTTPException(422, "Nombre del administrador inválido")
    pw_entrada = body.get("admin_password")
    generada = False
    if pw_entrada is not None and pw_entrada != "":
        if not isinstance(pw_entrada, str):
            raise HTTPException(422, "La contraseña del administrador debe ser texto válido")
        admin_pw = pw_entrada
        if not admin_pw.strip() or len(admin_pw) < 8 or len(admin_pw) > 1024:
            raise HTTPException(422, "La contraseña del administrador debe tener al menos 8 caracteres")
    else:
        admin_pw = secrets.token_urlsafe(14)
        generada = True
    unidades_in = body["unidades"] if "unidades" in body else ["101", "102"]
    if not isinstance(unidades_in, list):
        raise HTTPException(422, "unidades debe ser una lista")
    unidades_limpias = [u.strip() for u in unidades_in if isinstance(u, str) and 1 <= len(u.strip()) <= 20]
    if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,39}", ed_id) or len(nombre_ed) < 2
            or not email_valido(admin_email)
            or not (1 <= len(unidades_limpias) <= 2000)
            or len(unidades_limpias) != len(unidades_in)
            or len(set(unidades_limpias)) != len(unidades_limpias)):
        raise HTTPException(422, "Datos de onboarding incompletos, repetidos o inválidos")
    if db.get(Edificio, ed_id):
        raise HTTPException(409, "Edificio ya existe")
    raw_rut = body.get("admin_rut")
    if raw_rut is not None and not isinstance(raw_rut, str):
        raise HTTPException(422, "RUT del administrador inválido")
    admin_rut_raw = (raw_rut or "").strip()
    if admin_rut_raw:
        if not rut_valido(admin_rut_raw):
            raise HTTPException(422, "RUT del administrador inválido")
        admin_rut = rut_normalizar(admin_rut_raw)
    else:
        admin_rut = "11111111-1"
    ed = Edificio(id=ed_id[:40], nombre=nombre_ed[:120], device_api_key=hash_clave_dispositivo(secrets.token_urlsafe(24)))
    db.add(ed)
    db.flush()
    n_u = len(unidades_limpias)
    coef_base = (Decimal("1") / Decimal(n_u)).quantize(Decimal("0.000001"))
    resto_coef = Decimal("1") - coef_base * n_u
    primera_u = None
    ed_hash = hashlib.sha256(ed.id.encode("utf-8")).hexdigest()[:6].upper()
    usados_codigos: set[str] = set()
    for idx, num in enumerate(unidades_limpias, start=1):
        cod = f"CC-{ed_hash}-{num}"[:30]
        if cod in usados_codigos or db.scalar(select(Unidad.id).where(Unidad.codigo_cobro == cod)):
            cod = f"CC-{ed_hash}-{idx}-{num}"[:30]
        while cod in usados_codigos or db.scalar(select(Unidad.id).where(Unidad.codigo_cobro == cod)):
            cod = f"CC-{ed_hash}-{idx}-{secrets.token_hex(2).upper()}"[:30]
        usados_codigos.add(cod)
        coef_u = float(coef_base + (resto_coef if idx == n_u else Decimal("0")))
        u = Unidad(edificio_id=ed.id, numero=num, coeficiente=coef_u, codigo_cobro=cod)
        db.add(u)
        db.flush()
        if primera_u is None:
            primera_u = u
    adm = Residente(
        edificio_id=ed.id, unidad_id=primera_u.id, nombre=admin_nombre[:120],
        rut=admin_rut[:20],
        email=admin_email[:160], rol=Rol.admin, password_hash=hash_password(admin_pw),
    )
    db.add(adm)
    db.flush()
    auditar(db, user, ed.id, "saas.onboarding", ed.id, unidades=len(unidades_limpias))
    db.commit()
    resp = {"edificio_id": ed.id, "unidades_creadas": len(unidades_limpias), "admin_email": adm.email}
    if generada:
        resp["admin_password_generada"] = admin_pw
    return resp


@router.get("/saas/errores")
def listar_errores_ops(user: Global, limit: int = 50, offset: int = 0, db: Session = Depends(get_db)):
    """Consulta paginada del registro centralizado de errores (24.10, 19.21)."""
    from ..operations_models import ErrorLog
    rows = db.scalars(
        select(ErrorLog).order_by(ErrorLog.id.desc()).offset(max(0, offset)).limit(min(200, max(1, limit)))
    ).all()
    return [
        {"id": e.id, "metodo": e.metodo, "ruta": e.ruta, "mensaje": e.mensaje,
         "creado": e.creado.isoformat() + "Z" if e.creado else None}
        for e in rows
    ]


@router.post("/edificios/{edificio_id}/soporte", status_code=201)
def nuevo_ticket(edificio_id: str, body: TicketIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    t = TicketSoporte(edificio_id=edificio_id, autor_id=user.residente_id, titulo=body.titulo)
    db.add(t)
    db.flush()
    db.add(MensajeSoporte(ticket_id=t.id, edificio_id=edificio_id, autor_id=user.residente_id, texto=body.texto))
    auditar(db, user, edificio_id, "soporte.creado", t.id)
    db.commit()
    return ficha(t, TICKET)


@router.get("/edificios/{edificio_id}/soporte/{ticket_id}")
def detalle_ticket(edificio_id: str, ticket_id: int, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    t = recurso(db, TicketSoporte, edificio_id, ticket_id)
    return {**ficha(t, TICKET), "mensajes": [ficha(m, "id autor_id texto creado") for m in db.scalars(select(
        MensajeSoporte).where(MensajeSoporte.ticket_id == ticket_id).order_by(MensajeSoporte.id).limit(200))]}


@router.post("/edificios/{edificio_id}/soporte/{ticket_id}/mensajes", status_code=201)
def responder_ticket(edificio_id: str, ticket_id: int, body: RespuestaIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    t = recurso(db, TicketSoporte, edificio_id, ticket_id)
    if user.rol != Rol.superadmin and body.estado == "en_progreso":
        raise HTTPException(403, "Sólo soporte puede marcar la atención en progreso")
    t.estado, t.actualizado = body.estado, utcnow()
    m = MensajeSoporte(ticket_id=t.id, edificio_id=edificio_id, autor_id=user.residente_id, texto=body.texto)
    db.add(m)
    db.flush()
    auditar(db, user, edificio_id, "soporte.respondido", t.id, estado=t.estado)
    if user.rol == Rol.superadmin:
        notificar(db, edificio_id, administradores(db, edificio_id), "Respuesta de soporte", t.titulo, clave=f"soporte:{m.id}")
    db.commit()
    return {"id": m.id, "estado": t.estado}
