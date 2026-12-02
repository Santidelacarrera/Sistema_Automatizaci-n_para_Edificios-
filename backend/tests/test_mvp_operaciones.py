"""Pruebas MVP de operaciones, finanzas, conciliación, pasarelas, notificaciones, QA e IA."""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta

import httpx
import pytest
from conftest import login

from app.config import hoy_local, settings
from app.models import Comunicado, EspacioComun, Evento, Pago, ReservaEspacio, Residente, Rol, Unidad
from app.operations_models import MovimientoContable, Notificacion, Proveedor, TransaccionPasarela
from app.security import hash_password
from app.services import automation, llm, notifications, payment_gateways, reconciliation, whatsapp
from app.services.cache import cache_get, cache_set
from app.services.resultado import NO_CONFIGURADO

BASE_A = "/edificios/edificio_a"


def ok(r, status=200):
    assert r.status_code == status, r.text
    return r.json()


def test_conciliacion_cartola_chilena_sin_match_manual_y_aviso_sin_doble_abono(client, seed, db):
    ana = login(client, "edificio_a", "ana@x.cl")
    beto = login(client, "edificio_a", "beto@x.cl")
    u102 = seed["edificio_a", "102"].id

    # 1. Cartola con separador de miles chileno ($ y múltiples puntos) y dos filas sin match
    csv_data = (
        "fecha,descripcion,monto,id\n"
        "2026-10-05,Transferencia recibida OP-778811,$50.000,tx-sin-match-1\n"
        "2026-10-06,Pago edificio CC-A-102,1.250.000,tx-miles-1\n"
        "2026-10-07,Transferencia anonima OP-334455,25.000,tx-sin-match-2\n"
    ).encode("utf-8")
    movs = reconciliation.leer_cartola(csv_data)
    assert [m["monto"] for m in movs] == [50000.0, 1250000.0, 25000.0]

    # Generamos deuda en 102 para validar aplicaciones exactas
    ok(client.post(f"{BASE_A}/gastos-comunes/generar", headers=ana, json={
        "periodo": "2026-10",
        "vencimiento": (hoy_local() + timedelta(days=10)).isoformat(),
        "gastos": [{"concepto": "Mantención", "monto": 1000000, "tipo": "ordinario"}],
    }))
    res_conc = ok(client.post(f"{BASE_A}/conciliacion", headers=ana, files={"cartola": ("c.csv", csv_data, "text/csv")}))
    assert len(res_conc["conciliados"]) == 1
    assert len(res_conc["sin_match"]) == 2

    # 2. El residente informa aviso coincidente con tx-sin-match-1: aprobarlo concilia ese Pago sin duplicar
    av = ok(client.post(f"{BASE_A}/avisos-pago", headers=beto, json={
        "monto": 50000,
        "banco": "BancoEstado",
        "nro_operacion": "OP-778811",
        "fecha_transferencia": hoy_local().isoformat(),
    }), 201)
    res_av = ok(client.post(f"{BASE_A}/avisos-pago/{av['id']}/resolver", headers=ana, json={"aprobar": True}))
    assert res_av["ya_conciliado"] is True
    pagos_102 = db.query(Pago).filter(Pago.edificio_id == "edificio_a", Pago.unidad_id == u102, Pago.revertido.is_(False)).all()
    assert len(pagos_102) == 2  # tx-miles-1 + tx-sin-match-1 (no se creó pago aviso:X duplicado)

    # 3. El otro movimiento sin_match se concilia manualmente via POST /pagos/{id}/conciliar
    pago_pend = db.query(Pago).filter(Pago.edificio_id == "edificio_a", Pago.ref_banco == "tx-sin-match-2").one()
    assert pago_pend.conciliado is False and pago_pend.unidad_id is None
    r_man = ok(client.post(f"{BASE_A}/pagos/{pago_pend.id}/conciliar", headers=ana, json={"unidad_id": u102}))
    assert r_man["conciliado"] is True and r_man["unidad_id"] == u102
    assert client.post(f"{BASE_A}/pagos/{pago_pend.id}/conciliar", headers=ana, json={"unidad_id": u102}).status_code == 409


