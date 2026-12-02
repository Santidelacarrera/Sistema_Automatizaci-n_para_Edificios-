"""Consultas comunitarias trazables. No certifica validez jurídica de una votación."""
from datetime import date as dt_date
import hashlib
import re
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import utcnow
from ..db import get_db
from ..models import Residente, Rol, Unidad
from ..operation_schemas import ActaIn, AsambleaIn, Entrada, ParticipanteIn, VotoIn
from ..operations_models import Asamblea, ParticipanteAsamblea, Voto
from ..services.notifications import notificar
from .operaciones import Admin, User, auditar, edificio, ficha, recurso

router = APIRouter(prefix="/edificios/{edificio_id}/asambleas", tags=["asambleas"])
CAMPOS = "id titulo agenda fecha estado opciones acta cerrada"


@router.post("", status_code=201)
def crear(edificio_id: str, body: AsambleaIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    a = Asamblea(edificio_id=edificio_id, creado_por=user.residente_id, **body.model_dump())
    db.add(a)
    db.flush()
    auditar(db, user, edificio_id, "asamblea.creada", a.id)
    db.commit()
    return ficha(a, CAMPOS)


@router.get("")
def listar(edificio_id: str, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    q = select(Asamblea).where(Asamblea.edificio_id == edificio_id)
    if user.rol not in (Rol.admin, Rol.superadmin):
        q = q.where(Asamblea.estado != "borrador")
    return [ficha(a, CAMPOS) for a in db.scalars(q.order_by(Asamblea.id.desc()).limit(100))]


@router.post("/{asamblea_id}/participantes", status_code=201)
def participante(edificio_id: str, asamblea_id: int, body: ParticipanteIn, user: Admin,
                 db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if a.estado != "borrador":
        raise HTTPException(409, "El padrón queda fijado al abrir la votación")
    r = recurso(db, Residente, edificio_id, body.residente_id)
    if not r.activo or r.rol not in (Rol.residente, Rol.admin):
        raise HTTPException(422, "Seleccione un residente activo autorizado para representar su unidad")
    if db.scalar(select(ParticipanteAsamblea.id).where(ParticipanteAsamblea.asamblea_id == a.id,
                                                      ParticipanteAsamblea.unidad_id == r.unidad_id)):
        raise HTTPException(409, "La unidad ya tiene representante")
    u = recurso(db, Unidad, edificio_id, r.unidad_id)
    p = ParticipanteAsamblea(edificio_id=edificio_id, asamblea_id=a.id, unidad_id=u.id,
                             residente_id=r.id, coeficiente=u.coeficiente)
    db.add(p)
    db.flush()
    auditar(db, user, edificio_id, "asamblea.participante", a.id, participante_id=p.id)
    db.commit()
    return {"id": p.id}


@router.post("/{asamblea_id}/abrir")
def abrir(edificio_id: str, asamblea_id: int, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if a.estado != "borrador":
        raise HTTPException(409, "La asamblea ya fue abierta")
    ids = db.scalars(select(ParticipanteAsamblea.residente_id).where(ParticipanteAsamblea.asamblea_id == a.id)).all()
    if not ids:
        raise HTTPException(422, "Agregue representantes antes de abrir la votación")
    a.estado = "abierta"
    notificar(db, edificio_id, db.scalars(select(Residente).where(Residente.id.in_(ids))).all(),
              "Convocatoria de asamblea", a.titulo, clave=f"asamblea:{a.id}:abierta")
    auditar(db, user, edificio_id, "asamblea.abierta", a.id)
    db.commit()
    return ficha(a, CAMPOS)


def mi_participacion(db, eid, aid, user):
    p = db.scalar(select(ParticipanteAsamblea).where(ParticipanteAsamblea.edificio_id == eid,
        ParticipanteAsamblea.asamblea_id == aid, ParticipanteAsamblea.residente_id == user.residente_id))
    if not p:
        raise HTTPException(403, "No figura en el padrón autorizado")
    return p


@router.post("/{asamblea_id}/asistencia")
def asistencia(edificio_id: str, asamblea_id: int, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if a.estado != "abierta":
        raise HTTPException(409, "Asamblea no abierta")
    p = mi_participacion(db, edificio_id, a.id, user)
    p.presente = True
    auditar(db, user, edificio_id, "asamblea.asistencia", a.id, participante_id=p.id)
    db.commit()
    return {"presente": True}


@router.post("/{asamblea_id}/votos", status_code=201)
def votar(edificio_id: str, asamblea_id: int, body: VotoIn, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    a = db.scalar(select(Asamblea).where(Asamblea.id == asamblea_id, Asamblea.edificio_id == edificio_id).with_for_update())
    if not a:
        raise HTTPException(404, "Asamblea no existe en este edificio")
    if a.estado != "abierta":
        raise HTTPException(409, "La votación no está abierta")
    p = mi_participacion(db, edificio_id, a.id, user)
    if not p.presente:
        raise HTTPException(409, "Confirme asistencia antes de votar")
    if body.opcion < 0 or body.opcion >= len(a.opciones):
        raise HTTPException(422, "Opción no existe")
    if db.scalar(select(Voto.id).where(Voto.participante_id == p.id)):
        raise HTTPException(409, "El representante ya votó")
    recibo = hashlib.sha256(f"{a.id}:{p.id}:{body.opcion}:{secrets.token_hex(32)}".encode()).hexdigest()
    v = Voto(edificio_id=edificio_id, asamblea_id=a.id, participante_id=p.id, opcion=body.opcion, recibo=recibo)
    db.add(v)
    auditar(db, user, edificio_id, "asamblea.voto", a.id, recibo=recibo)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "El representante ya votó") from None
    return {"recibo": recibo}


@router.post("/{asamblea_id}/cerrar")
def cerrar(edificio_id: str, asamblea_id: int, body: ActaIn, user: Admin, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id, True)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if a.estado != "abierta":
        raise HTTPException(409, "Asamblea no abierta")
    a.estado, a.acta, a.cerrada = "cerrada", body.acta, utcnow()
    auditar(db, user, edificio_id, "asamblea.cerrada", a.id)
    db.commit()
    return ficha(a, CAMPOS)


@router.get("/informe-comite")
def informe_comite(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Informe ejecutivo consolidado para el comité de administración (11.12)."""
    from ..models import Cargo, Pago
    from ..operations_models import CompromisoAsamblea, Incidencia
    ed = edificio(db, user, edificio_id)
    asambleas_total = db.scalar(select(func.count(Asamblea.id)).where(Asamblea.edificio_id == edificio_id)) or 0
    ultima_asamblea = db.scalar(
        select(Asamblea).where(Asamblea.edificio_id == edificio_id).order_by(Asamblea.id.desc()).limit(1)
    )
    comp_cumplidos, comp_pendientes = db.execute(
        select(
            func.coalesce(func.sum(case((CompromisoAsamblea.estado == "cumplido", 1), else_=0)), 0),
            func.coalesce(func.sum(case((CompromisoAsamblea.estado != "cumplido", 1), else_=0)), 0),
        ).where(CompromisoAsamblea.edificio_id == edificio_id)
    ).one()
    incidencias_abiertas = db.scalar(select(func.count(Incidencia.id)).where(
        Incidencia.edificio_id == edificio_id, Incidencia.estado.not_in(["resuelta", "cerrada"]),
    )) or 0
    deuda = float(db.scalar(select(func.coalesce(func.sum(Cargo.saldo), 0)).where(Cargo.edificio_id == edificio_id)) or 0)
    recaudado = float(db.scalar(select(func.coalesce(func.sum(Pago.monto), 0)).where(
        Pago.edificio_id == edificio_id, Pago.conciliado.is_(True), Pago.revertido.is_(False), Pago.duplicado_de_id.is_(None),
    )) or 0)
    return {
        "edificio": ed.nombre,
        "asambleas_total": int(asambleas_total),
        "ultima_asamblea": ficha(ultima_asamblea, CAMPOS) if ultima_asamblea else None,
        "compromisos_pendientes": int(comp_pendientes or 0),
        "compromisos_cumplidos": int(comp_cumplidos or 0),
        "incidencias_abiertas": incidencias_abiertas,
        "deuda_pendiente": round(deuda, 2),
        "recaudado_acumulado": round(recaudado, 2),
    }


@router.get("/informe-comite.pdf")
def informe_comite_pdf(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Versión PDF del informe ejecutivo para el comité de administración (11.12)."""
    from fastapi.responses import Response
    from ..services.reports import pdf
    datos = informe_comite(edificio_id, user, db)
    filas = [
        ["Asambleas registradas", str(datos["asambleas_total"])],
        ["Compromisos pendientes", str(datos["compromisos_pendientes"])],
        ["Compromisos cumplidos", str(datos["compromisos_cumplidos"])],
        ["Incidencias abiertas", str(datos["incidencias_abiertas"])],
        ["Deuda pendiente", f"CLP {datos['deuda_pendiente']:,.2f}"],
        ["Recaudado acumulado", f"CLP {datos['recaudado_acumulado']:,.2f}"],
    ]
    data = pdf("Informe para el Comité", datos["edificio"], ["Indicador", "Valor"], filas,
               ["Resumen ejecutivo de gobernanza, mantenimiento y cobranza."])
    nombre_seguro = re.sub(r"[^A-Za-z0-9_-]", "_", edificio_id)[:40] or "edificio"
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="informe-comite-{nombre_seguro}.pdf"',
                             "Cache-Control": "no-store"})


@router.get("/{asamblea_id}")
def detalle(edificio_id: str, asamblea_id: int, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    admin = user.rol in (Rol.admin, Rol.superadmin)
    if a.estado == "borrador" and not admin:
        raise HTTPException(404, "Asamblea no publicada")
    from decimal import Decimal
    ps = db.scalars(select(ParticipanteAsamblea).where(
        ParticipanteAsamblea.edificio_id == edificio_id, ParticipanteAsamblea.asamblea_id == a.id)).all()
    votos = db.scalars(select(Voto).where(Voto.edificio_id == edificio_id, Voto.asamblea_id == a.id)).all()
    pesos = {p.id: Decimal(str(p.coeficiente)) for p in ps}
    resultados = [{"opcion": op, "votos": sum(v.opcion == idx for v in votos),
                   "coeficiente": float(round(sum((pesos[v.participante_id] for v in votos if v.opcion == idx), Decimal("0")), 4))}
                  for idx, op in enumerate(a.opciones)] if a.estado == "cerrada" else None
    propio = next((p for p in ps if p.residente_id == user.residente_id), None)
    voto = next((v for v in votos if propio and v.participante_id == propio.id), None)
    return {**ficha(a, CAMPOS), "resultados": resultados, "participantes": len(ps),
            "asistentes": sum(p.presente for p in ps), "puede_votar": bool(propio and propio.presente and not voto and a.estado == "abierta"),
            "en_padron": propio is not None, "presente": bool(propio and propio.presente),
            "mi_recibo": voto.recibo if voto else None,
            "padron": [ficha(p, "residente_id unidad_id coeficiente presente") for p in ps] if admin else [],
            "validez_juridica_verificada": False}


class CompromisoIn(Entrada):
    titulo: str = Field(min_length=3, max_length=160)
    responsable_id: int | None = Field(None, ge=1, le=2147483647)
    vencimiento: dt_date | None = None
    notas: str = Field("", max_length=500)


class CompromisoPatch(Entrada):
    estado: Literal["pendiente", "en_progreso", "cumplido"] | None = None
    notas: str | None = Field(None, max_length=500)


@router.get("/{asamblea_id}/compromisos")
def listar_compromisos(edificio_id: str, asamblea_id: int, user: User, db: Session = Depends(get_db)):
    from ..operations_models import CompromisoAsamblea
    edificio(db, user, edificio_id)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if a.estado == "borrador" and user.rol not in (Rol.admin, Rol.superadmin):
        raise HTTPException(404, "Asamblea no publicada")
    return [ficha(c, "id asamblea_id titulo responsable_id vencimiento estado notas creado")
            for c in db.scalars(select(CompromisoAsamblea).where(
                CompromisoAsamblea.edificio_id == edificio_id, CompromisoAsamblea.asamblea_id == a.id)
                .order_by(CompromisoAsamblea.id).limit(200))]


@router.post("/{asamblea_id}/compromisos", status_code=201)
def crear_compromiso(edificio_id: str, asamblea_id: int, body: CompromisoIn, user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import CompromisoAsamblea
    edificio(db, user, edificio_id, True)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if body.responsable_id is not None:
        resp_r = recurso(db, Residente, edificio_id, body.responsable_id)
        if not resp_r.activo:
            raise HTTPException(422, "El responsable debe ser un residente activo")
    c = CompromisoAsamblea(edificio_id=edificio_id, asamblea_id=a.id, titulo=body.titulo,
                           responsable_id=body.responsable_id, vencimiento=body.vencimiento,
                           notas=body.notas)
    db.add(c)
    db.flush()
    auditar(db, user, edificio_id, "asamblea.compromiso_creado", a.id, compromiso_id=c.id)
    db.commit()
    return ficha(c, "id asamblea_id titulo responsable_id vencimiento estado notas creado")


@router.patch("/{asamblea_id}/compromisos/{compromiso_id}")
def actualizar_compromiso(edificio_id: str, asamblea_id: int, compromiso_id: int, body: CompromisoPatch,
                          user: Admin, db: Session = Depends(get_db)):
    from ..operations_models import CompromisoAsamblea
    edificio(db, user, edificio_id, True)
    recurso(db, Asamblea, edificio_id, asamblea_id)
    c = recurso(db, CompromisoAsamblea, edificio_id, compromiso_id)
    if c.asamblea_id != asamblea_id:
        raise HTTPException(404, "Compromiso no pertenece a esta asamblea")
    if body.estado is not None:
        c.estado = body.estado
    if body.notas is not None:
        c.notas = body.notas
    auditar(db, user, edificio_id, "asamblea.compromiso_actualizado", asamblea_id,
            compromiso_id=c.id, estado=c.estado)
    db.commit()
    return ficha(c, "id asamblea_id titulo responsable_id vencimiento estado notas creado")


@router.get("/{asamblea_id}/acta.pdf")
def acta_pdf(edificio_id: str, asamblea_id: int, user: User, db: Session = Depends(get_db)):
    from fastapi.responses import Response
    from ..operations_models import CompromisoAsamblea
    from ..services.reports import pdf
    ed = edificio(db, user, edificio_id)
    a = recurso(db, Asamblea, edificio_id, asamblea_id)
    if a.estado != "cerrada":
        raise HTTPException(409, "El acta PDF se emite cuando la asamblea está cerrada")
    from decimal import Decimal
    ps = db.scalars(select(ParticipanteAsamblea).where(
        ParticipanteAsamblea.edificio_id == edificio_id, ParticipanteAsamblea.asamblea_id == a.id)).all()
    votos = db.scalars(select(Voto).where(Voto.edificio_id == edificio_id, Voto.asamblea_id == a.id)).all()
    pesos = {p.id: Decimal(str(p.coeficiente)) for p in ps}
    compromisos = db.scalars(select(CompromisoAsamblea).where(
        CompromisoAsamblea.edificio_id == edificio_id, CompromisoAsamblea.asamblea_id == a.id)).all()
    filas = [[op, str(sum(v.opcion == idx for v in votos)),
              f"{round(sum((pesos[v.participante_id] for v in votos if v.opcion == idx), Decimal('0')), 4):.4f}"]
             for idx, op in enumerate(a.opciones)]
    notas = [
        f"Agenda: {a.agenda}",
        f"Participantes en padrón: {len(ps)} · Asistentes confirmados: {sum(p.presente for p in ps)}",
        f"Acta y acuerdos: {a.acta}",
    ]
    if compromisos:
        notas.append("Compromisos registrados: " + "; ".join(f"{c.titulo} ({c.estado})" for c in compromisos))
    notas.append("Documento informativo de consulta comunitaria; su validez jurídica formal depende de revisión legal.")
    data = pdf(f"Acta de Asamblea — {a.titulo}", f"{ed.nombre} · Fecha {a.fecha.strftime('%Y-%m-%d %H:%M')}",
               ["Opción", "Votos", "Coeficiente"], filas, notas)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="acta-asamblea-{a.id}.pdf"',
                             "Cache-Control": "no-store"})
