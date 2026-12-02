"""Lógica del traductor: umbral de confianza, deduplicación y llamada a /validar-acceso.

Regla de seguridad: sólo se abre con respuesta 200 explícita del backend. Cualquier otra cosa
(rechazo, error, timeout, respuesta inesperada) deja el portón cerrado.
"""
import logging
import math
import time
from dataclasses import dataclass

import httpx

from . import dedup as dedup_mod
from .config import Config
from .lectura import Lectura

log = logging.getLogger("lpr")

ESTADOS = ("enviada", "error_backend", "rechazada_confianza", "duplicada")


@dataclass(frozen=True)
class Resultado:
    estado: str           # enviada (el backend respondió) | error_backend | rechazada_confianza | duplicada
    abrir: bool = False
    motivo: str = ""


class Traductor:
    def __init__(self, cfg: Config, http: httpx.Client | None = None, reloj=time.monotonic, dedup=None):
        self.cfg = cfg
        self.http = http or httpx.Client(base_url=cfg.backend_url, timeout=5, follow_redirects=False)
        self.reloj = reloj
        # memoria (un proceso) o Redis (varias réplicas), según LPR_REDIS_URL
        self.dedup = dedup or dedup_mod.crear(cfg, reloj=reloj)

    def procesar(self, lectura: Lectura) -> Resultado:
        if not math.isfinite(lectura.confianza):
            log.info("lectura descartada por confianza no finita")
            return Resultado("rechazada_confianza", motivo="confianza inválida")
        if lectura.confianza < self.cfg.confianza_minima:
            log.info("lectura descartada por baja confianza: %.2f < %.2f", lectura.confianza, self.cfg.confianza_minima)
            return Resultado("rechazada_confianza", motivo=f"confianza {lectura.confianza:.2f} bajo el mínimo")
        if not self.dedup.reclamar(lectura.patente):
            return Resultado("duplicada", motivo="misma patente dentro de la ventana de deduplicación")
        cuerpo = {"edificio_id": self.cfg.edificio_id, "token_acceso": lectura.patente, "punto": "vehicular",
                  "tipo": "patente", "confianza": lectura.confianza}
        direccion = lectura.direccion or self.cfg.direccion
        if direccion:
            cuerpo["direccion"] = direccion
        try:
            r = self.http.post(f"/api/v1/{self.cfg.edificio_id}/validar-acceso", json=cuerpo,
                               headers={"X-Device-Key": self.cfg.device_key})
        except httpx.HTTPError as e:
            # no se cachea la patente como enviada: si el backend volvió, la siguiente lectura sí va
            self.dedup.liberar(lectura.patente)
            log.error("backend no disponible: %s", e.__class__.__name__)
            return Resultado("error_backend", abrir=False, motivo="backend no disponible: portón cerrado")
        if r.status_code >= 500:
            self.dedup.liberar(lectura.patente)
            return Resultado("error_backend", abrir=False, motivo=f"backend respondió {r.status_code}")
        if r.status_code == 200:
            try:
                data = r.json()
            except ValueError:
                self.dedup.liberar(lectura.patente)
                return Resultado("error_backend", abrir=False, motivo="respuesta inválida del backend")
            if isinstance(data, dict) and data.get("abrir") is True:
                return Resultado("enviada", abrir=True, motivo=data.get("motivo", ""))
            return Resultado("enviada", abrir=False, motivo="backend respondió 200")
        codigo_resp = ""
        try:
            data_err = r.json()
            if isinstance(data_err, dict) and data_err.get("codigo") in ("denegada", "duplicada", "esperando"):
                codigo_resp = f" ({data_err['codigo']})"
        except ValueError:
            pass
        return Resultado("enviada", abrir=False, motivo=f"backend respondió {r.status_code}{codigo_resp}")

    def close(self) -> None:
        if hasattr(self.http, "close"):
            try:
                self.http.close()
            except Exception:  # noqa: BLE001
                pass
        cli_redis = getattr(self.dedup, "r", None)
        if cli_redis is not None and hasattr(cli_redis, "close"):
            try:
                cli_redis.close()
            except Exception:  # noqa: BLE001
                pass
