from datetime import date
from pathlib import PurePath
import re
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Rol
from ..operation_schemas import Entrada
from ..operations_models import Documento
from ..services import docmind
from .operaciones import Admin, User, auditar, edificio, ficha, recurso

router = APIRouter(prefix="/edificios/{edificio_id}/documentos", tags=["documentos"])
CAMPOS = "id titulo categoria publico_comunidad vence creado"


def autorizado(db, user, eid, did):
    d = recurso(db, Documento, eid, did)
    if not d.publico_comunidad and user.rol not in (Rol.admin, Rol.superadmin):
        raise HTTPException(404, "Documento no existe")
    return d


_MAGIC_DOC = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
}


_MIME_POR_EXT = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def archivo(file):
    nombre = PurePath((file.filename or "").replace("\\", "/")).name
    ext = PurePath(nombre).suffix.lower()
    if ext not in _MAGIC_DOC:
        raise HTTPException(415, "Formatos admitidos: PDF, DOCX, XLSX, PNG y JPEG")
    data = file.file.read(docmind.MAX_BYTES + 1)
    if not data or len(data) > docmind.MAX_BYTES:
        raise HTTPException(413, "El archivo debe contener datos y pesar como máximo 20 MiB")
    if not any(data.startswith(m) for m in _MAGIC_DOC[ext]):
        raise HTTPException(415, "El contenido del archivo no coincide con su extensión")
    return nombre, data, _MIME_POR_EXT[ext]


@router.get("")
def listar(edificio_id: str, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    q = select(Documento).where(Documento.edificio_id == edificio_id)
    if user.rol not in (Rol.admin, Rol.superadmin):
        q = q.where(Documento.publico_comunidad.is_(True))
    return [ficha(d, CAMPOS) for d in db.scalars(q.order_by(Documento.id.desc()).limit(200))]


@router.post("", status_code=201)
def subir(edificio_id: str, user: Admin, file: UploadFile = File(...), titulo: str = Form(..., min_length=3, max_length=160),
          categoria: str = Form("general", max_length=30), publico_comunidad: bool = Form(False),
          vence: date | None = Form(None), db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    datos_archivo = archivo(file)
    cfg = docmind.configuracion(edificio_id)
    result = docmind.request(edificio_id, "POST", "/documents", params={"project_id": cfg["project_id"]},
                             files={"file": datos_archivo})
    edificio(db, user, edificio_id, True)
    try:
        externo_id = str(UUID(result["document_id"]))
    except (KeyError, ValueError, TypeError):
        raise HTTPException(502, "DOCMIND no confirmó un identificador de documento") from None
    previo = db.scalar(select(Documento).where(Documento.edificio_id == edificio_id, Documento.externo_id == externo_id))
    if previo:
        return {**ficha(previo, CAMPOS), "duplicado": True}
    d = Documento(edificio_id=edificio_id, externo_id=externo_id, titulo=titulo.strip(),
                   categoria=categoria.strip() or "general",
                   publico_comunidad=publico_comunidad, vence=vence, creado_por=user.residente_id)
    db.add(d)
    db.flush()
    auditar(db, user, edificio_id, "documento.creado", d.id)
    db.commit()
    return ficha(d, CAMPOS)


@router.get("/{documento_id}/estado")
def estado(edificio_id: str, documento_id: int, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    d = autorizado(db, user, edificio_id, documento_id)
    return docmind.request(edificio_id, "GET", f"/documents/{d.externo_id}/status")


_MIME_SEGUROS = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


_EXT_POR_MIME = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}


@router.get("/{documento_id}/descargar")
def descargar(edificio_id: str, documento_id: int, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    d = autorizado(db, user, edificio_id, documento_id)
    data, tipo = docmind.request(edificio_id, "GET", f"/documents/{d.externo_id}/download", binario=True)
    tipo_limpio = str(tipo or "").split(";", 1)[0].strip().lower()
    media = tipo_limpio if tipo_limpio in _MIME_SEGUROS else "application/octet-stream"
    ext = _EXT_POR_MIME.get(media, "")
    base_nombre = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(d.titulo or "")).strip("._")[:80] or "documento"
    nombre = base_nombre if (not ext or base_nombre.lower().endswith(ext)) else f"{base_nombre}{ext}"
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{nombre}"',
                                                    "X-Content-Type-Options": "nosniff",
                                                    "Cache-Control": "no-store"})


