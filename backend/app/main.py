from contextlib import asynccontextmanager

import asyncio
import re
import time
import uuid

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, TimeoutError as SATimeoutError
from fastapi.middleware.cors import CORSMiddleware

from . import handlers  # noqa: F401  (registra suscriptores del bus)
from .config import settings, validar_para_arranque
from .db import Base, SessionLocal, engine
from .models import Edificio, Residente, Rol
from .security import autenticar_token
from .services.logging_json import emitir_log_json
from .routers import administracion, auth, comunidad, devices, edificio, panel, webhooks
from .routers import asambleas, comercial, documentos, gestion, iot, memoria_qa, mfa, operaciones, reportes
from .services.realtime import realtime_manager

validar_para_arranque()  # falla al importar si la configuración no es segura para el entorno


@asynccontextmanager
async def lifespan(_):
    realtime_manager.set_loop(asyncio.get_running_loop())
    if settings.entorno == "desarrollo":
        Base.metadata.create_all(engine)  # sólo desarrollo y pruebas; en producción manda Alembic
    try:
        yield
    finally:
        realtime_manager.set_loop(None)


_prod = settings.entorno == "produccion"
# En producción no se publica la documentación interactiva (reduce la superficie de ataque).
app = FastAPI(title="Sistema de Automatización para Edificios", version="0.1.0", lifespan=lifespan,
              docs_url=None if _prod else "/docs", redoc_url=None if _prod else "/redoc",
              openapi_url=None if _prod else "/openapi.json")
_INICIO = time.monotonic()
_METRICS = {"http_requests_total": 0}


@app.exception_handler(IntegrityError)
async def conflicto_integridad(request, exc):
    # Nunca revelar SQL, claves ni valores del registro que provocó el conflicto.
    return JSONResponse({"detail": "Conflicto con un registro existente. Recargue los datos antes de reintentar."}, status_code=409)


@app.exception_handler(SATimeoutError)
async def base_saturada(request, exc):
    """Sin conexión libre a la base: se responde rápido con 503 en vez de colgar al lector y al panel."""
    return JSONResponse({"detail": "El servidor está ocupado. Reintente en unos segundos."}, status_code=503,
                        headers={"Retry-After": "2"})


@app.exception_handler(Exception)
async def error_no_controlado(request, exc):
    """Captura centralizada de errores no controlados en JSON + tabla errores_log (24.10)."""
    from .operations_models import ErrorLog
    emitir_log_json("error", "http.error_no_controlado", metodo=request.method, ruta=request.url.path, clase=exc.__class__.__name__)
    try:
        with SessionLocal() as db:
            db.add(ErrorLog(
                ruta=str(request.url.path)[:200],
                metodo=str(request.method)[:12],
                mensaje=f"{exc.__class__.__name__} en {request.method} {request.url.path}"[:260],
                detalle="",
            ))
            db.commit()
    except Exception:
        pass
    return JSONResponse({"detail": "Error interno del servidor."}, status_code=500)


_RE_REQ_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


@app.middleware("http")
async def cabeceras_de_seguridad(request, call_next):
    _METRICS["http_requests_total"] += 1
    entrante = request.headers.get("x-request-id") or ""
    req_id = entrante if _RE_REQ_ID.fullmatch(entrante) else uuid.uuid4().hex[:16]
    emitir_log_json("info", "http.request", metodo=request.method, ruta=request.url.path, request_id=req_id)
    resp = await call_next(request)
    resp.headers.setdefault("X-Request-Id", req_id)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    if request.url.path.startswith(("/auth", "/edificios", "/api", "/saas", "/webhooks", "/metrics")):
        resp.headers.setdefault("Cache-Control", "no-store")  # respuestas con datos personales o métricas: no cachear
    if settings.entorno == "produccion":
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    return resp


app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization", "Content-Type", "X-Device-Key", "X-Request-Id",
        "X-Webhook-Token", "X-Signature", "X-Webhook-Signature", "X-Hub-Signature-256",
    ],
    expose_headers=["X-Request-Id", "Content-Disposition"],
)
app.include_router(devices.router)
app.include_router(iot.device_router)
for r in (auth.router, edificio.router, panel.router, comunidad.router, administracion.router, webhooks.router):
    app.include_router(r)
    app.include_router(r, prefix="/api/v1")