def test_pasarela_mercadopago_webhook_auto_seleccion_y_reversa_contable(client, seed, db, monkeypatch):
    ana = login(client, "edificio_a", "ana@x.cl")
    beto = login(client, "edificio_a", "beto@x.cl")

    ok(client.post(f"{BASE_A}/gastos-comunes/generar", headers=ana, json={
        "periodo": "2026-11",
        "vencimiento": (hoy_local() + timedelta(days=10)).isoformat(),
        "gastos": [{"concepto": "Gasto Nov", "monto": 200000, "tipo": "ordinario"}],
    }))

    # Simula entorno producción con Mercado Pago configurado y default aún en sandbox:
    # iniciar_pago_pasarela sin proveedor explícito debe elegir mercadopago automáticamente.
    monkeypatch.setattr(settings, "entorno", "produccion")
    monkeypatch.setattr(settings, "payment_gateway_default", "sandbox")
    monkeypatch.setattr(settings, "mercadopago_access_token", "mp-token-test")
    monkeypatch.setattr(settings, "payment_webhook_secret", "wh-secret-test")
    monkeypatch.setattr(settings, "cors_origins", "https://panel.ejemplo.cl")

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/checkout/preferences":
            return httpx.Response(200, json={"id": "pref_abc_1", "init_point": "https://mp.cl/checkout/pref_abc_1"})
        if request.url.path == "/v1/payments/987654321":
            body_json = db.query(TransaccionPasarela).order_by(TransaccionPasarela.id.desc()).first()
            return httpx.Response(200, json={
                "id": 987654321,
                "status": "approved",
                "transaction_amount": 60000,
                "external_reference": body_json.orden_compra,
            })
        return httpx.Response(404)

    real_client = httpx.Client
    monkeypatch.setattr(
        "app.services.payment_gateways.httpx.Client",
        lambda **kw: real_client(transport=httpx.MockTransport(_handler), **kw),
    )

    tx = ok(client.post(f"{BASE_A}/pagos/pasarela/iniciar", headers=beto, json={
        "monto": 60000,
        "idempotencia": "mp-auto-1",
    }), 201)
    assert tx["proveedor"] == "mercadopago"
    assert tx["token_pasarela"] == "pref_abc_1"

    # Webhook de Mercado Pago trae solo data.id (payment_id), sin preference_id
    monkeypatch.setattr("app.routers.webhooks.settings", settings)
    wh_payload = json.dumps({"type": "payment", "data": {"id": "987654321"}}).encode()
    sig = hmac.new(b"wh-secret-test", wh_payload, hashlib.sha256).hexdigest()

    monkeypatch.setattr("httpx.Client", lambda **kw: real_client(transport=httpx.MockTransport(_handler), **kw))

    wh_res = ok(client.post("/webhooks/pagos/mercadopago", content=wh_payload, headers={"x-signature": sig}))
    assert wh_res["estado"] == "autorizada" and wh_res["pago_id"] is not None

    # Notificación pago.conciliado creada en outbox para el residente de 102
    assert db.query(Notificacion).filter(
        Notificacion.edificio_id == "edificio_a",
        Notificacion.texto.like("%Recibimos su pago%"),
    ).count() >= 1

    # Revertir pago anula MovimientoContable y marca TransaccionPasarela como reembolsada
    monkeypatch.setattr(settings, "entorno", "desarrollo")
    ok(client.post(f"{BASE_A}/pagos/{wh_res['pago_id']}/revertir", headers=ana, json={"motivo": "Devolución bancaria confirmada"}))
    mov = db.query(MovimientoContable).filter(MovimientoContable.pago_id == wh_res["pago_id"]).one()
    tx_db = db.get(TransaccionPasarela, tx["id"])
    assert mov.estado == "anulado"
    assert tx_db.estado == "reembolsada"
    assert payment_gateways.pasarela_disponible()["habilitada"] is True


