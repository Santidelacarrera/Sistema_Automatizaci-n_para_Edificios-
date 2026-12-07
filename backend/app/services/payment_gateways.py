"""Adaptadores de pasarelas de pago para comunidades chilenas y SaaS.

Soporta:
- `sandbox`: pasarela local determinista de laboratorio/pruebas (nunca mueve dinero real).
- `transbank`: Webpay Plus REST API v1.2 (ambiente de integración o producción con credenciales explícitas).
- `mercadopago`: Checkout Preferences API + consulta de pago y firma HMAC de webhook (`x-signature`).
- `khipu`: API v3.0 (`/v3/payments`) con autenticación `x-api-key`.

Nunca ejecuta cobros reales sin credenciales configuradas ni simula éxito cuando un proveedor externo falla.
"""
import hashlib
import hmac
import secrets
from urllib.parse import quote, urlparse

import httpx
from fastapi import HTTPException

from ..config import hoy_local, settings, utcnow

PROVEEDORES = ("sandbox", "transbank", "mercadopago", "khipu")


def pasarela_disponible() -> dict:
    """Devuelve las pasarelas realmente operativas según configuración y entorno."""
    proveedores: list[str] = []
    if settings.transbank_commerce_code and settings.transbank_api_key:
        proveedores.append("transbank")
    if settings.mercadopago_access_token:
        proveedores.append("mercadopago")
    if settings.khipu_api_key:
        proveedores.append("khipu")
    if settings.entorno != "produccion":
        proveedores.append("sandbox")
    pref = (settings.payment_gateway_default or "").lower()
    activo = pref if pref in proveedores else (proveedores[0] if proveedores else None)
    return {
        "habilitada": bool(activo),
        "proveedor": activo,
        "proveedores": proveedores,
        "es_sandbox": activo == "sandbox",
    }


def _origenes_retorno_permitidos() -> set[tuple[str, str]]:
    origenes: set[tuple[str, str]] = set()
    for origen in settings.cors_origins.split(","):
        origen = origen.strip().rstrip("/")
        if not origen:
            continue
        p = urlparse(origen)
        if p.scheme in ("http", "https") and p.netloc:
            origenes.add((p.scheme.lower(), p.netloc.lower()))
    return origenes


def _validar_url_retorno(url: str) -> str:
    origenes = _origenes_retorno_permitidos()
    if not url:
        for origen in settings.cors_origins.split(","):
            origen = origen.strip().rstrip("/")
            p = urlparse(origen)
            if p.scheme in ("http", "https") and p.netloc:
                return f"{origen}/mi-depto"
        return "http://localhost:3000/mi-depto"
    url_limpia = url.strip()
    if len(url_limpia) > 220:
        raise HTTPException(422, "URL de retorno demasiado larga")
    parsed = urlparse(url_limpia)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    host = (parsed.hostname or "").lower()
    if scheme not in ("http", "https") or not netloc:
        raise HTTPException(422, "URL de retorno inválida")
    permitido = (scheme, netloc) in origenes or (
        settings.entorno != "produccion" and host in ("localhost", "127.0.0.1")
    )
    if not permitido:
        raise HTTPException(422, "URL de retorno no permitida")
    return url_limpia


