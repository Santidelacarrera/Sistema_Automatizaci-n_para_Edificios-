"""Outbox transaccional. Nunca hace llamadas de red al crear una notificación."""
from datetime import timedelta
from html import escape
from uuid import uuid4

from sqlalchemy import select, update

from ..config import utcnow
from ..models import Edificio, Residente, Rol
from ..operations_models import Notificacion, SuscripcionPush
from . import email, push_sms, whatsapp


def notificar(db, edificio_id, residentes, titulo, texto, clave=None, externos=True):
    clave = str(clave or uuid4())[:120]
    titulo_limpio = str(titulo or "")[:160]
    total = 0
    for r in residentes:
        if not r or not r.activo or r.edificio_id != edificio_id:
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
                                titulo=titulo_limpio, texto=texto, estado="disponible" if canal == "app" else "pendiente"))
            total += 1
        db.flush()
    return total


def administradores(db, edificio_id):
    return db.scalars(select(Residente).where(Residente.edificio_id == edificio_id,
                                             Residente.activo.is_(True), Residente.rol == Rol.admin)).all()


_SIN_DESTINO = object()


def _entregar_datos_externos(canal: str, titulo: str, texto: str, dest_email: str, dest_tel: str, endpoints: list[str]):
    if canal == "email":
        if not dest_email:
            return _SIN_DESTINO
        return email.enviar(dest_email, titulo, f"<p>{escape(texto)}</p>")
    if canal == "whatsapp":
        if not dest_tel:
            return _SIN_DESTINO
        return whatsapp.enviar(dest_tel, texto)
    if canal == "sms":
        if not dest_tel:
            return _SIN_DESTINO
        return push_sms.enviar_sms(dest_tel, f"{titulo}: {texto}")
    if canal == "push":
        if not endpoints:
            return _SIN_DESTINO
        ultimo = None
        for ep in endpoints:
            ultimo = push_sms.enviar_push(ep, titulo, texto)
            if ultimo.estado == "enviado":
                return ultimo
        return ultimo
    return _SIN_DESTINO


def _entregar_canal(db, n: Notificacion, r: Residente):
    endpoints = []
    if n.canal == "push":
        endpoints = list(db.scalars(select(SuscripcionPush.endpoint).where(
            SuscripcionPush.edificio_id == n.edificio_id, SuscripcionPush.residente_id == r.id)).all())
    return _entregar_datos_externos(n.canal, n.titulo, n.texto, r.email or "", r.telefono or "", endpoints)


def procesar(db, limite=50):
    """Entrega síncrona en sesión dada (tests o invocación directa)."""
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


def procesar_desacoplado(session_factory, limite=50):
    """Reclama lotes en tx corta, ejecuta I/O fuera de locks DB y persiste el resultado final."""
    resultado = {"enviados": 0, "fallidos": 0, "cancelados": 0}
    trabajos = []
    ahora = utcnow()
    with session_factory() as db:
        # Recupera filas atascadas en 'enviando' cuyo lease expiró (>5 min).
        db.execute(update(Notificacion).where(
            Notificacion.estado == "enviando",
            Notificacion.proximo_intento <= ahora,
        ).values(estado="reintento"))
        filas = db.scalars(select(Notificacion).where(
            Notificacion.estado.in_(["pendiente", "reintento"]), Notificacion.proximo_intento <= ahora)
            .order_by(Notificacion.id).limit(limite).with_for_update(skip_locked=True)).all()
        for n in filas:
            r, ed = db.get(Residente, n.residente_id), db.get(Edificio, n.edificio_id)
            if not r or not r.activo or r.edificio_id != n.edificio_id or not ed or not ed.activo:
                n.estado = "cancelado"
                resultado["cancelados"] += 1
                continue
            n.estado = "enviando"
            n.intentos += 1
            n.proximo_intento = ahora + timedelta(minutes=5)
            endpoints = []
            if n.canal == "push":
                endpoints = list(db.scalars(select(SuscripcionPush.endpoint).where(
                    SuscripcionPush.edificio_id == n.edificio_id, SuscripcionPush.residente_id == r.id)).all())
            trabajos.append((n.id, n.canal, n.titulo, n.texto, r.email or "", r.telefono or "", endpoints, n.intentos))
        db.commit()

    for nid, canal, titulo, texto, dest_email, dest_tel, endpoints, intento_actual in trabajos:
        motivo = ""
        sin_destino = False
        enviado_ok = False
        transitorio = True
        try:
            res = _entregar_datos_externos(canal, titulo, texto, dest_email, dest_tel, endpoints)
            if res is _SIN_DESTINO:
                sin_destino = True
            elif res.estado == "enviado":
                enviado_ok = True
            else:
                transitorio = res.transitorio
                motivo = res.motivo or ""
        except Exception:
            transitorio = True
        with session_factory() as db:
            n = db.get(Notificacion, nid)
            if not n:
                continue
            if sin_destino:
                n.intentos = max(0, intento_actual - 1)
                n.estado = "cancelado"
                resultado["cancelados"] += 1
            elif enviado_ok:
                n.estado, n.ultimo_error = "enviado", ""
                resultado["enviados"] += 1
            else:
                n.estado = "reintento" if transitorio and intento_actual < 5 else "fallido"
                n.ultimo_error = (motivo or "El proveedor no confirmó la entrega; revise su configuración.")[:200]
                n.proximo_intento = utcnow() + timedelta(seconds=min(30 * 2 ** intento_actual, 3600))
                resultado["fallidos"] += 1
            db.commit()
    return resultado
