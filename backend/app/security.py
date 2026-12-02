import hashlib
import hmac
import os
from datetime import timedelta
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings, utcnow
from .db import get_db
from .models import Edificio, Residente, Rol

_bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + "$" + h.hex()


def verify_password(pw: str, stored: str) -> bool:
    try:
        salt_hex, h_hex = stored.split("$")
        salt = bytes.fromhex(salt_hex)
        if len(salt) != 16 or len(h_hex) != 128 or len(pw) > 1024:
            return False
        h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    except (ValueError, TypeError, AttributeError):
        return False
    return hmac.compare_digest(h.hex(), h_hex)


def create_token(residente_id: int, edificio_id: str, rol: Rol, session_version: int = 0, mfa: bool = False) -> str:
    ahora = utcnow()
    exp = ahora + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode({"sub": str(residente_id), "edificio_id": edificio_id,
                       "rol": rol.value, "sv": session_version, "mfa": mfa, "iat": ahora, "exp": exp}, settings.jwt_secret, algorithm="HS256")


class Principal:
    def __init__(self, residente_id: int, edificio_id: str, rol: Rol):
        self.residente_id, self.edificio_id, self.rol = residente_id, edificio_id, rol


def autenticar_token(token: str, db: Session) -> Principal:
    """Valida JWT, estado activo, revocación de sesión, MFA y estado del edificio."""
    try:
        p = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                       options={"require": ["exp", "sub"]})
        if isinstance(p["sub"], bool):
            raise ValueError("sub booleano")
        residente_id = int(p["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token inválido")
    r = db.get(Residente, residente_id)
    if not r or not r.activo:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario inactivo o inexistente")
    sv = p.get("sv", 0)
    if not isinstance(sv, int) or isinstance(sv, bool) or sv != r.session_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesión revocada")
    if p.get("purpose"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token restringido al alta de MFA")
    from .operations_models import SegundoFactor
    from .services.mfa import requerido
    factor = db.get(SegundoFactor, r.id)
    if (requerido(r.rol) or (factor and factor.activo)) and p.get("mfa") is not True:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Se requiere segundo factor")
    ed = db.get(Edificio, r.edificio_id)
    if r.rol != Rol.superadmin and (not ed or not ed.activo):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Edificio suspendido")
    return Principal(r.id, r.edificio_id, r.rol)


def current_user(cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
                 db: Session = Depends(get_db)) -> Principal:
    """Usuario de la petición. El rol y el estado vienen de la base, no del token: desactivar o
    cambiar el rol de un residente surte efecto de inmediato, sin esperar a que expire el JWT."""
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Falta token")
    return autenticar_token(cred.credentials, db)


def require_roles(*roles: Rol):
    def dep(user: Annotated[Principal, Depends(current_user)]) -> Principal:
        if user.rol not in roles and user.rol != Rol.superadmin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Permisos insuficientes")
        return user
    return dep


def tenant_of(user: Principal, edificio_id: str) -> str:
    """El tenant de la ruta debe coincidir con el del token (salvo superadmin)."""
    if user.rol != Rol.superadmin and user.edificio_id != edificio_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Edificio no autorizado")
    return edificio_id


def hash_clave_dispositivo(clave: str) -> str:
    """Las claves de lector son aleatorias de 256 bits: SHA-256 basta y evita guardarlas en claro."""
    return hashlib.sha256(clave.encode()).hexdigest()


def device_building(
    edificio_id: str,
    x_device_key: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> Edificio:
    """Autenticación de lectores ESP32: API key por edificio."""
    ed = db.get(Edificio, edificio_id)
    if (not ed or not ed.activo or not x_device_key or len(x_device_key) > 256
            or not hmac.compare_digest(ed.device_api_key, hash_clave_dispositivo(x_device_key))):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Dispositivo no autorizado")
    return ed
