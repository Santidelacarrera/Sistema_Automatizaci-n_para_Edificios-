"""Router del Motor de Preguntas, Respuestas Híbrido y Banco de Memoria Persistente."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..memory_models import AuditoriaConsultaIA, MemoriaEntidad, MemoriaEpisodica
from ..models import Residente, Rol, Unidad
from ..services.qa_engine.memory_bank import guardar_memoria_episodica, upsert_memoria_entidad
from ..services.qa_engine.orchestrator import indexar_edificio, responder_pregunta
from .operaciones import Admin, User, auditar, edificio, recurso

router = APIRouter(prefix="/edificios/{edificio_id}/ia", tags=["memoria_qa"])


@router.post("/indexar")
def indexar(edificio_id: str, user: Admin, db: Session = Depends(get_db)):
    """Indexa reglamentos, documentos, comunicados, asambleas, espacios e incidencias del edificio."""
    edificio(db, user, edificio_id, True)
    res = indexar_edificio(db, edificio_id)
    auditar(db, user, edificio_id, "ia.indexado", edificio_id, **res)
    db.commit()
    return res


@router.post("/preguntar")
def preguntar(edificio_id: str, body: dict, user: User, db: Session = Depends(get_db)):
    """Responde preguntas no literales usando expansión semántica, búsqueda híbrida, reranking y memoria persistente."""
    edificio(db, user, edificio_id)
    pregunta = str(body.get("pregunta") or "").strip()
    if len(pregunta) < 3 or len(pregunta) > 2000:
        raise HTTPException(422, "La pregunta debe tener entre 3 y 2000 caracteres")
    sesion_uuid = str(body.get("sesion_uuid") or "").strip()[:64] or None
    raw_guardar = body.get("guardar_memoria", True)
    guardar = raw_guardar is True if isinstance(raw_guardar, bool) else str(raw_guardar).strip().lower() in ("true", "1")
    uid_restringida = None
    solo_publico = user.rol == Rol.conserje
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        if yo and yo.unidad_id:
            uid_restringida = yo.unidad_id
        else:
            solo_publico = True
    return responder_pregunta(
        db, edificio_id, user, pregunta,
        unidad_id_restringida=uid_restringida,
        sesion_uuid=sesion_uuid,
        guardar_memoria=guardar,
        solo_publico=solo_publico,
    )


@router.get("/memoria")
def listar_memoria(edificio_id: str, user: User, tipo: str | None = None, db: Session = Depends(get_db)):
    """Lista memorias episódicas vigentes y memorias de entidad respetando el aislamiento del rol."""
    edificio(db, user, edificio_id)
    uid_restringida = None
    solo_publico = user.rol == Rol.conserje
    if user.rol == Rol.residente:
        yo = db.get(Residente, user.residente_id)
        if yo and yo.unidad_id:
            uid_restringida = yo.unidad_id
        else:
            solo_publico = True

    episodicas = []
    if tipo in (None, "episodica"):
        q_ep = select(MemoriaEpisodica).where(MemoriaEpisodica.edificio_id == edificio_id, MemoriaEpisodica.vigente.is_(True))
        if user.rol not in (Rol.admin, Rol.superadmin):
            q_ep = q_ep.where(MemoriaEpisodica.categoria != "consulta_privada")
        if solo_publico:
            q_ep = q_ep.where(MemoriaEpisodica.unidad_id.is_(None))
        elif uid_restringida is not None:
            q_ep = q_ep.where((MemoriaEpisodica.unidad_id == uid_restringida) | (MemoriaEpisodica.unidad_id.is_(None)))
        episodicas = [
            {"id": m.id, "categoria": m.categoria, "clave_tema": m.clave_tema, "resumen": m.resumen,
             "hechos_clave": m.hechos_clave_json, "reemplaza_id": m.reemplaza_id, "creado": m.creado.isoformat() + "Z"}
            for m in db.scalars(q_ep.order_by(MemoriaEpisodica.id.desc()).limit(100)).all()
        ]

    entidades = []
    if tipo in (None, "entidad"):
        q_ent = select(MemoriaEntidad).where(MemoriaEntidad.edificio_id == edificio_id)
        if solo_publico:
            q_ent = q_ent.where(MemoriaEntidad.unidad_id.is_(None))
        elif uid_restringida is not None:
            q_ent = q_ent.where((MemoriaEntidad.unidad_id == uid_restringida) | (MemoriaEntidad.unidad_id.is_(None)))
        entidades = [
            {"id": e.id, "entidad_tipo": e.entidad_tipo, "entidad_clave": e.entidad_clave,
             "atributos": e.atributos_json, "hechos_verificados": e.hechos_verificados}
            for e in db.scalars(q_ent.order_by(MemoriaEntidad.id.desc()).limit(100)).all()
        ]
    return {"episodicas": episodicas, "entidades": entidades}


@router.post("/memoria", status_code=201)
def guardar_memoria_manual(edificio_id: str, body: dict, user: Admin, db: Session = Depends(get_db)):
    """Registra o consolida una memoria episódica o de entidad verificada."""
    edificio(db, user, edificio_id, True)
    uid_raw = body.get("unidad_id")
    unidad_id = None
    if uid_raw is not None and uid_raw != "":
        if isinstance(uid_raw, (bool, float)):
            raise HTTPException(422, "unidad_id inválido")
        try:
            unidad_id = int(uid_raw)
        except (ValueError, TypeError, OverflowError):
            raise HTTPException(422, "unidad_id inválido") from None
        if unidad_id < 1 or unidad_id > 2_147_483_647:
            raise HTTPException(422, "unidad_id inválido")
        recurso(db, Unidad, edificio_id, unidad_id)
    clase = str(body.get("tipo") or "episodica").strip().lower()
    if clase not in ("episodica", "entidad"):
        raise HTTPException(422, "tipo debe ser 'episodica' o 'entidad'")
    if clase == "entidad":
        etipo = str(body.get("entidad_tipo") or "").strip()
        eclave = str(body.get("entidad_clave") or "").strip()
        hechos = body.get("hechos")
        atributos = body.get("atributos")
        if atributos is None:
            atributos = {}
        if not isinstance(atributos, dict) or not isinstance(hechos, list):
            raise HTTPException(422, "atributos debe ser objeto y hechos una lista")
        if not etipo or not eclave or not hechos:
            raise HTTPException(422, "entidad_tipo, entidad_clave y hechos requeridos")
        if len(hechos) > 50:
            raise HTTPException(422, "Máximo 50 hechos permitidos por entidad")
        m = upsert_memoria_entidad(
            db, edificio_id, etipo, eclave,
            atributos, [str(h) for h in hechos],
            fuente_ref=str(body.get("fuente_ref") or "manual"),
            unidad_id=unidad_id,
        )
        auditar(db, user, edificio_id, "ia.memoria_guardada", m.id, clase="entidad")
        db.commit()
        return {"id": m.id, "tipo": "entidad", "entidad_clave": m.entidad_clave}

    tema = str(body.get("clave_tema") or "").strip()
    resumen = str(body.get("resumen") or "").strip()
    hechos_clave = body.get("hechos_clave")
    if hechos_clave is None:
        hechos_clave = []
    if not isinstance(hechos_clave, list):
        raise HTTPException(422, "hechos_clave debe ser una lista")
    if len(tema) < 2 or len(tema) > 120 or len(resumen) < 5 or len(resumen) > 4000:
        raise HTTPException(422, "clave_tema (2-120 chars) y resumen (5-4000 chars) requeridos")
    if len(hechos_clave) > 50:
        raise HTTPException(422, "Máximo 50 hechos clave permitidos")
    categoria = str(body.get("categoria") or "").strip()[:50] or "decision"
    m = guardar_memoria_episodica(
        db, edificio_id, categoria, tema, resumen,
        hechos_clave=[str(h) for h in hechos_clave],
        fuente_ref=str(body.get("fuente_ref") or "manual"),
        residente_id=user.residente_id,
        unidad_id=unidad_id,
    )
    auditar(db, user, edificio_id, "ia.memoria_guardada", m.id, clase="episodica")
    db.commit()
    return {"id": m.id, "tipo": "episodica", "clave_tema": m.clave_tema, "reemplaza_id": m.reemplaza_id}


@router.delete("/memoria/{memoria_id}")
def desactivar_memoria(edificio_id: str, memoria_id: int, user: Admin, db: Session = Depends(get_db)):
    """Marca una memoria episódica como no vigente preservando su historial."""
    edificio(db, user, edificio_id, True)
    m = recurso(db, MemoriaEpisodica, edificio_id, memoria_id)
    m.vigente = False
    auditar(db, user, edificio_id, "ia.memoria_desactivada", m.id)
    db.commit()
    return {"id": m.id, "vigente": False}


@router.get("/auditoria")
def auditoria_ia(edificio_id: str, user: Admin, limit: int = 50, db: Session = Depends(get_db)):
    """Consulta la bitácora de auditoría del motor Q&A."""
    edificio(db, user, edificio_id)
    rows = db.scalars(
        select(AuditoriaConsultaIA)
        .where(AuditoriaConsultaIA.edificio_id == edificio_id)
        .order_by(AuditoriaConsultaIA.id.desc())
        .limit(min(200, max(1, limit)))
    ).all()
    return [
        {"id": r.id, "rol": r.rol, "pregunta": r.pregunta_sanitizada, "variantes": r.variantes_consulta,
         "fuentes": r.fuentes_citadas, "bloqueo_seguridad": r.bloqueo_seguridad,
         "modo": r.modo_respuesta, "creado": r.creado.isoformat() + "Z"}
        for r in rows
    ]