app.include_router(administracion.edificios_router)
for modulo in (operaciones, asambleas, gestion, documentos, mfa, reportes, iot, comercial, memoria_qa):
    app.include_router(modulo.router)
    app.include_router(modulo.router, prefix="/api/v1")
app.include_router(administracion.edificios_router, prefix="/api/v1")


@app.get("/health")
@app.get("/api/v1/health")
def health():
    """Vivo: el proceso responde. No toca la base (sirve para que el orquestador sepa si reiniciar)."""
    return {"ok": True}


@app.get("/metrics")
def metrics(request: Request):
    """Métricas operativas básicas del servicio (19.16)."""
    if settings.entorno == "produccion":
        auth = request.headers.get("authorization") or ""
        if not auth.lower().startswith("bearer "):
            raise HTTPException(401, "Falta token")
        token = auth.split(" ", 1)[1].strip()
        with SessionLocal() as db:
            user = autenticar_token(token, db)
        if user.rol != Rol.superadmin:
            raise HTTPException(403, "Permisos insuficientes")
    return {
        "uptime_s": round(time.monotonic() - _INICIO, 2),
        "http_requests_total": _METRICS["http_requests_total"],
        "ws_salas_activas": len(realtime_manager._salas),
    }


@app.get("/ready")
def ready():
    """Listo para recibir tráfico: la base responde y, si hay cola real, Redis también."""
    from fastapi.responses import JSONResponse
    from sqlalchemy import text
    estado = {"base": "ok"}
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - cualquier fallo de conexión significa "no listo"
        estado["base"] = "falla"
    if not settings.celery_eager:
        r_cli = None
        try:
            import redis
            r_cli = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
            r_cli.ping()
            estado["redis"] = "ok"
        except Exception:  # noqa: BLE001
            estado["redis"] = "falla"
        finally:
            if r_cli is not None:
                try:
                    r_cli.close()
                except Exception:  # noqa: BLE001
                    pass
    ok = all(v == "ok" for v in estado.values())
    return JSONResponse({"ok": ok, **estado}, status_code=200 if ok else 503)


@app.websocket("/ws/edificios/{edificio_id}")
async def ws_edificio(websocket: WebSocket, edificio_id: str, token: str | None = None):
    """Canal WebSocket autenticado por edificio para eventos en tiempo real."""
    if not token:
        await websocket.close(code=4401)
        return
    unidad_id: int | None = None
    with SessionLocal() as db:
        try:
            user = autenticar_token(token, db)
        except HTTPException as exc:
            await websocket.close(code=4403 if exc.status_code == 403 else 4401)
            return
        if user.rol != Rol.superadmin and user.edificio_id != edificio_id:
            await websocket.close(code=4403)
            return
        ed = db.get(Edificio, edificio_id)
        if not ed:
            await websocket.close(code=4404)
            return
        if not ed.activo and user.rol != Rol.superadmin:
            await websocket.close(code=4403)
            return
        if user.residente_id:
            res = db.get(Residente, user.residente_id)
            unidad_id = res.unidad_id if res else None
    if user.residente_id and realtime_manager.activos_usuario(user.residente_id) >= 10:
        await websocket.close(code=4429)
        return
    await realtime_manager.conectar(
        edificio_id, websocket, rol=user.rol.value, unidad_id=unidad_id, residente_id=user.residente_id,
    )
    try:
        await websocket.send_json({"tipo": "conectado", "edificio_id": edificio_id})
        while True:
            try:
                msg = await asyncio.wait_for(websocket.receive_text(), timeout=60)
            except asyncio.TimeoutError:
                msg = None
            if msg is not None and len(msg) > 4096:
                await websocket.close(code=1009)
                break
            # Revalida expiración, revocación y estado activo del edificio en el latido o ping.
            if msg is None or msg == "ping":
                with SessionLocal() as db:
                    try:
                        autenticar_token(token, db)
                        ed_act = db.get(Edificio, edificio_id)
                        if not ed_act or (not ed_act.activo and user.rol != Rol.superadmin):
                            await websocket.close(code=4403)
                            break
                    except HTTPException as exc:
                        await websocket.close(code=4403 if exc.status_code == 403 else 4401)
                        break
            if msg == "ping":
                await websocket.send_json({"tipo": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        realtime_manager.desconectar(edificio_id, websocket)
