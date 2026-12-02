"""Outbox transaccional. Nunca hace llamadas de red al crear una notificación."""
from datetime import timedelta
from html import escape
from uuid import uuid4

from sqlalchemy import select

from ..config import utcnow
from ..models import Edificio, Residente, Rol
from ..operations_models import Notificacion, SuscripcionPush
from . import email, push_sms, whatsapp


def notificar(db, edificio_id, residentes, titulo, texto, clave=None, externos=True):
    clave = clave or str(uuid4())
    total = 0
    for r in residentes:
        if not r.activo or r.edificio_id != edificio_id:
            continue
        canales = ["app"]
        if externos and r.email and email.configurado():
            canales.append("email")
        if externos and r.telefono and whatsapp.configurado():
            canales.append("whatsapp")
        if externos and r.telefono and push_sms.sms_configurado():
            canales.append("sms")
        if externos and push_sms.push_configurado():
            tiene_push = db.scalar(select(SuscripcionPush.id).where(
                SuscripcionPush.edificio_id == edificio_id, SuscripcionPush.residente_id == r.id).limit(1))
            if tiene_push:
                canales.append("push")
        for canal in canales:
            if db.scalar(select(Notificacion.id).where(Notificacion.residente_id == r.id,
                                                        Notificacion.clave == clave, Notificacion.canal == canal)):
                continue
            db.add(Notificacion(edificio_id=edificio_id, residente_id=r.id, clave=clave, canal=canal,
                                titulo=titulo, texto=texto, estado="disponible" if canal == "app" else "pendiente"))
            total += 1
        db.flush()
    return total


def administradores(db, edificio_id):
    return db.scalars(select(Residente).where(Residente.edificio_id == edificio_id,
                                             Residente.activo.is_(True), Residente.rol == Rol.admin)).all()


_SIN_DESTINO = object()


def _entregar_canal(db, n: Notificacion, r: Residente):
    if n.canal == "email":
        if not r.email:
            return _SIN_DESTINO
        return email.enviar(r.email, n.titulo, f"<p>{escape(n.texto)}</p>")
    if n.canal == "whatsapp":
        if not r.telefono:
            return _SIN_DESTINO
        return whatsapp.enviar(r.telefono, n.texto)
    if n.canal == "sms":
        if not r.telefono:
            return _SIN_DESTINO
        return push_sms.enviar_sms(r.telefono, f"{n.titulo}: {n.texto}")
    if n.canal == "push":
        endpoints = db.scalars(select(SuscripcionPush.endpoint).where(
            SuscripcionPush.edificio_id == n.edificio_id, SuscripcionPush.residente_id == r.id)).all()
        if not endpoints:
            return _SIN_DESTINO
        ultimo = None
        for ep in endpoints:
            ultimo = push_sms.enviar_push(ep, n.titulo, n.texto)
            if ultimo.estado == "enviado":
                return ultimo
        return ultimo
    return _SIN_DESTINO


def procesar(db, limite=50):
    """Entrega al menos una vez: caída tras envío y antes de commit puede repetir el mensaje.

    SKIP LOCKED evita que dos workers envíen simultáneamente la misma fila. Los adaptadores tienen timeout.
    El fallo de un canal no deshace la operación de negocio que originó la notificación.
    """
    filas = db.scalars(select(Notificacion).where(
        Notificacion.estado.in_(["pendiente", "reintento"]), Notificacion.proximo_intento <= utcnow())
        .order_by(Notificacion.id).limit(limite).with_for_update(skip_locked=True)).all()
    resultado = {"enviados": 0, "fallidos": 0, "cancelados": 0}
    for n in filas:
        r, ed = db.get(Residente, n.residente_id), db.get(Edificio, n.edificio_id)
        if not r or not r.activo or r.edificio_id != n.edificio_id or not ed or not ed.activo:
            n.estado = "cancelado"
            resultado["cancelados"] += 1
            continue
        motivo = ""
        n.intentos += 1
        try:
            res = _entregar_canal(db, n, r)
            if res is _SIN_DESTINO:
                n.intentos -= 1
                n.estado = "cancelado"
                resultado["cancelados"] += 1
                continue
            if res.estado == "enviado":
                n.estado, n.ultimo_error = "enviado", ""
                resultado["enviados"] += 1
                continue
            transitorio = res.transitorio
            motivo = res.motivo or ""
        except Exception:
            transitorio = True
        n.estado = "reintento" if transitorio and n.intentos < 5 else "fallido"
        n.ultimo_error = (motivo or "El proveedor no confirmó la entrega; revise su configuración.")[:200]
        n.proximo_intento = utcnow() + timedelta(seconds=min(30 * 2 ** n.intentos, 3600))
        resultado["fallidos"] += 1
    db.flush()
    return resultado
