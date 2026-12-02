"""Pruebas MVP de operaciones, finanzas, conciliación, pasarelas, notificaciones, QA e IA."""
import base64
import hashlib
import hmac
import json
from datetime import timedelta

import httpx
from conftest import login

from app.config import hoy_local, settings
from app.models import Pago, Residente, Rol
from app.operations_models import MovimientoContable, Notificacion, Proveedor, TransaccionPasarela
from app.security import hash_password
from app.services import automation, llm, notifications, payment_gateways, reconciliation, whatsapp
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
