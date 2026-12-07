import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Edificio, MensajeWA, Rol
from ..services import finance, wa_conversacion, whatsapp
from ..services.cache import cache_invalidate

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

AYUDA = ("Hola {nombre} 👋 Puedo ayudarte con:\n• Reservar visita (ej: «visita Juan mañana 18:00»)\n"
         "• Reservar quincho\n• Consultar tu deuda")


@router.get("/whatsapp")
def whatsapp_verify(request: Request):
    """Verificación de suscripción del webhook oficial de WhatsApp Business Cloud API (Meta)."""
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge")
    if mode == "subscribe" and settings.whatsapp_verify_token and token and \
            hmac.compare_digest(settings.whatsapp_verify_token, token):
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(challenge or "")
    raise HTTPException(403, "Verificación de webhook rechazada")


@router.post("/whatsapp/cloud")
async def whatsapp_cloud_webhook(request: Request, x_hub_signature_256: str | None = Header(None),
                                 db: Session = Depends(get_db)):
    """Webhook oficial de WhatsApp Business Cloud API (Meta) con verificación HMAC-SHA256."""
    cuerpo = await request.body()
    if not whatsapp.verificar_firma_meta(cuerpo, x_hub_signature_256):
        raise HTTPException(401, "Firma de webhook de Meta inválida")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(422, "JSON inválido") from None
    if not isinstance(payload, dict):
        raise HTTPException(422, "Payload JSON debe ser un objeto")
    parsed = whatsapp.parse_cloud_webhook(payload)
    if not parsed:
        return {"ignorado": True}
    telefono, texto, msg_id = parsed
    if msg_id:
        db.add(MensajeWA(msg_id=msg_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"duplicado": True}
    r = whatsapp.identificar_residente(db, telefono)
    if not r:
        envio = whatsapp.enviar(telefono, "No encontramos tu número en ningún edificio. Contacta a la administración.")
        return {"residente": None, "envio": envio.estado}
    ed = db.get(Edificio, r.edificio_id)
    if not ed or not ed.activo:
        return {"residente": r.id, "edificio_inactivo": True}
    respuestas = wa_conversacion.continuar(db, r, telefono, texto)
    intent = "conversacion" if respuestas is not None else whatsapp.clasificar(texto)
    if respuestas is None and intent == "reservar_visita":
        respuestas = wa_conversacion.iniciar_visita(db, r, telefono, texto)
    if respuestas is not None:
        db.commit()
        envios = []
        for item in respuestas:
            res = whatsapp.enviar_imagen(telefono, item.png, item.texto) if item.png else whatsapp.enviar(telefono, item.texto)
            envios.append(res.estado)
        return {"residente": r.id, "intent": intent, "respuesta": respuestas[0].texto, "envio": envios[-1]}
    if intent == "consultar_deuda":
        if r.rol == Rol.conserje:
            resp = "No tienes permisos para consultar información financiera."
        else:
            resp = f"Tu deuda actual es ${finance.deuda_unidad(db, r.unidad_id):,.0f}."
    elif intent == "reservar_quincho":
        resp = "Indícanos fecha y horario para reservar el quincho; validaremos la normativa del edificio."
    else:
        resp = AYUDA.format(nombre=(r.nombre.split() or ["residente"])[0])
    envio = whatsapp.enviar(telefono, resp)
    return {"residente": r.id, "intent": intent, "respuesta": resp, "envio": envio.estado}


@router.post("/whatsapp")
async def whatsapp_webhook(request: Request, x_webhook_token: str | None = Header(None),
                           db: Session = Depends(get_db)):
    # Token compartido configurado en Evolution API; sin él, cualquiera podría suplantar residentes.
    if not settings.whatsapp_webhook_token or not x_webhook_token or \
            not hmac.compare_digest(settings.whatsapp_webhook_token, x_webhook_token):
        raise HTTPException(401, "Webhook no autorizado")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(422, "JSON inválido") from None
    if not isinstance(payload, dict):
        raise HTTPException(422, "Payload JSON debe ser un objeto")
    parsed = whatsapp.parse_evolution(payload)
    if not parsed:
        return {"ignorado": True}
    telefono, texto = parsed
    msg_id = whatsapp.id_mensaje(payload)
    if msg_id:  # Evolution reintenta los webhooks: un mismo mensaje no se procesa dos veces
        db.add(MensajeWA(msg_id=msg_id))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"duplicado": True}
    r = whatsapp.identificar_residente(db, telefono)
    if not r:
        envio = whatsapp.enviar(telefono, "No encontramos tu número en ningún edificio. Contacta a la administración.")
        return {"residente": None, "envio": envio.estado}
    ed = db.get(Edificio, r.edificio_id)
    if not ed or not ed.activo:
        return {"residente": r.id, "edificio_inactivo": True}
    # Conversación en curso (p. ej. confirmando una visita): se sigue antes de clasificar el mensaje.
    respuestas = wa_conversacion.continuar(db, r, telefono, texto)
    intent = "conversacion" if respuestas is not None else whatsapp.clasificar(texto)
    if respuestas is None and intent == "reservar_visita":
        respuestas = wa_conversacion.iniciar_visita(db, r, telefono, texto)
    if respuestas is not None:
        db.commit()
        envios = []
        for resp in respuestas:
            res = whatsapp.enviar_imagen(telefono, resp.png, resp.texto) if resp.png else whatsapp.enviar(telefono, resp.texto)
            envios.append(res.estado)
        return {"residente": r.id, "intent": intent, "respuesta": respuestas[0].texto, "envio": envios[-1]}
    if intent == "consultar_deuda":
        if r.rol == Rol.conserje:
            resp = "No tienes permisos para consultar información financiera."
        else:
            resp = f"Tu deuda actual es ${finance.deuda_unidad(db, r.unidad_id):,.0f}."
    elif intent == "reservar_quincho":
        resp = "Indícanos fecha y horario para reservar el quincho; validaremos la normativa del edificio."
    else:
        resp = AYUDA.format(nombre=(r.nombre.split() or ["residente"])[0])
    envio = whatsapp.enviar(telefono, resp)
    return {"residente": r.id, "intent": intent, "respuesta": resp, "envio": envio.estado,
            "motivo_envio": envio.motivo}