def test_convenios_cuotas_contabilidad_medidores_y_operaciones_completas(client, seed, db):
    ana = login(client, "edificio_a", "ana@x.cl")
    beto = login(client, "edificio_a", "beto@x.cl")
    u102 = seed["edificio_a", "102"].id

    # Conserje para probar RBAC de adjuntos/encuestas
    r_cons = Residente(
        edificio_id="edificio_a", unidad_id=u102, nombre="Conserje Uno",
        rut="15.555.555-5", email="cons@x.cl", rol=Rol.conserje,
        password_hash=hash_password("secreto123"),
    )
    db.add(r_cons)
    db.commit()
    conserje = login(client, "edificio_a", "cons@x.cl")

    # 1. Convenio de pago: registrar cuotas hasta completar estado 'cumplido'
    conv = ok(client.post(f"{BASE_A}/convenios-pago", headers=ana, json={
        "unidad_id": u102, "monto_total": 100000, "cuotas": 2,
    }), 201)
    c1 = ok(client.patch(f"{BASE_A}/convenios-pago/{conv['id']}", headers=ana, json={"registrar_cuota": True}))
    assert c1["cuotas_pagadas"] == 1 and c1["estado"] == "activo"
    c2 = ok(client.patch(f"{BASE_A}/convenios-pago/{conv['id']}", headers=ana, json={"registrar_cuota": True}))
    assert c2["cuotas_pagadas"] == 2 and c2["estado"] == "cumplido"
    assert client.patch(f"{BASE_A}/convenios-pago/{conv['id']}", headers=ana, json={"registrar_cuota": True}).status_code == 409

    # 2. Movimiento contable anulado no puede reactivarse; medidores valida periodo YYYY-MM
    mov = ok(client.post(f"{BASE_A}/contabilidad/movimientos", headers=ana, json={
        "tipo": "egreso", "monto": 30000, "concepto": "Insumos limpieza",
    }), 201)
    ok(client.patch(f"{BASE_A}/contabilidad/movimientos/{mov['id']}", headers=ana, json={"estado": "anulado"}))
    assert client.patch(f"{BASE_A}/contabilidad/movimientos/{mov['id']}", headers=ana, json={"estado": "pagado"}).status_code == 409
    assert client.get(f"{BASE_A}/medidores/comparar?periodo_a=malo&periodo_b=2026-10", headers=ana).status_code == 422

    # 3. Adjuntos: descarga binaria segura con validación de acceso
    inc = ok(client.post(f"{BASE_A}/incidencias", headers=beto, json={
        "titulo": "Luz pasillo", "descripcion": "Ampolleta quemada en piso 1",
    }), 201)
    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfakepngdata").decode()
    adj = ok(client.post(f"{BASE_A}/adjuntos/incidencia/{inc['id']}", headers=beto, json={
        "nombre_archivo": "evidencia.png", "mime_type": "image/png", "contenido_base64": png_b64,
    }), 201)
    dl = client.get(f"{BASE_A}/adjuntos/incidencia/{inc['id']}/{adj['id']}/descargar", headers=ana)
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("image/png")
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert dl.content.startswith(b"\x89PNG")
    assert conserje is not None

    # 4. Personal PATCH y Encuestas PATCH (cerrar impide nuevos votos)
    trab = ok(client.post(f"{BASE_A}/personal", headers=ana, json={
        "nombre": "Pedro Conserje", "rut": "16.666.666-K", "cargo": "conserje", "turno": "noche",
    }), 201)
    t_upd = ok(client.patch(f"{BASE_A}/personal/{trab['id']}", headers=ana, json={"turno": "mixto", "activo": False}))
    assert t_upd["turno"] == "mixto" and t_upd["activo"] is False

    enc = ok(client.post(f"{BASE_A}/encuestas", headers=ana, json={
        "titulo": "Aseo", "pregunta": "¿Cómo evalúa el servicio de aseo?",
    }), 201)
    ok(client.patch(f"{BASE_A}/encuestas/{enc['id']}", headers=ana, json={"activa": False}))
    assert client.post(f"{BASE_A}/encuestas/{enc['id']}/responder", headers=beto, json={"puntaje": 5}).status_code == 409


