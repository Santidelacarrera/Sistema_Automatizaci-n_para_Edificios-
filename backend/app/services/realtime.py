"""Gestor de conexiones WebSocket por edificio para eventos en tiempo real."""
import asyncio
from collections import defaultdict
import logging
from fastapi import WebSocket

log = logging.getLogger("edificio.realtime")


class ConnectionManager:
    """Mantiene salas WebSocket agrupadas por edificio_id."""

    def __init__(self) -> None:
        self._salas: dict[str, set[WebSocket]] = defaultdict(set)
        self._meta: dict[WebSocket, tuple[str | None, int | None]] = {}
        self._usuarios: dict[WebSocket, int] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        self._loop = loop

    def activos_usuario(self, residente_id: int) -> int:
        return sum(1 for rid in self._usuarios.values() if rid == residente_id)

    async def conectar(
        self, edificio_id: str, ws: WebSocket, *, rol: str | None = None,
        unidad_id: int | None = None, residente_id: int | None = None,
    ) -> None:
        await ws.accept()
        self._salas[edificio_id].add(ws)
        self._meta[ws] = (rol, unidad_id)
        if residente_id is not None:
            self._usuarios[ws] = residente_id

    def desconectar(self, edificio_id: str, ws: WebSocket) -> None:
        self._meta.pop(ws, None)
        self._usuarios.pop(ws, None)
        sala = self._salas.get(edificio_id)
        if not sala:
            return
        sala.discard(ws)
        if not sala:
            self._salas.pop(edificio_id, None)

    def activos(self, edificio_id: str) -> int:
        return len(self._salas.get(edificio_id, ()))

    def _puede_recibir(self, ws: WebSocket, evento: dict) -> bool:
        meta = self._meta.get(ws)
        if not meta or meta[0] in (None, "admin", "superadmin"):
            return True
        rol, unidad_id = meta
        tipo = str(evento.get("tipo") or "")
        payload = evento.get("payload") if isinstance(evento.get("payload"), dict) else {}
        if rol == "conserje":
            return not tipo.startswith(("pago.", "gastos.", "cobranza.", "cargo.", "multa."))
        if rol == "residente":
            if not tipo or tipo.startswith(("comunicado.", "asamblea.", "encuesta.")):
                return True
            return unidad_id is not None and payload.get("unidad_id") == unidad_id
        return False

    async def emitir(self, edificio_id: str, evento: dict) -> int:
        sala = list(self._salas.get(edificio_id, ()))
        enviados = 0
        for ws in sala:
            if not self._puede_recibir(ws, evento):
                continue
            try:
                await ws.send_json(evento)
                enviados += 1
            except Exception as exc:
                log.debug("Desconectando WebSocket inactivo en %s: %s", edificio_id, exc)
                self.desconectar(edificio_id, ws)
        return enviados

    def emitir_desde_sync(self, edificio_id: str, evento: dict) -> bool:
        """Despacha un evento desde handlers síncronos cuando hay un event loop activo y clientes conectados."""
        if not self._loop or self._loop.is_closed() or not self._salas.get(edificio_id):
            return False
        try:
            asyncio.run_coroutine_threadsafe(self.emitir(edificio_id, evento), self._loop)
            return True
        except RuntimeError:
            return False


realtime_manager = ConnectionManager()
