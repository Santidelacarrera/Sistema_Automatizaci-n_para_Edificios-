"""Caché de lecturas frecuentes con Redis (cuando está disponible fuera de eager) y respaldo en memoria."""
import json
import threading
import time

from ..config import settings

_MEM: dict[str, tuple[float, str]] = {}
_MEM_MAX = 1024
_MEM_LOCK = threading.Lock()
_REDIS_CLIENT = None
_REDIS_URL: str | None = None


def _redis_client():
    global _REDIS_CLIENT, _REDIS_URL
    if settings.celery_eager or not settings.redis_url:
        return None
    if _REDIS_CLIENT is not None and _REDIS_URL == settings.redis_url:
        return _REDIS_CLIENT
    try:
        import redis
        _REDIS_CLIENT = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
            decode_responses=True,
        )
        _REDIS_URL = settings.redis_url
        return _REDIS_CLIENT
    except Exception:
        return None


def cache_get(clave: str):
    r = _redis_client()
    if r is not None:
        try:
            raw = r.get(f"edif:{clave}")
            if raw is not None:
                return json.loads(raw)
        except Exception:
            pass
        return None
    with _MEM_LOCK:
        item = _MEM.get(clave)
        if item and item[0] > time.monotonic():
            return json.loads(item[1])
        _MEM.pop(clave, None)
    return None


def cache_set(clave: str, valor, ttl_s: int = 30) -> None:
    raw = json.dumps(valor, default=str)
    r = _redis_client()
    if r is not None:
        try:
            r.setex(f"edif:{clave}", ttl_s, raw)
        except Exception:
            pass
        return
    ahora = time.monotonic()
    with _MEM_LOCK:
        if len(_MEM) >= _MEM_MAX:
            for k in [k for k, (exp, _) in _MEM.items() if exp <= ahora]:
                _MEM.pop(k, None)
            while len(_MEM) >= _MEM_MAX:
                _MEM.pop(next(iter(_MEM)))
        _MEM[clave] = (ahora + ttl_s, raw)


def _coincide_prefijo(clave: str, prefijo: str) -> bool:
    if prefijo.endswith(":"):
        return clave.startswith(prefijo)
    return clave == prefijo or clave.startswith(f"{prefijo}:")


def _escapar_glob(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?").replace("[", "\\[")


def cache_invalidate(prefijo: str) -> None:
    with _MEM_LOCK:
        for k in [k for k in _MEM if _coincide_prefijo(k, prefijo)]:
            _MEM.pop(k, None)
    r = _redis_client()
    if r is not None:
        try:
            con_sep = prefijo.endswith(":")
            base = prefijo[:-1] if con_sep else prefijo
            esc = _escapar_glob(base)
            claves = [] if con_sep else [f"edif:{base}"]
            claves.extend(r.scan_iter(match=f"edif:{esc}:*"))
            if claves:
                r.unlink(*claves)
        except Exception:
            pass