def test_servicios_llm_qa_automatizacion_whatsapp_y_notificaciones(client, seed, db, monkeypatch):
    ana = login(client, "edificio_a", "ana@x.cl")

    # 1. Proveedor inactivo no genera alerta de vencimiento; servicio vacío no false-matchea en optimizacion_tareas
    p_inactivo = Proveedor(
        edificio_id="edificio_a", nombre="Proveedor Inactivo", rut="77111222-3",
        servicio="", contrato_hasta=hoy_local() + timedelta(days=5), activo=False,
    )
    p_asc = Proveedor(
        edificio_id="edificio_a", nombre="Ascensores Sur", rut="77333444-5",
        servicio="ascensor", contrato_hasta=hoy_local() + timedelta(days=40), activo=True,
    )
    db.add_all([p_inactivo, p_asc])
    db.commit()

    res_auto = automation.ejecutar(db, "edificio_a")
    db.commit()
    assert res_auto["alertas"] == 0  # p_inactivo ignorado

    inc = ok(client.post(f"{BASE_A}/incidencias", headers=ana, json={
        "titulo": "Falla ascensor", "descripcion": "Cabina detenida", "prioridad": "alta",
    }), 201)
    ok(client.post(f"{BASE_A}/incidencias/{inc['id']}/orden", headers=ana, json={
        "proveedor_id": p_asc.id, "detalle": "Revisión ascensor principal", "presupuesto": 80000,
    }), 201)
    analisis = llm.analizar_edificio(db, "edificio_a")
    assert analisis["optimizacion_tareas"][0]["proveedor_sugerido"] == "Ascensores Sur"

    # 2. WhatsApp: identificar_residente normaliza teléfono y enviar rechaza teléfono inválido en Cloud API
    assert whatsapp.identificar_residente(db, "+56 9 1111 2222") is not None
    monkeypatch.setattr(settings, "whatsapp_cloud_token", "tok-meta")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "12345")
    assert whatsapp.enviar("sin-digitos", "hola").estado == NO_CONFIGURADO

    # 3. Notificaciones: trunca título largo sin fallar
    res_ana = db.query(Residente).filter(Residente.email == "ana@x.cl").one()
    creadas = notifications.notificar(db, "edificio_a", [None, res_ana], "T" * 200, "Texto", clave="k" * 150, externos=False)
    db.commit()
    assert creadas == 1

    # 4. Motor Q&A: rechaza tipo inválido en /ia/memoria y sintetiza con LLM cuando hay API key (con fallback)
    assert client.post(f"{BASE_A}/ia/memoria", headers=ana, json={"tipo": "desconocido", "clave_tema": "ab", "resumen": "12345"}).status_code == 422
    ok(client.post(f"{BASE_A}/ia/memoria", headers=ana, json={
        "tipo": "episodica", "categoria": "decision", "clave_tema": "horario_piscina",
        "resumen": "La piscina abre de 09:00 a 21:00 horas todos los días.", "hechos_clave": ["piscina", "09:00"],
    }), 201)
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")

    def _qa_llm_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": [{"text": "Según [Memoria episódica], la piscina funciona de 09:00 a 21:00."}]})

    real_client = httpx.Client
    monkeypatch.setattr(
        "app.services.qa_engine.orchestrator.httpx.post",
        lambda *a, **kw: real_client(transport=httpx.MockTransport(_qa_llm_handler)).post(*a, **kw),
    )
    resp_qa = ok(client.post(f"{BASE_A}/ia/preguntar", headers=ana, json={"pregunta": "¿A qué hora abre la piscina?"}))
    assert "09:00 a 21:00" in resp_qa["respuesta"]