def crear_transaccion(proveedor: str, orden_compra: str, sesion_id: str, monto: float,
                      moneda: str = "CLP", url_retorno: str = "") -> dict:
    """Inicia una transacción en la pasarela seleccionada y devuelve `{token, url_pago, modo}`."""
    url_retorno = _validar_url_retorno(url_retorno)
    monto_entero = int(round(float(monto)))
    if monto_entero <= 0:
        raise HTTPException(422, "El monto a pagar debe ser mayor que cero")

    if proveedor == "sandbox":
        if settings.entorno == "produccion":
            raise HTTPException(503, "La pasarela sandbox no está permitida en producción")
        token = f"sbx_{secrets.token_urlsafe(24)}"
        return {
            "token": token,
            "url_pago": f"{url_retorno}?proveedor=sandbox&token_ws={token}",
            "modo": "sandbox_local",
        }

    if proveedor == "transbank":
        if not settings.transbank_commerce_code or not settings.transbank_api_key:
            raise HTTPException(503, "Transbank Webpay Plus no está configurado (faltan TRANSBANK_COMMERCE_CODE / TRANSBANK_API_KEY)")
        base = ("https://webpay3g.transbank.cl" if settings.transbank_env == "produccion"
                else "https://webpay3gint.transbank.cl")
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as client:
                r = client.post(
                    f"{base}/rswebpaytransaction/api/webpay/v1.2/transactions",
                    headers={
                        "Tbk-Api-Key-Id": settings.transbank_commerce_code,
                        "Tbk-Api-Key-Secret": settings.transbank_api_key,
                        "Content-Type": "application/json",
                    },
                    json={
                        "buy_order": orden_compra[:26],
                        "session_id": sesion_id[:61],
                        "amount": monto_entero,
                        "return_url": url_retorno,
                    },
                )
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError("Respuesta inválida")
                return {
                    "token": str(data["token"]),
                    "url_pago": f"{data['url']}?token_ws={data['token']}",
                    "modo": settings.transbank_env,
                }
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            raise HTTPException(503, "Transbank no pudo iniciar la transacción; verifique credenciales y conectividad") from None

    if proveedor == "mercadopago":
        if not settings.mercadopago_access_token:
            raise HTTPException(503, "Mercado Pago no está configurado (falta MERCADOPAGO_ACCESS_TOKEN)")
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as client:
                r = client.post(
                    "https://api.mercadopago.com/checkout/preferences",
                    headers={"Authorization": f"Bearer {settings.mercadopago_access_token}"},
                    json={
                        "external_reference": orden_compra,
                        "items": [{"title": f"Gasto común {orden_compra}", "quantity": 1,
                                   "currency_id": moneda, "unit_price": monto_entero}],
                        "back_urls": {"success": url_retorno, "failure": url_retorno, "pending": url_retorno},
                    },
                )
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError("Respuesta inválida")
                url_mp = (
                    data.get("init_point")
                    if settings.entorno == "produccion"
                    else (data.get("sandbox_init_point") or data.get("init_point"))
                )
                return {
                    "token": str(data["id"]),
                    "url_pago": str(url_mp or ""),
                    "modo": "api",
                }
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            raise HTTPException(503, "Mercado Pago no pudo crear la preferencia de pago") from None

    if proveedor == "khipu":
        if not settings.khipu_api_key:
            raise HTTPException(503, "Khipu no está configurado (falta KHIPU_API_KEY)")
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as client:
                r = client.post(
                    "https://payment-api.khipu.com/v3/payments",
                    headers={"x-api-key": settings.khipu_api_key, "Content-Type": "application/json"},
                    json={
                        "subject": f"Pago comunidad {orden_compra}",
                        "currency": moneda,
                        "amount": monto_entero,
                        "transaction_id": orden_compra,
                        "return_url": url_retorno,
                    },
                )
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError("Respuesta inválida")
                return {
                    "token": str(data["payment_id"]),
                    "url_pago": str(data.get("payment_url") or ""),
                    "modo": "api_v3",
                }
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            raise HTTPException(503, "Khipu no pudo crear el cobro") from None

    raise HTTPException(422, f"Proveedor de pago no soportado: {proveedor}")