@router.post("/{documento_id}/versiones", status_code=202)
def version(edificio_id: str, documento_id: int, user: Admin, file: UploadFile = File(...), db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    d = autorizado(db, user, edificio_id, documento_id)
    result = docmind.request(edificio_id, "POST", f"/documents/{d.externo_id}/versions", files={"file": archivo(file)})
    edificio(db, user, edificio_id, True)
    auditar(db, user, edificio_id, "documento.version", d.id)
    db.commit()
    return result


class Pregunta(Entrada):
    pregunta: str = Field(min_length=3, max_length=500)
    documentos: list[int] = Field(min_length=1, max_length=25)


@router.post("/preguntar")
def preguntar(edificio_id: str, body: Pregunta, user: User, db: Session = Depends(get_db)):
    edificio(db, user, edificio_id)
    docs = [autorizado(db, user, edificio_id, did) for did in set(body.documentos)]
    permitidos = {d.externo_id: d for d in docs}
    result = docmind.request(edificio_id, "POST", "/ask", json={"question": body.pregunta, "document_ids": list(permitidos)})
    if not isinstance(result, dict):
        raise HTTPException(502, "DOCMIND devolvió una respuesta inválida")
    fuentes = result.get("citations", [])
    if not isinstance(fuentes, list) or any(not isinstance(c, dict) or c.get("document_id") not in permitidos for c in fuentes):
        raise HTTPException(502, "La respuesta contiene fuentes fuera del alcance autorizado")
    if not fuentes or result.get("abstained"):
        return {"respuesta": "No hay evidencia documental suficiente para responder.", "fuentes": [], "abstencion": True}
    return {"respuesta": result.get("answer", ""), "abstencion": False,
            "fuentes": [{"id": permitidos[c["document_id"]].id, "titulo": permitidos[c["document_id"]].titulo,
                         "pagina": c.get("page"), "fragmento": c.get("excerpt", "")} for c in fuentes]}


class CompararIn(Entrada):
    documentos: list[int] = Field(min_length=2, max_length=10)


@router.get("/{documento_id}/inteligencia")
def inteligencia_documento(edificio_id: str, documento_id: int, user: User, db: Session = Depends(get_db)):
    """Consulta resumen, entidades, fechas, montos y obligaciones extraídas por DOCMIND."""
    edificio(db, user, edificio_id)
    d = autorizado(db, user, edificio_id, documento_id)
    res = docmind.request(edificio_id, "GET", f"/documents/{d.externo_id}/summary")
    if not isinstance(res, dict):
        raise HTTPException(502, "DOCMIND devolvió una respuesta inválida")
    return {
        "documento_id": d.id,
        "titulo": d.titulo,
        "categoria": d.categoria,
        "resumen": res.get("summary", ""),
        "entidades": res.get("entities", []),
        "campos": res.get("fields", {}),
        "obligaciones": res.get("obligations", []),
    }


@router.post("/comparar")
def comparar_documentos(edificio_id: str, body: CompararIn, user: Admin, db: Session = Depends(get_db)):
    """Compara de 2 a 10 documentos autorizados del edificio mediante DOCMIND."""
    edificio(db, user, edificio_id)
    docs = [autorizado(db, user, edificio_id, did) for did in dict.fromkeys(body.documentos)]
    if len(docs) < 2:
        raise HTTPException(422, "Seleccione al menos dos documentos distintos para comparar")
    mapa = {d.externo_id: d for d in docs}
    res = docmind.request(edificio_id, "POST", "/intelligence/compare", json={"document_ids": list(mapa)})
    if not isinstance(res, dict):
        raise HTTPException(502, "DOCMIND devolvió una comparación inválida")
    return {
        "documentos": [{"id": d.id, "titulo": d.titulo, "categoria": d.categoria} for d in docs],
        "diferencias": res.get("differences", []),
        "contradicciones": res.get("contradictions", []),
        "resumen": res.get("summary", ""),
    }