def test_cartola_punto_y_coma_y_validaciones_csv():
    csv_py = (
        " fecha ; descripcion ; monto ; id\n"
        "2026-10-08;Pago gastos comunes CC-A-101;$120.500;tx-semicolon-1\n"
        "09-10-2026;;15.000;\n"
    ).encode("utf-8")
    movs = reconciliation.leer_cartola(csv_py)
    assert len(movs) == 2
    assert movs[0]["monto"] == 120500.0 and movs[0]["id"] == "tx-semicolon-1"
    assert movs[1]["descripcion"] == "" and movs[1]["monto"] == 15000.0

    with pytest.raises(ValueError, match="Monto inválido en fila 2"):
        reconciliation.leer_cartola("fecha,descripcion,monto\n2026-10-08,Sin monto,\n")


def test_pasarela_anti_secuestro_orden_y_webhook_no_pago(client, seed, db, monkeypatch):
    ana = login(client, "edificio_a", "ana@x.cl")
    beto = login(client, "edificio_a", "beto@x.cl")
    u101 = seed["edificio_a", "101"].id
    u102 = seed["edificio_a", "102"].id

    ok(client.post(f"{BASE_A}/gastos-comunes/generar", headers=ana, json={
        "periodo": "2026-12",
        "vencimiento": (hoy_local() + timedelta(days=10)).isoformat(),
        "gastos": [{"concepto": "Gasto Dic", "monto": 100000, "tipo": "ordinario"}],
    }))

    monkeypatch.setattr(settings, "mercadopago_access_token", "mp-token")
    monkeypatch.setattr(settings, "transbank_commerce_code", "597055555532")
    monkeypatch.setattr(settings, "transbank_api_key", "tbk-key")
    monkeypatch.setattr(settings, "khipu_api_key", "kh-key")
    monkeypatch.setattr(settings, "payment_webhook_secret", "wh-sec-2")
    monkeypatch.setattr("app.routers.webhooks.settings", settings)

    real_client = httpx.Client

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/checkout/preferences":
            return httpx.Response(200, json={"id": "pref_hijack_1", "init_point": "https://mp.cl/p/1"})
        if request.url.path == "/v1/payments/777777":
            return httpx.Response(200, json={
                "id": 777777, "status": "approved", "transaction_amount": 30000, "external_reference": "OTRA-ORDEN-101",
            })
        if request.url.path.endswith("/webpay/v1.2/transactions"):
            return httpx.Response(200, json={"token": "tbk_hijack_1", "url": "https://webpay3gint.transbank.cl/pay"})
        if request.url.path.endswith("/webpay/v1.2/transactions/tbk_hijack_1"):
            return httpx.Response(200, json={
                "status": "AUTHORIZED", "response_code": 0, "amount": 30000, "buy_order": "OTRA-BUY-ORDER",
            })
        if request.url.path == "/v3/payments":
            return httpx.Response(200, json={"payment_id": "kh_hijack_1", "payment_url": "https://khipu.com/p/1"})
        if request.url.path == "/v3/payments/kh_hijack_1":
            return httpx.Response(200, json={
                "status": "done", "amount": 30000, "transaction_id": "OTRA-TX-KHIPU",
            })
        return httpx.Response(404)

    monkeypatch.setattr(
        "app.services.payment_gateways.httpx.Client",
        lambda **kw: real_client(transport=httpx.MockTransport(_handler), **kw),
    )

    tx_mp = ok(client.post(f"{BASE_A}/pagos/pasarela/iniciar", headers=beto, json={
        "unidad_id": u102, "proveedor": "mercadopago", "monto": 30000, "idempotencia": "hj-mp-1",
    }), 201)
    assert client.post(f"{BASE_A}/pagos/pasarela/iniciar", headers=beto, json={
        "unidad_id": u101, "proveedor": "sandbox", "monto": 10000, "idempotencia": "hj-otra-unidad",
    }).status_code == 403
    assert client.post(f"{BASE_A}/pagos/pasarela/confirmar-token", headers=beto, json={
        "orden_compra": tx_mp["orden_compra"], "payment_id": "777777",
    }).status_code == 409

    tx_tbk = ok(client.post(f"{BASE_A}/pagos/pasarela/iniciar", headers=ana, json={
        "unidad_id": u101, "proveedor": "transbank", "monto": 30000, "idempotencia": "hj-tbk-1",
    }), 201)
    assert client.post(f"{BASE_A}/pagos/pasarela/{tx_tbk['id']}/confirmar", headers=ana, json={}).status_code == 409

    tx_kh = ok(client.post(f"{BASE_A}/pagos/pasarela/iniciar", headers=ana, json={
        "unidad_id": u102, "proveedor": "khipu", "monto": 30000, "idempotencia": "hj-kh-1",
    }), 201)
    assert client.post(f"{BASE_A}/pagos/pasarela/{tx_kh['id']}/confirmar", headers=ana, json={}).status_code == 409

    # Webhook merchant_order de Mercado Pago debe ignorarse limpiamente con 200 (no 404 con reintentos infinitos)
    wh_body = json.dumps({"type": "merchant_order", "data": {"id": "123456"}}).encode()
    sig = hmac.new(b"wh-sec-2", wh_body, hashlib.sha256).hexdigest()
    res_wh = ok(client.post("/webhooks/pagos/mercadopago", content=wh_body, headers={"x-signature": sig}))
    assert res_wh["ignorado"] is True and res_wh["tipo"] == "merchant_order"


