"""Outbox transaccional. Nunca hace llamadas de red al crear una notificación."""
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, update

from ..config import utcnow
from ..models import Edificio, Residente, Rol
from ..operations_models import Notificacion, SuscripcionPush
from . import email, push_sms, whatsapp


def notificar(db, edificio_id, residentes, titulo, texto, clave=None, externos=True):
    clave = str(clave or uuid4())[:120]
    titulo_limpio = str(titulo or "")[:160]
    activos = [r for r in residentes if r and r.activo and r.edificio_id == edificio_id]
    if not activos:
        return 0
    rids = [r.id for r in activos]
    con_push: set[int] = set()
    if externos and push_sms.push_configurado():
        con_push = set(db.scalars(select(SuscripcionPush.residente_id).where(
            SuscripcionPush.edificio_id == edificio_id, SuscripcionPush.residente_id.in_(rids))))
    existentes = set(db.execute(select(Notificacion.residente_id, Notificacion.canal).where(
        Notificacion.clave == clave, Notificacion.residente_id.in_(rids))).all())
    email_ok = externos and email.configurado()
    wa_ok = externos and whatsapp.configurado()
    sms_ok = externos and push_sms.sms_configurado()
    nuevas = []
    for r in activos:
        canales = ["app"]
        if email_ok and r.email:
            canales.append("email")
        if wa_ok and r.telefono:
            canales.append("whatsapp")
        if sms_ok and r.telefono:
            canales.append("sms")
        if r.id in con_push:
            canales.append("push")
        for canal in canales:
            if (r.id, canal) in existentes:
                continue
            existentes.add((r.id, canal))
            nuevas.append(Notificacion(
                edificio_id=edificio_id, residente_id=r.id, clave=clave, canal=canal,
                titulo=titulo_limpio, texto=texto, estado="disponible" if canal == "app" else "pendiente",
            ))
    if nuevas:
        db.add_all(nuevas)
        db.flush()
    return len(nuevas)


def administradores(db, edificio_id):
    return db.scalars(select(Residente).where(Residente.edificio_id == edificio_id,
                                             Residente.activo.is_(True), Residente.rol == Rol.admin)).all()


_SIN_DESTINO = object()


def _entregar_datos_externos(canal: str, titulo: str, texto: str, dest_email: str, dest_tel: str,
                             endpoints: list[str], edificio_nombre: str = "Administración"):
    if canal == "email":
        if not dest_email:
            return _SIN_DESTINO
        es_html = (texto or "").lstrip().lower().startswith(("<!doctype", "<html"))
        html = texto if es_html else email.render(
            email.PLANTILLA_NOTIFICACION, edificio=edificio_nombre, titulo=titulo, mensaje=texto,
        )
        return email.enviar(dest_email, titulo, html)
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


def _entregar_canal(db, n: Notificacion, r: Residente, ed: Edificio | None = None):
    endpoints = []
    if n.canal == "push":
        endpoints = list(db.scalars(select(SuscripcionPush.endpoint).where(
            SuscripcionPush.edificio_id == n.edificio_id, SuscripcionPush.residente_id == r.id)).all())
    return _entregar_datos_externos(
        n.canal, n.titulo, n.texto, r.email or "", r.telefono or "", endpoints,
        ed.nombre if ed else "Administración",
    )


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
            res = _entregar_canal(db, n, r, ed)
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
        if filas:
            res_map = {r.id: r for r in db.scalars(select(Residente).where(Residente.id.in_({n.residente_id for n in filas})))}
            ed_map = {e.id: e for e in db.scalars(select(Edificio).where(Edificio.id.in_({n.edificio_id for n in filas})))}
            push_rids = {n.residente_id for n in filas if n.canal == "push"}
            push_map: dict[tuple[str, int], list[str]] = {}
            if push_rids:
                for sp in db.scalars(select(SuscripcionPush).where(SuscripcionPush.residente_id.in_(push_rids))):
                    push_map.setdefault((sp.edificio_id, sp.residente_id), []).append(sp.endpoint)
        else:
            res_map, ed_map, push_map = {}, {}, {}
        for n in filas:
            r, ed = res_map.get(n.residente_id), ed_map.get(n.edificio_id)
            if not r or not r.activo or r.edificio_id != n.edificio_id or not ed or not ed.activo:
                n.estado = "cancelado"
                resultado["cancelados"] += 1
                continue
            n.estado = "enviando"
            n.intentos += 1
            n.proximo_intento = ahora + timedelta(minutes=5)
            endpoints = push_map.get((n.edificio_id, r.id), []) if n.canal == "push" else []
            trabajos.append((n.id, n.canal, n.titulo, n.texto, r.email or "", r.telefono or "", endpoints, n.intentos, ed.nombre))
        db.commit()

    for nid, canal, titulo, texto, dest_email, dest_tel, endpoints, intento_actual, ed_nombre in trabajos:
        motivo = ""
        sin_destino = False
        enviado_ok = False
        transitorio = True
        try:
            res = _entregar_datos_externos(canal, titulo, texto, dest_email, dest_tel, endpoints, ed_nombre)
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
            # Verifica que nadie reclamó este envío tras expirar el lease mientras hacíamos I/O.
            n = db.scalar(select(Notificacion).where(
                Notificacion.id == nid,
                Notificacion.estado == "enviando",
                Notificacion.intentos == intento_actual,
            ).with_for_update())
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


def reintentar_fallidos(db, edificio_id: str, ids: list[int] | None = None) -> int:
    """Reencola entregas externas fallidas de un edificio para que el worker las reintente sin duplicar filas."""
    from .transactions import bloquear_edificio
    bloquear_edificio(db, edificio_id)
    stmt = (
        update(Notificacion)
        .where(
            Notificacion.edificio_id == edificio_id,
            Notificacion.canal != "app",
            Notificacion.estado == "fallido",
        )
    )
    if ids:
        stmt = stmt.where(Notificacion.id.in_(ids))
    res = db.execute(stmt.values(estado="pendiente", intentos=0, proximo_intento=utcnow(), ultimo_error=""))
    db.flush()
    return int(res.rowcount or 0)


def resumen_entregas(db, edificio_id: str) -> dict:
    """Conteo agregado de entregas externas por estado y canal mediante una sola consulta SQL."""
    from sqlalchemy import func
    estados = ("pendiente", "enviando", "reintento", "enviado", "fallido", "cancelado")
    resumen = {est: 0 for est in estados}
    por_canal: dict[str, dict[str, int]] = {}
    filas = db.execute(
        select(Notificacion.canal, Notificacion.estado, func.count(Notificacion.id))
        .where(Notificacion.edificio_id == edificio_id, Notificacion.canal != "app")
        .group_by(Notificacion.canal, Notificacion.estado)
    ).all()
    total = 0
    for canal, est, cnt in filas:
        n = int(cnt or 0)
        total += n
        if est in resumen:
            resumen[est] += n
        canal_dict = por_canal.setdefault(canal, {"total": 0})
        canal_dict[est] = canal_dict.get(est, 0) + n
        canal_dict["total"] += n
    resumen["total"] = total
    resumen["por_canal"] = por_canal
    return resumen