def confirmar_transaccion(proveedor: str, token: str, monto_esperado: float, resultado_sandbox: str = "autorizada",
                          *, orden_compra: str = "", payment_id: str = "") -> dict:
    """Confirma el estado de una transacción con el proveedor y verifica el monto."""
    monto_entero = int(round(float(monto_esperado)))
    tok_url = quote(str(token), safe="")
    if proveedor == "sandbox":
        if settings.entorno == "produccion":
            raise HTTPException(503, "Sandbox deshabilitado en producción")
        if resultado_sandbox == "rechazada":
            return {"estado": "rechazada", "codigo_autorizacion": ""}
        return {"estado": "autorizada", "codigo_autorizacion": f"AUTH-{token[-8:].upper()}", "monto": monto_entero}

    if proveedor == "transbank":
        if not settings.transbank_commerce_code or not settings.transbank_api_key:
            raise HTTPException(503, "Transbank no está configurado")
        base = ("https://webpay3g.transbank.cl" if settings.transbank_env == "produccion"
                else "https://webpay3gint.transbank.cl")
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as client:
                r = client.put(
                    f"{base}/rswebpaytransaction/api/webpay/v1.2/transactions/{tok_url}",
                    headers={
                        "Tbk-Api-Key-Id": settings.transbank_commerce_code,
                        "Tbk-Api-Key-Secret": settings.transbank_api_key,
                        "Content-Type": "application/json",
                    },
                )
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError("Respuesta inválida")
        except (httpx.HTTPError, ValueError, TypeError):
            raise HTTPException(503, "No se pudo confirmar la transacción con Transbank") from None
        try:
            monto_resp = int(round(float(data.get("amount", 0))))
        except (ValueError, TypeError):
            raise HTTPException(503, "Respuesta de monto inválida en Transbank") from None
        if monto_resp != monto_entero:
            raise HTTPException(409, "El monto confirmado por Transbank no coincide con la orden")
        buy_order_resp = str(data.get("buy_order") or "").strip()
        if orden_compra and buy_order_resp != orden_compra[:26]:
            raise HTTPException(409, "La orden confirmada por Transbank no coincide con la transacción")
        autorizada = data.get("status") == "AUTHORIZED" and data.get("response_code") == 0
        return {
            "estado": "autorizada" if autorizada else "rechazada",
            "codigo_autorizacion": str(data.get("authorization_code") or ""),
            "monto": monto_entero,
        }

    if proveedor == "mercadopago":
        if not settings.mercadopago_access_token:
            raise HTTPException(503, "Mercado Pago no está configurado")
        hdr_mp = {"Authorization": f"Bearer {settings.mercadopago_access_token}"}
        id_mp = (payment_id or "").strip()
        es_pago_directo = bool(id_mp) or str(token).isdigit()
        tok_mp = quote(id_mp or str(token), safe="")
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as client:
                if es_pago_directo or not orden_compra:
                    r = client.get(f"https://api.mercadopago.com/v1/payments/{tok_mp}", headers=hdr_mp)
                    r.raise_for_status()
                    data = r.json()
                else:
                    r = client.get(
                        "https://api.mercadopago.com/v1/payments/search",
                        headers=hdr_mp,
                        params={"external_reference": orden_compra, "sort": "date_created", "criteria": "desc"},
                    )
                    r.raise_for_status()
                    res_mp = r.json()
                    resultados = res_mp.get("results") if isinstance(res_mp, dict) else None
                    if not isinstance(resultados, list) or not resultados:
                        return {"estado": "iniciada", "codigo_autorizacion": "", "monto": monto_entero}
                    data = next((x for x in resultados if isinstance(x, dict) and str(x.get("status", "")).lower() == "approved"), resultados[0])
                if not isinstance(data, dict):
                    raise ValueError("Respuesta inválida")
        except (httpx.HTTPError, ValueError, TypeError):
            raise HTTPException(503, "No se pudo consultar el pago en Mercado Pago") from None
        try:
            monto_resp = int(round(float(data.get("transaction_amount", 0))))
        except (ValueError, TypeError):
            raise HTTPException(503, "Respuesta de monto inválida en Mercado Pago") from None
        if monto_resp != monto_entero:
            raise HTTPException(409, "El monto informado por Mercado Pago no coincide con la orden")
        curr_mp = str(data.get("currency_id") or "").strip().upper()
        if curr_mp and curr_mp != "CLP":
            raise HTTPException(409, "La moneda informada por Mercado Pago no coincide con CLP")
        ext_ref_resp = str(data.get("external_reference") or "").strip()
        if orden_compra and ext_ref_resp != orden_compra:
            raise HTTPException(409, "La referencia externa de Mercado Pago no coincide con la orden")
        st_mp = str(data.get("status") or "").lower()
        estado_mp = "autorizada" if st_mp == "approved" else ("iniciada" if st_mp in ("pending", "in_process") else "rechazada")
        return {
            "estado": estado_mp,
            "codigo_autorizacion": str(data.get("id") or ""),
            "monto": monto_entero,
        }

    if proveedor == "khipu":
        if not settings.khipu_api_key:
            raise HTTPException(503, "Khipu no está configurado")
        try:
            with httpx.Client(timeout=15, follow_redirects=False) as client:
                r = client.get(
                    f"https://payment-api.khipu.com/v3/payments/{tok_url}",
                    headers={"x-api-key": settings.khipu_api_key},
                )
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError("Respuesta inválida")
        except (httpx.HTTPError, ValueError, TypeError):
            raise HTTPException(503, "No se pudo consultar el cobro en Khipu") from None
        try:
            monto_resp = int(round(float(data.get("amount", 0))))
        except (ValueError, TypeError):
            raise HTTPException(503, "Respuesta de monto inválida en Khipu") from None
        if monto_resp != monto_entero:
            raise HTTPException(409, "El monto informado por Khipu no coincide con la orden")
        curr_kh = str(data.get("currency") or "").strip().upper()
        if curr_kh and curr_kh != "CLP":
            raise HTTPException(409, "La moneda informada por Khipu no coincide con CLP")
        tx_id_resp = str(data.get("transaction_id") or "").strip()
        if orden_compra and tx_id_resp != orden_compra:
            raise HTTPException(409, "La transacción informada por Khipu no coincide con la orden")
        st_kh = str(data.get("status") or "").lower()
        estado_kh = "autorizada" if st_kh == "done" else ("iniciada" if st_kh == "pending" else "rechazada")
        return {
            "estado": estado_kh,
            "codigo_autorizacion": str(data.get("receipt_url") or data.get("payment_id") or "")[:40],
            "monto": monto_entero,
        }

    raise HTTPException(422, f"Proveedor no soportado: {proveedor}")


