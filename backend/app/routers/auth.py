from datetime import timedelta
import threading

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from ..config import settings, utcnow
from ..db import get_db
from ..models import Edificio, Evento, IntentoLogin, Residente, Rol
from ..operations_models import SegundoFactor
from ..services import mfa
from ..schemas import LoginIn, RecuperarConfirmarIn, RecuperarSolicitarIn
from ..security import create_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

# Hash de relleno: se verifica igual cuando la cuenta no existe, para que el tiempo de respuesta
# no delate qué correos están registrados.
_HASH_RELLENO = hash_password("relleno-sin-uso")


def _ip(request: Request) -> str:
    # Detrás de un proxy inverso confiable, Uvicorn ya resuelve X-Forwarded-For con --proxy-headers.
    return (request.client.host if request.client else "")[:64]


def _bloquear_clave(db: Session, clave: str) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": clave})


def _bloqueado(db: Session, clave: str, ip: str, *, max_intentos: int | None = None) -> int | None:
    """Minutos restantes de bloqueo, o None si puede intentar."""
    _bloquear_clave(db, clave)
    if ip:
        _bloquear_clave(db, f"ip:{ip}")
    ventana = timedelta(minutes=settings.login_ventana_min)
    desde = utcnow() - ventana
    limite = max_intentos if max_intentos is not None else settings.login_max_intentos
    fallos = db.execute(select(func.count(), func.min(IntentoLogin.creado)).where(
        IntentoLogin.clave == clave, IntentoLogin.exitoso.is_(False), IntentoLogin.creado >= desde)).one()
    ip_res = db.execute(select(func.count(), func.min(IntentoLogin.creado)).where(
        IntentoLogin.ip == ip, IntentoLogin.exitoso.is_(False), IntentoLogin.creado >= desde)).one() if ip else (0, None)
    bloqueo_cuenta = fallos[0] >= limite
    bloqueo_ip = ip_res[0] >= settings.login_max_intentos_ip
    if bloqueo_cuenta or bloqueo_ip:
        candidatos = []
        if bloqueo_cuenta and fallos[1] is not None:
            candidatos.append(fallos[1])
        if bloqueo_ip and ip_res[1] is not None:
            candidatos.append(ip_res[1])
        primero = max(candidatos) if len(candidatos) > 1 else (candidatos[0] if candidatos else utcnow())
        restante = (primero + ventana) - utcnow()
        return max(1, int(restante.total_seconds() // 60) + 1)
    return None


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    clave = f"{body.edificio_id.strip().lower()}|{body.email.strip().lower()}"[:220]
    ip = _ip(request)
    espera = _bloqueado(db, clave, ip)
    if espera:
        raise HTTPException(429, f"Demasiados intentos fallidos. Intente de nuevo en {espera} minuto(s).",
                            headers={"Retry-After": str(espera * 60)})
    r = db.scalar(select(Residente).where(Residente.edificio_id == body.edificio_id.strip(),
                                          func.lower(Residente.email) == body.email.strip().lower(), Residente.activo.is_(True)))
    ok = verify_password(body.password, r.password_hash if (r and r.password_hash) else _HASH_RELLENO) and bool(r and r.password_hash)
    if ok and r.rol != Rol.superadmin:
        ed = db.get(Edificio, r.edificio_id)
        ok = bool(ed and ed.activo)
    factor = None
    if ok:
        factor = db.scalar(select(SegundoFactor).where(SegundoFactor.residente_id == r.id).with_for_update())
        if factor and factor.activo:
            ahora_utc = utcnow()
            if factor.bloqueado_hasta and factor.bloqueado_hasta > ahora_utc:
                ok = False
            else:
                if factor.bloqueado_hasta and factor.bloqueado_hasta <= ahora_utc:
                    factor.intentos = 0
                    factor.bloqueado_hasta = None
                ok = mfa.verificar(factor, body.codigo_mfa)
                if ok:
                    factor.intentos = 0
                    factor.bloqueado_hasta = None
                else:
                    factor.intentos += 1
                    if factor.intentos >= 5:
                        factor.bloqueado_hasta = ahora_utc + timedelta(minutes=15)
    db.add(IntentoLogin(clave=clave, ip=ip, exitoso=ok))
    if not ok:
        db.commit()
        raise HTTPException(401, "Credenciales inválidas")
    db.execute(delete(IntentoLogin).where(IntentoLogin.clave == clave, IntentoLogin.exitoso.is_(False)))
    db.commit()
    if mfa.requerido(r.rol) and not (factor and factor.activo):
        import jwt
        mfa.cifrador()  # fail closed si falta la clave; no emite una sesión privilegiada
        token = jwt.encode({"sub": str(r.id), "sv": r.session_version, "purpose": "mfa_setup",
                            "exp": utcnow() + timedelta(minutes=10)}, settings.jwt_secret, algorithm="HS256")
        return {"mfa_setup_required": True, "setup_token": token}
    return {"access_token": create_token(r.id, r.edificio_id, r.rol, r.session_version, bool(factor and factor.activo)), "token_type": "bearer",
            "rol": r.rol.value, "nombre": r.nombre}


@router.post("/recuperar/solicitar")
def solicitar_recuperacion(body: RecuperarSolicitarIn, request: Request, db: Session = Depends(get_db)):
    """Emite un token de recuperación de 15 minutos y lo envía al correo registrado sin revelar si existe."""
    import hashlib
    import secrets
    from ..operations_models import TokenRecuperacion
    edificio_id = body.edificio_id
    correo = body.email
    ip = _ip(request)
    clave_rec = f"rec_sol:{edificio_id.lower()}|{correo}"[:220]
    espera = _bloqueado(db, clave_rec, ip)
    if espera:
        raise HTTPException(429, f"Demasiadas solicitudes de recuperación. Intente de nuevo en {espera} minuto(s).",
                            headers={"Retry-After": str(espera * 60)})
    db.add(IntentoLogin(clave=clave_rec, ip=ip, exitoso=False))
    r = db.scalar(select(Residente).where(
        Residente.edificio_id == edificio_id,
        func.lower(Residente.email) == correo,
        Residente.activo.is_(True),
    ))
    nombre_edificio = edificio_id
    if r:
        ed_rec = db.get(Edificio, r.edificio_id)
        if r.rol != Rol.superadmin and (not ed_rec or not ed_rec.activo):
            r = None
        elif ed_rec:
            nombre_edificio = ed_rec.nombre
    token_claro = None
    if r:
        db.execute(update(TokenRecuperacion).where(
            TokenRecuperacion.residente_id == r.id,
            TokenRecuperacion.usado.is_(False),
        ).values(usado=True))
        token_claro = secrets.token_urlsafe(24)
        token_hash = hashlib.sha256(token_claro.encode()).hexdigest()
        db.add(TokenRecuperacion(
            edificio_id=edificio_id, residente_id=r.id,
            token_hash=token_hash, expira=utcnow() + timedelta(minutes=15),
        ))
    db.commit()
    if r and token_claro:
        from ..services import email as svc_email
        if svc_email.configurado():
            cuerpo = svc_email.render(
                svc_email.PLANTILLA_NOTIFICACION,
                edificio=nombre_edificio,
                titulo="Recuperación de acceso",
                mensaje=f"Tu código temporal de recuperación (expira en 15 minutos) es: {token_claro}",
            )
            if settings.celery_eager:
                threading.Thread(
                    target=svc_email.enviar,
                    args=(r.email, "Recuperación de acceso", cuerpo),
                    daemon=True,
                ).start()
            else:
                try:
                    from ..tasks import enviar_email
                    enviar_email.delay(r.email, "Recuperación de acceso", cuerpo)
                except Exception as exc:
                    from ..services.logging_json import emitir_log_json
                    emitir_log_json("warning", "auth.recuperacion_email_error",
                                    edificio_id=edificio_id, residente_id=r.id, clase=exc.__class__.__name__)
    resp = {"mensaje": "Si la cuenta existe y está activa, se envió una instrucción de recuperación."}
    if settings.entorno != "produccion" and token_claro:
        resp["token_desarrollo"] = token_claro
    return resp


@router.post("/recuperar/confirmar")
def confirmar_recuperacion(body: RecuperarConfirmarIn, request: Request, db: Session = Depends(get_db)):
    """Valida el token de recuperación de un solo uso, actualiza la contraseña y revoca sesiones previas."""
    import hashlib
    from ..operations_models import TokenRecuperacion
    ip = _ip(request)
    token = body.token
    nueva_password = body.nueva_password
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    clave_tok = f"rec_conf_tok:{token_hash[:16]}"
    espera = _bloqueado(db, clave_tok, ip)
    if espera:
        raise HTTPException(429, f"Demasiados intentos fallidos. Intente de nuevo en {espera} minuto(s).",
                            headers={"Retry-After": str(espera * 60)})
    reg = db.scalar(select(TokenRecuperacion).where(
        TokenRecuperacion.token_hash == token_hash).with_for_update())
    if not reg or reg.usado or reg.expira < utcnow():
        db.add(IntentoLogin(clave=clave_tok, ip=ip, exitoso=False))
        db.commit()
        raise HTTPException(401, "Token de recuperación inválido o expirado")
    r = db.scalar(select(Residente).where(Residente.id == reg.residente_id).with_for_update())
    if not r or not r.activo:
        db.add(IntentoLogin(clave=clave_tok, ip=ip, exitoso=False))
        db.commit()
        raise HTTPException(401, "Cuenta inactiva")
    if r.rol != Rol.superadmin:
        ed = db.get(Edificio, r.edificio_id)
        if not ed or not ed.activo:
            raise HTTPException(403, "Edificio suspendido")
    reg.usado = True
    for previo in db.scalars(select(TokenRecuperacion).where(
        TokenRecuperacion.residente_id == r.id,
        TokenRecuperacion.usado.is_(False),
        TokenRecuperacion.id != reg.id,
    )):
        previo.usado = True
    r.password_hash = hash_password(nueva_password)
    r.session_version += 1
    db.add(Evento(edificio_id=r.edificio_id, tipo="auth.recuperacion_confirmada", payload={"residente_id": r.id}))
    db.execute(delete(IntentoLogin).where(
        IntentoLogin.clave.in_([f"{r.edificio_id.lower()}|{r.email.lower()}", clave_tok])))
    db.commit()
    return {"actualizada": True, "sesiones_revocadas": True}
