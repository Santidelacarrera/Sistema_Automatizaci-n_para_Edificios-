"""Configuración del traductor LPR, leída del entorno (nunca del repositorio)."""
import math
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    backend_url: str          # p. ej. http://api:8000
    edificio_id: str          # tenant al que pertenece el lector
    device_key: str           # X-Device-Key del edificio (secreto)
    token_camara: str         # token que la cámara o el puente envían en X-LPR-Token (secreto)
    confianza_minima: float   # lecturas por debajo se rechazan sin llamar al backend
    dedup_segundos: int       # misma patente dentro de esta ventana se ignora
    adaptador: str            # generico | hikvision | dahua
    redis_url: str = ""       # vacío = deduplicación en memoria; con valor = compartida entre réplicas
    direccion: str = ""       # entrada | salida | "" (sólo si anti-passback está activo)

    @classmethod
    def desde_entorno(cls, env=os.environ) -> "Config":
        faltan = [v for v in ("LPR_BACKEND_URL", "LPR_EDIFICIO_ID", "LPR_DEVICE_KEY", "LPR_TOKEN_CAMARA")
                  if not env.get(v)]
        if faltan:
            raise RuntimeError(f"Faltan variables de entorno: {', '.join(faltan)}")
        backend_url = env["LPR_BACKEND_URL"].strip().rstrip("/")
        if not backend_url.startswith(("http://", "https://")):
            raise ValueError("LPR_BACKEND_URL debe empezar con http:// o https://")
        confianza = float(env.get("LPR_CONFIANZA_MINIMA", "0.85"))
        if not math.isfinite(confianza) or not 0.0 <= confianza <= 1.0:
            raise ValueError("LPR_CONFIANZA_MINIMA debe estar entre 0 y 1")
        dedup_s = int(env.get("LPR_DEDUP_SEGUNDOS", "30"))
        if dedup_s < 0:
            raise ValueError("LPR_DEDUP_SEGUNDOS debe ser >= 0")
        direccion = (env.get("LPR_DIRECCION") or "").strip().lower()
        if direccion not in ("", "entrada", "salida"):
            raise ValueError("LPR_DIRECCION debe ser 'entrada', 'salida' o vacío")
        return cls(
            backend_url=backend_url,
            edificio_id=env["LPR_EDIFICIO_ID"].strip(),
            device_key=env["LPR_DEVICE_KEY"],
            token_camara=env["LPR_TOKEN_CAMARA"],
            confianza_minima=confianza,
            dedup_segundos=dedup_s,
            adaptador=env.get("LPR_ADAPTADOR", "generico").strip().lower(),
            redis_url=env.get("LPR_REDIS_URL", "").strip(),
            direccion=direccion,
        )