def verificar_firma_webhook(cuerpo: bytes, firma_header: str | None) -> bool:
    """Verifica firma HMAC-SHA256 del webhook de pasarela con `PAYMENT_WEBHOOK_SECRET`."""
    if not settings.payment_webhook_secret or not firma_header:
        return False
    esperada = hmac.new(settings.payment_webhook_secret.encode(), cuerpo, hashlib.sha256).hexdigest()
    limpia = firma_header.strip().removeprefix("sha256=")
    return hmac.compare_digest(esperada, limpia)


def liquidar_transaccion(db, tx, actor_id: int | None = None) -> None:
    """Asienta en forma idempotente el pago y movimiento contable de una transacción autorizada."""
    from sqlalchemy import select
    from .. import events
    from ..models import Pago
    from ..operations_models import MovimientoContable
    from .finance import deuda_unidad
    from .reconciliation import _aplicar

    if tx.estado != "autorizada":
        return
    ref = f"pasarela:{tx.proveedor}:{tx.orden_compra}"[:80]
    previo = db.scalar(select(Pago).where(Pago.edificio_id == tx.edificio_id, Pago.ref_banco == ref))
    if previo:
        tx.pago_id = previo.id
        return
    pago = Pago(
        edificio_id=tx.edificio_id, unidad_id=tx.unidad_id, monto=tx.monto,
        fecha=hoy_local(), referencia=f"Pago {tx.proveedor} {tx.orden_compra} ({tx.codigo_autorizacion})"[:200],
        ref_banco=ref, conciliado=True,
    )
    db.add(pago)
    db.flush()
    _aplicar(db, tx.unidad_id, float(tx.monto), pago)
    tx.pago_id = pago.id
    db.add(MovimientoContable(
        edificio_id=tx.edificio_id, fecha=hoy_local(), periodo=hoy_local().strftime("%Y-%m"),
        tipo="ingreso", categoria="cobranza_pasarela", cuenta_debe="caja_banco",
        cuenta_haber="cuentas_por_cobrar", concepto=f"Cobro pasarela {tx.orden_compra}",
        monto=tx.monto, estado="confirmado", unidad_id=tx.unidad_id, pago_id=pago.id,
        creado_por=actor_id or tx.residente_id,
    ))
    events.publish(
        db, tx.edificio_id, "pago.conciliado",
        {"unidad_id": tx.unidad_id, "monto": float(tx.monto), "deuda": deuda_unidad(db, tx.unidad_id)},
    )


def aplicar_confirmacion(db, tx, res: dict, actor_id: int | None = None) -> None:
    """Aplica el resultado ya consultado de la pasarela bajo bloqueo transaccional y lo liquida."""
    tx.estado = res["estado"]
    tx.codigo_autorizacion = res.get("codigo_autorizacion", "")
    if tx.estado != "iniciada":
        tx.confirmado_at = utcnow()
    if tx.estado == "autorizada":
        liquidar_transaccion(db, tx, actor_id=actor_id)


def confirmar_y_liquidar(db, tx, resultado_sandbox: str = "autorizada", actor_id: int | None = None,
                         payment_id: str = "") -> None:
    """Confirma una transacción iniciada ante la pasarela y la liquida si queda autorizada."""
    res = confirmar_transaccion(
        tx.proveedor, tx.token_pasarela, float(tx.monto), resultado_sandbox,
        orden_compra=tx.orden_compra, payment_id=payment_id,
    )
    aplicar_confirmacion(db, tx, res, actor_id=actor_id)
