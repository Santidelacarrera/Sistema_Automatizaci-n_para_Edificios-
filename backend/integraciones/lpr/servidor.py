"""Servidor HTTP del traductor: la cámara (o su puente) hace POST /lpr/evento con X-LPR-Token.

Arranque:  uvicorn integraciones.lpr.servidor:app --host 0.0.0.0 --port 8090   (desde backend/)
Configuración por variables de entorno: ver integraciones/lpr/README.md.
"""
from contextlib import asynccontextmanager
import hmac
import json
import logging
import os
import threading

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import adaptadores
from .config import Config
from .lectura import LecturaInvalida, validar
from .traductor import Traductor

logging.basicConfig(level=logging.INFO, format='{"nivel":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}')


@asynccontextmanager
async def _lifespan(_):
    # En contenedores/producción LPR_BACKEND_URL está definido: valida la configuración al arrancar (fail-fast).
    if "t" not in _estado and os.getenv("LPR_BACKEND_URL"):
        _traductor()
    try:
        yield
    finally:
        t = _estado.pop("t", None)
        _estado.pop("cfg", None)
        _estado.pop("parsear", None)
        if t is not None and hasattr(t, "close"):
            t.close()


_prod = os.getenv("ENTORNO", "").lower() == "produccion"
app = FastAPI(
    title="Traductor LPR",
    version="0.1.0",
    lifespan=_lifespan,
    docs_url=None if _prod else "/docs",
    redoc_url=None if _prod else "/redoc",
    openapi_url=None if _prod else "/openapi.json",
)
_estado: dict = {}
_init_lock = threading.Lock()
_MAX_BODY_BYTES = 65_536


@app.middleware("http")
async def cabeceras_seguridad(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _traductor() -> Traductor:
    if "t" not in _estado:
        with _init_lock:
            if "t" not in _estado:
                cfg = Config.desde_entorno()
                _estado["cfg"] = cfg
                _estado["parsear"] = adaptadores.cargar(cfg.adaptador)
                _estado["t"] = Traductor(cfg)
    return _estado["t"]


@app.post("/lpr/evento", status_code=202)
async def evento(request: Request, x_lpr_token: str | None = Header(None)):
    t = _traductor()
    if not x_lpr_token or not hmac.compare_digest(
        x_lpr_token.encode("utf-8"), _estado["cfg"].token_camara.encode("utf-8")
    ):
        raise HTTPException(401, "Token de cámara no autorizado")
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > _MAX_BODY_BYTES:
                raise HTTPException(413, "Payload demasiado grande")
        except ValueError:
            pass
    chunks = bytearray()
    async for chunk in request.stream():
        chunks.extend(chunk)
        if len(chunks) > _MAX_BODY_BYTES:
            raise HTTPException(413, "Payload demasiado grande")
    raw = bytes(chunks)
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "JSON inválido")
    if not isinstance(payload, dict):
        raise HTTPException(422, "Payload JSON debe ser un objeto")
    try:
        lectura = validar(_estado["parsear"](payload))
    except LecturaInvalida as e:
        raise HTTPException(422, str(e))
    except NotImplementedError as e:  # adaptador de marca aún no confirmado
        raise HTTPException(501, str(e))
    res = await run_in_threadpool(t.procesar, lectura)
    # nunca se devuelve la patente en la respuesta: sólo el resultado
    return {"estado": res.estado, "abrir": res.abrir, "motivo": res.motivo}


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/ready")
def ready():
    """Listo para operar: configuración válida, backend alcanzable y Redis (si está activo)."""
    estado: dict[str, str] = {}
    try:
        t = _traductor()
        estado["config"] = "ok"
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "config": f"falla ({exc.__class__.__name__})"}, status_code=503)
    try:
        r = t.http.get("/health")
        estado["backend"] = "ok" if r.status_code == 200 else f"http_{r.status_code}"
    except Exception:  # noqa: BLE001
        estado["backend"] = "falla"
    cli_redis = getattr(t.dedup, "r", None)
    if cli_redis is not None:
        try:
            cli_redis.ping()
            estado["redis"] = "ok"
        except Exception:  # noqa: BLE001
            estado["redis"] = "falla"
    ok = all(v == "ok" for v in estado.values())
    return JSONResponse({"ok": ok, **estado}, status_code=200 if ok else 503)