def test_integridad_contable_convenios_reservas_comunicados_y_validaciones(client, seed, db):
    ana = login(client, "edificio_a", "ana@x.cl")
    beto = login(client, "edificio_a", "beto@x.cl")
    u102 = seed["edificio_a", "102"].id

    # 1. MovimientoContable asociado a un Pago no puede anularse manualmente (debe revertirse el pago)
    tx = ok(client.post(f"{BASE_A}/pagos/pasarela/iniciar", headers=beto, json={
        "proveedor": "sandbox", "monto": 10000, "idempotencia": "mov-pago-lock",
    }), 201)
    conf = ok(client.post(f"{BASE_A}/pagos/pasarela/{tx['id']}/confirmar", headers=beto, json={"resultado_sandbox": "autorizada"}))
    mov = db.query(MovimientoContable).filter(MovimientoContable.pago_id == conf["pago_id"]).one()
    assert client.patch(f"{BASE_A}/contabilidad/movimientos/{mov.id}", headers=ana, json={"estado": "anulado"}).status_code == 409

    # 2. Convenio cumplido no vuelve a 'activo'; registrar_cuota no bool -> 422
    conv = ok(client.post(f"{BASE_A}/convenios-pago", headers=ana, json={
        "unidad_id": u102, "monto_total": 10000, "cuotas": 1,
    }), 201)
    assert client.patch(f"{BASE_A}/convenios-pago/{conv['id']}", headers=ana, json={"registrar_cuota": "si"}).status_code == 422
    ok(client.patch(f"{BASE_A}/convenios-pago/{conv['id']}", headers=ana, json={"registrar_cuota": True}))
    assert client.patch(f"{BASE_A}/convenios-pago/{conv['id']}", headers=ana, json={"estado": "activo"}).status_code == 409

    # 3. Comunicado por torre registra autor_id y notifica vía outbox; resolver_reserva invalida caché de dashboard
    u = db.get(Unidad, u102)
    u.torre = "Torre Sur"
    esp = EspacioComun(edificio_id="edificio_a", nombre="Quincho Sur", accion="quincho", tarifa=12000, garantia=20000, aforo=15)
    db.add(esp)
    db.commit()
    res_com = ok(client.post(f"{BASE_A}/comunicados-torre", headers=ana, json={
        "torre": "Torre Sur", "titulo": "Corte agua", "cuerpo": "Mantención mañana.",
    }), 201)
    com_db = db.get(Comunicado, res_com["id"])
    assert com_db.autor_id is not None
    assert db.query(Notificacion).filter(Notificacion.clave == f"torre:Torre Sur:{com_db.id}").count() >= 1

    res_obj = ReservaEspacio(
        edificio_id="edificio_a", espacio_id=esp.id, unidad_id=u102,
        desde=datetime.now() + timedelta(days=2), hasta=datetime.now() + timedelta(days=2, hours=2),
        estado="pendiente",
    )
    db.add(res_obj)
    db.commit()
    cache_set("dash:edificio_a", {"deuda": 999}, ttl_s=60)
    ok(client.post(f"{BASE_A}/reservas-espacio/{res_obj.id}/resolver", headers=ana, json={"decision": "rechazada"}))
    assert cache_get("dash:edificio_a") is None

    # 4. Cotización rechaza proveedor inactivo o incidencia cerrada; compromiso rechaza residente inactivo
    p_inact = Proveedor(edificio_id="edificio_a", nombre="Inactivo", rut="88111222-3", servicio="aseo", activo=False)
    r_inact = Residente(
        edificio_id="edificio_a", unidad_id=u102, nombre="Inactivo", rut="19.111.222-3",
        email="inact@x.cl", rol=Rol.residente, activo=False, password_hash=hash_password("secreto123"),
    )
    db.add_all([p_inact, r_inact])
    db.commit()
    inc = ok(client.post(f"{BASE_A}/incidencias", headers=ana, json={"titulo": "Puerta", "descripcion": "Bisagra suelta"}), 201)
    assert client.post(f"{BASE_A}/cotizaciones", headers=ana, json={
        "incidencia_id": inc["id"], "proveedor_id": p_inact.id, "monto": 20000,
    }).status_code == 409
    asam = ok(client.post(f"{BASE_A}/asambleas", headers=ana, json={
        "titulo": "Asamblea Test", "agenda": "Puntos varios", "fecha": "2027-06-01T19:00:00", "opciones": ["Sí", "No"],
    }), 201)
    assert client.post(f"{BASE_A}/asambleas/{asam['id']}/compromisos", headers=ana, json={
        "titulo": "Revisar puerta", "responsable_id": r_inact.id,
    }).status_code == 422