@router.post("/pagos/{proveedor}")
async def pagos_webhook(
    proveedor: str,
    request: Request,
    x_signature: str | None = Header(None),
    x_webhook_signature: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """Webhook firmado HMAC-SHA256 para notificaciones asincrónicas de pasarelas de pago."""
    from sqlalchemy import select
    from ..models import Evento
    from ..operations_models import TransaccionPasarela
    from ..services import payment_gateways
    from ..services.transactions import bloquear_edificio

    prov = proveedor.lower()
    if prov not in ("transbank", "mercadopago", "khipu"):
        raise HTTPException(404, "Proveedor no soportado")
    cuerpo = await request.body()
    if not payment_gateways.verificar_firma_webhook(cuerpo, x_signature or x_webhook_signature):
        raise HTTPException(401, "Firma de webhook inválida")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(422, "JSON inválido") from None
    if not isinstance(payload, dict):
        raise HTTPException(422, "Payload JSON debe ser un objeto")
    if prov == "mercadopago":
        tipo_evento = str(payload.get("type") or payload.get("topic") or "").strip().lower()
        if tipo_evento and tipo_evento != "payment":
            return {"ok": True, "ignorado": True, "tipo": tipo_evento}
    data = payload.get("data")
    token = str(payload.get("token") or payload.get("token_ws") or payload.get("payment_id")
                or (data.get("id") if isinstance(data, dict) else None) or "").strip()
    orden = str(payload.get("orden_compra") or payload.get("buy_order")
                or payload.get("external_reference") or "").strip()
    if not token and not orden:
        raise HTTPException(422, "Falta identificador de transacción")
    tx = None
    if token:
        tx = db.scalar(select(TransaccionPasarela).where(
            TransaccionPasarela.proveedor == prov,
            TransaccionPasarela.token_pasarela == token,
        ))
    if not tx and orden:
        tx = db.scalar(select(TransaccionPasarela).where(
            TransaccionPasarela.proveedor == prov,
            TransaccionPasarela.orden_compra == orden,
        ))
    if not tx and prov == "mercadopago" and token and settings.mercadopago_access_token:
        import httpx
        from urllib.parse import quote
        try:
            with httpx.Client(timeout=10, follow_redirects=False) as client:
                resp_mp = client.get(
                    f"https://api.mercadopago.com/v1/payments/{quote(token, safe='')}",
                    headers={"Authorization": f"Bearer {settings.mercadopago_access_token}"},
                )
                if resp_mp.is_success:
                    ext_ref = str((resp_mp.json() or {}).get("external_reference") or "").strip()
                    if ext_ref:
                        tx = db.scalar(select(TransaccionPasarela).where(
                            TransaccionPasarela.proveedor == "mercadopago",
                            TransaccionPasarela.orden_compra == ext_ref,
                        ))
        except Exception:
            tx = None
    if not tx:
        raise HTTPException(404, "Transacción no encontrada")
    if tx.estado == "iniciada":
        tx_id, tx_ed_id = tx.id, tx.edificio_id
        prov_val, tok_val, monto_val, orden_val = tx.proveedor, tx.token_pasarela, float(tx.monto), tx.orden_compra
        db.commit()  # libera lectura antes de consultar la pasarela externa
        res = payment_gateways.confirmar_transaccion(
            prov_val, tok_val, monto_val, orden_compra=orden_val, payment_id=(token if prov == "mercadopago" else ""),
        )
        # Mismo orden de bloqueo que /pagos/pasarela/* (Edificio -> TransaccionPasarela) para evitar deadlocks en PostgreSQL.
        bloquear_edificio(db, tx_ed_id)
        tx = db.scalar(select(TransaccionPasarela).where(TransaccionPasarela.id == tx_id).with_for_update())
        if tx and tx.estado == "iniciada":
            payment_gateways.aplicar_confirmacion(db, tx, res)
            db.add(Evento(edificio_id=tx.edificio_id, tipo=f"pasarela.{tx.estado}",
                          payload={"tx_id": tx.id, "pago_id": tx.pago_id, "fuente": "webhook"}))
            db.commit()
            cache_invalidate(f"dash:{tx.edificio_id}")
    return {"ok": True, "id": tx.id, "estado": tx.estado, "pago_id": tx.pago_id}