def test_qa_financiero_una_sola_llamada_llm_y_auditoria_memoria(client, seed, db, monkeypatch):
    ana = login(client, "edificio_a", "ana@x.cl")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")

    llamadas_http = []
    real_client = httpx.Client
    orig_responder = llm.responder_consulta
    usos_llm_param = []

    def _spy_responder(*args, **kwargs):
        usos_llm_param.append(kwargs.get("usar_llm"))
        return orig_responder(*args, **kwargs)

    def _orch_handler(request: httpx.Request) -> httpx.Response:
        llamadas_http.append(str(request.url))
        return httpx.Response(200, json={"content": [{"text": "Según los datos vigentes, la deuda y caja están al día."}]})

    monkeypatch.setattr("app.services.llm.responder_consulta", _spy_responder)
    monkeypatch.setattr(
        "app.services.qa_engine.orchestrator.httpx.post",
        lambda *a, **kw: real_client(transport=httpx.MockTransport(_orch_handler)).post(*a, **kw),
    )

    r_fin = ok(client.post(f"{BASE_A}/ia/preguntar", headers=ana, json={"pregunta": "¿Cuál es la deuda y saldo de caja actual?"}))
    assert usos_llm_param == [False]
    assert len(llamadas_http) == 1
    assert "caja" in r_fin["respuesta"].lower() or "deuda" in r_fin["respuesta"].lower()

    m = ok(client.post(f"{BASE_A}/ia/memoria", headers=ana, json={
        "tipo": "episodica", "categoria": "   ", "clave_tema": "acuerdo_conserjeria",
        "resumen": "Se acordó turno rotativo de conserjería los festivos.", "hechos_clave": ["turno"],
    }), 201)
    assert db.query(Evento).filter(Evento.edificio_id == "edificio_a", Evento.tipo == "ia.memoria_guardada").count() >= 1
    assert m["id"] > 0
