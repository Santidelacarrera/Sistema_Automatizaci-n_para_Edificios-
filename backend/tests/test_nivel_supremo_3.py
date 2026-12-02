"""Suite de regresión integral del Ciclo 3 (20 rondas adicionales)."""
import importlib.util
import sys
import types
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app.models import (
    AvisoPago,
    Cargo,
    Edificio,
    EstadoTag,
    Pago,
    Residente,
    Rol,
    Tag,
    TipoTag,
    Vehiculo,
)
from app.schemas import CircularIn, VisitaIn
from app.security import Principal, hash_password
from app.services import access, docmind, finance, payment_gateways, reconciliation, stickers
from app.services.qa_engine.guardrails import redactar_secretos
from app.services.qa_engine.memory_bank import (
    buscar_memorias_episodicas,
    guardar_memoria_episodica,
    obtener_o_crear_sesion,
)
from app.services.qa_engine.orchestrator import responder_pregunta
from app.services.realtime import ConnectionManager
from integraciones.lpr.adaptadores import generico as lpr_generico
from integraciones.lpr import servidor as lpr_servidor
from tests.conftest import login

BASE = "/edificios/edificio_a"
RAIZ = Path(__file__).resolve().parents[2]


def _cargar_script(nombre: str):
    spec = importlib.util.spec_from_file_location(f"repo_script_{nombre}", RAIZ / "scripts" / f"{nombre}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


configurar_entorno = _cargar_script("configurar_entorno")
escaner_secretos = _cargar_script("escaner_secretos")


def _crear_usuario(db, seed, *, email, rut, rol, unidad="103"):
    r = Residente(
        edificio_id="edificio_a",
        unidad_id=seed["edificio_a", unidad].id,
        nombre=f"Usuario {rol.value}",
        rut=rut,
        email=email,
        rol=rol,
        password_hash=hash_password("secreto123"),
    )
    db.add(r)
    db.commit()
    return r


def test_c3_websocket_tenant_4403_antes_4404_y_rbac_salas(client, seed):
    tok_a = login(client, "edificio_a", "ana@x.cl")["Authorization"].split()[1]
    # Tenant mismatch contra edificio inexistente u otro edificio debe devolver 4403 antes de 4404.
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/edificios/edificio_inexistente?token={tok_a}"):
            pass
    assert exc.value.code == 4403

    mgr = ConnectionManager()
    ws_cons = object()
    ws_res = object()
    ws_admin = object()
    mgr._salas["edificio_a"].update({ws_cons, ws_res, ws_admin})
    mgr._meta[ws_cons] = ("conserje", None)
    mgr._meta[ws_res] = ("residente", 10)
    mgr._meta[ws_admin] = ("admin", None)

    assert mgr._puede_recibir(ws_cons, {"tipo": "visita.registrada", "payload": {"unidad_id": 99}}) is True
    assert mgr._puede_recibir(ws_cons, {"tipo": "acceso.porton", "payload": {}}) is True
    for privado in ("pago.creado", "gastos.emitidos", "cobranza.recordatorio", "cargo.multa", "multa.aplicada"):
        assert mgr._puede_recibir(ws_cons, {"tipo": privado, "payload": {"unidad_id": 10}}) is False

    assert mgr._puede_recibir(ws_res, {"tipo": "comunicado.publicado", "payload": {}}) is True
    assert mgr._puede_recibir(ws_res, {"tipo": "encomienda.recibida", "payload": {"unidad_id": 10}}) is True
    assert mgr._puede_recibir(ws_res, {"tipo": "encomienda.recibida", "payload": {"unidad_id": 11}}) is False

    assert mgr._puede_recibir(ws_admin, {"tipo": "pago.creado", "payload": {"unidad_id": 11}}) is True

    mgr.desconectar("edificio_a", ws_cons)
    assert ws_cons not in mgr._meta


def test_c3_qa_guardrails_y_memoria_privada_y_sesiones(client, seed, db):
    texto = (
        "db postgresql" + "://admin_u:Sup3rPass@db.internal:5432/edificios "
        "y redis" + "://:RedisPass99@cache.internal:6379/0\n"
        + "-----BEGIN PRIVATE " + "KEY-----\nMIIBVgIBADANBgkqhkiG9w0BAQEFAAOC\n"
        + "-----END PRIVATE " + "KEY-----"
    )
    red = redactar_secretos(texto)
    assert "Sup3rPass" not in red
    assert "RedisPass99" not in red
    assert "MIIBVgIBADANBgkqhkiG9w0BAQEFAAOC" not in red

    s1 = obtener_o_crear_sesion(db, "edificio_a", 1, seed["edificio_a", "101"].id, sesion_uuid="sesion-ajena")
    s2 = obtener_o_crear_sesion(db, "edificio_b", 2, seed["edificio_b", "101"].id, sesion_uuid="sesion-ajena")
    assert s1.sesion_uuid != "sesion-ajena"
    assert s2.sesion_uuid != s1.sesion_uuid

    guardar_memoria_episodica(
        db, "edificio_a", "consulta_privada", "deuda-privada",
        "Resumen confidencial sobre deuda interna.", ["saldo vencido"], unidad_id=None,
    )
    guardar_memoria_episodica(
        db, "edificio_a", "consulta", "calefaccion-central",
        "La calefacción central funciona de 07:00 a 22:00.", ["calefacción"], unidad_id=None,
    )
    db.commit()

    # Búsqueda insensible a tildes y con exclusión de consulta_privada para residente.
    hits_res = buscar_memorias_episodicas(
        db, "edificio_a", ["calefaccion", "deuda"],
        unidad_id_restringida=seed["edificio_a", "102"].id, limite=5,
    )
    claves_res = {m.clave_tema for m in hits_res}
    assert "calefaccion-central" in claves_res
    assert "deuda-privada" not in claves_res

    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    res_hdr = login(client, "edificio_a", "beto@x.cl")

    # Consulta administrativa financiera queda etiquetada como consulta_privada.
    admin_res = db.query(Residente).filter_by(email="ana@x.cl").one()
    p_admin = Principal(residente_id=admin_res.id, edificio_id="edificio_a", rol=Rol.admin)
    resp = responder_pregunta(
        db, "edificio_a", p_admin, "¿Cuál es la morosidad y deuda actual del edificio?",
        unidad_id_restringida=None, guardar_memoria=True, solo_publico=False,
    )
    assert resp["clasificacion"] in ("analisis_operativo", "memoria_persistente", "sin_evidencia", "evidencia_parcial")

    mem_res = client.get(f"{BASE}/ia/memoria?tipo=episodica", headers=res_hdr)
    assert mem_res.status_code == 200
    assert all(m["categoria"] != "consulta_privada" for m in mem_res.json()["episodicas"])

    mem_admin = client.get(f"{BASE}/ia/memoria?tipo=episodica", headers=admin_hdr)
    assert mem_admin.status_code == 200
    assert any(m["categoria"] == "consulta_privada" for m in mem_admin.json()["episodicas"])


def test_c3_finanzas_prorrateo_hamilton_y_conciliacion_y_pasarela(client, seed, db):
    df_10 = pd.DataFrame([{"coeficiente": 0.1, "m2": 50} for _ in range(10)], index=range(1, 11))
    r5 = finance.prorratear(df_10, 5, base="coeficiente")
    assert all(v >= 0 for v in r5)
    assert float(r5.sum()) == pytest.approx(5.0)
    assert (r5 == 1).sum() == 5 and (r5 == 0).sum() == 5

    df_100 = pd.DataFrame([{"coeficiente": 0.01, "m2": 50} for _ in range(100)], index=range(1, 101))
    r150 = finance.prorratear(df_100, 150, base="coeficiente")
    assert all(v >= 0 for v in r150)
    assert float(r150.sum()) == pytest.approx(150.0)

    # NaT date lanza ValueError controlado y id largo (>80 chars) se hashea a <=80
    with pytest.raises(ValueError, match="Fecha inválida"):
        reconciliation.leer_cartola("fecha,descripcion,monto,id\nNaT,Pago Depto 101,25000,ref\n")
    ref_larga = "TRF-" + ("X" * 120)
    csv_cartola = f"fecha,descripcion,monto,id\n2026-10-10,Pago Depto 101,25000,{ref_larga}\n"
    movs = reconciliation.leer_cartola(csv_cartola)
    assert len(movs) == 1
    assert movs[0]["fecha"] == date(2026, 10, 10)
    assert movs[0]["id"].startswith("h:") and len(movs[0]["id"]) <= 80

    # Pago revertido de un aviso aprobado NO debe bloquear futura conciliación por cartola
    u101 = seed["edificio_a", "101"]
    db.add(Cargo(edificio_id="edificio_a", unidad_id=u101.id, periodo="2026-10",
                 concepto="Gasto común", categoria="cuota_base", monto=50000, saldo=50000))
    aviso = AvisoPago(
        edificio_id="edificio_a", unidad_id=u101.id, monto=50000,
        banco="BancoEstado", nro_operacion="OP-REV-999", fecha_transferencia=date(2026, 10, 10),
        estado="aprobado",
    )
    db.add(aviso)
    db.flush()
    db.add(Pago(
        edificio_id="edificio_a", unidad_id=u101.id, fecha=date(2026, 10, 10),
        monto=50000, ref_banco="ref-rev-999", referencia=f"aviso:{aviso.id}",
        conciliado=True, revertido=True,
    ))
    db.commit()

    res_conc = reconciliation.conciliar(
        db, "edificio_a",
        [{"fecha": date(2026, 10, 11), "descripcion": "Transferencia OP-REV-999 depto 101",
          "monto": 50000.0, "id": "cartola-999"}],
    )
    assert len(res_conc["conciliados"]) == 1
    db.commit()

    # Pasarela: reutilizar idempotencia en otra unidad => 409; URL retorno > 220 => 422
    with pytest.raises(HTTPException) as exc_url:
        payment_gateways._validar_url_retorno("http://localhost:3000/" + ("a" * 230))
    assert exc_url.value.status_code == 422

    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    u102 = seed["edificio_a", "102"]
    r_init = client.post(
        f"{BASE}/pagos/pasarela/iniciar", headers=admin_hdr,
        json={"unidad_id": u101.id, "monto": 10000, "proveedor": "sandbox", "idempotencia": "idem-fija-1"},
    )
    assert r_init.status_code == 201, r_init.text
    r_dup = client.post(
        f"{BASE}/pagos/pasarela/iniciar", headers=admin_hdr,
        json={"unidad_id": u102.id, "monto": 10000, "proveedor": "sandbox", "idempotencia": "idem-fija-1"},
    )
    assert r_dup.status_code == 409


def test_c3_rbac_privacidad_webhooks_tags_stickers_y_schemas(client, seed, db):
    _crear_usuario(db, seed, email="conserje.c3@x.cl", rut="21.111.111-1", rol=Rol.conserje)
    _crear_usuario(db, seed, email="super.c3@x.cl", rut="31.111.111-1", rol=Rol.superadmin)
    u101 = seed["edificio_a", "101"]
    u102 = seed["edificio_a", "102"]

    pago_sin_unidad = Pago(
        edificio_id="edificio_a", unidad_id=None, fecha=date(2026, 10, 12),
        monto=12000, ref_banco="sin-unidad-c3", referencia="", conciliado=False,
    )
    db.add(pago_sin_unidad)
    db.commit()

    cons_hdr = login(client, "edificio_a", "conserje.c3@x.cl")
    res_hdr = login(client, "edificio_a", "beto@x.cl")
    admin_hdr = login(client, "edificio_a", "ana@x.cl")

    # Conserje y residente deben recibir 403 (antes del 409 de unidad pendiente)
    assert client.get(f"{BASE}/pagos/{pago_sin_unidad.id}/comprobante.pdf", headers=cons_hdr).status_code == 403
    assert client.get(f"{BASE}/pagos/{pago_sin_unidad.id}/comprobante.pdf", headers=res_hdr).status_code == 403

    # Admin no puede exportar datos personales de un superadmin
    super_row = db.query(Residente).filter_by(email="super.c3@x.cl").one()
    assert client.get(f"{BASE}/residentes/{super_row.id}/datos-personales", headers=admin_hdr).status_code == 403

    # Webhook WhatsApp bloquea consulta de deuda a conserje
    cons_row = db.query(Residente).filter_by(email="conserje.c3@x.cl").one()
    cons_row.telefono = "56999887766"
    db.commit()
    wa = client.post(
        "/webhooks/whatsapp",
        headers={"X-Webhook-Token": "tok"},
        json={"event": "messages.upsert", "data": {
            "key": {"remoteJid": "56999887766@s.whatsapp.net", "fromMe": False, "id": "msg-c3-1"},
            "message": {"conversation": "cuanto debo"},
        }},
    )
    assert wa.status_code == 200
    assert "permisos" in wa.json()["respuesta"].lower()

    # PATCH /tags/{id} activo=True respeta límite vehicular de la unidad (estacionamientos=1 en 102)
    t1 = Tag(edificio_id="edificio_a", unidad_id=u102.id, uid="E28011700000000000000101",
             formato="epc", tipo=TipoTag.vehicular, estado=EstadoTag.activo)
    t2 = Tag(edificio_id="edificio_a", unidad_id=u102.id, uid="E28011700000000000000102",
             formato="epc", tipo=TipoTag.vehicular, estado=EstadoTag.bloqueado)
    db.add_all([t1, t2])
    db.commit()
    r_patch = client.patch(f"{BASE}/tags/{t2.id}", headers=admin_hdr, json={"activo": True})
    assert r_patch.status_code == 409

    # registrar_vehiculo rechaza reutilizar el mismo sticker en otro vehículo
    ed = db.get(Edificio, "edificio_a")
    t_shared = Tag(edificio_id="edificio_a", unidad_id=u101.id, uid="E28011700000000000000103",
                   formato="epc", tipo=TipoTag.vehicular, estado=EstadoTag.activo)
    db.add(t_shared)
    db.flush()
    v1 = access.registrar_vehiculo(db, ed, u101.id, "BBCC11", "Auto 1", tag_id=t_shared.id)
    assert isinstance(v1, Vehiculo)
    with pytest.raises(access.AccesoError):
        access.registrar_vehiculo(db, ed, u101.id, "BBCC12", "Auto 2", tag_id=t_shared.id)

    # stickers.importar con columna extra no explota y la reporta
    rep = stickers.importar(
        db, ed,
        "depto,epc\n101,E28011700000000000000104,COL_EXTRA\n",
        dry_run=True,
    )
    assert any("adicionales" in msg for _, msg in rep.errores)

    # Schemas: CircularIn CRLF + VisitaIn aware datetime
    with pytest.raises(ValidationError):
        CircularIn(asunto="Aviso\r\nBcc: otro@x.cl", cuerpo_html="<p>Hola</p>")
    with pytest.raises(ValidationError):
        VisitaIn(unidad_id=u101.id, nombre_visita="Juan", desde="2028-01-01T10:00:00Z", hasta="2028-01-01T12:00:00Z")


def test_c3_docmind_lpr_scripts_y_esp32(monkeypatch):
    # DOCMIND: comparación de project_id normalizada por UUID y 409 JSON lista no explota
    uid_upper = "11111111-1111-1111-1111-111111111111".upper()
    uid_lower = "11111111-1111-1111-1111-111111111111"
    monkeypatch.setattr(docmind.settings, "docmind_url", "https://docmind.ejemplo.cl")
    monkeypatch.setattr(docmind.settings, "docmind_tenants", {
        "ed_1": {"organization_id": uid_upper, "project_id": uid_upper, "api_key": "k1"},
        "ed_2": {"organization_id": uid_lower, "project_id": uid_lower, "api_key": "k2"},
    })
    with pytest.raises(HTTPException) as exc_dm:
        docmind.configuracion("ed_1")
    assert exc_dm.value.status_code == 503

    class _FakeResp409:
        status_code = 409
        is_success = False
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield b'["error_lista"]'

    class _FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def stream(self, *a, **k):
            return _FakeResp409()

    monkeypatch.setattr(docmind.settings, "docmind_tenants", {
        "ed_1": {"organization_id": uid_lower, "project_id": uid_lower, "api_key": "k1"},
    })
    monkeypatch.setattr(docmind.httpx, "Client", _FakeClient)
    with pytest.raises(HTTPException) as exc_409:
        docmind.request("ed_1", "POST", "/documents")
    assert exc_409.value.status_code == 422

    # LPR: token no-ASCII -> 401 (no TypeError/500 en compare_digest) y bool confianza rechazado en generico
    import asyncio
    monkeypatch.setattr(
        lpr_servidor, "_estado",
        {
            "cfg": SimpleNamespace(token_camara="secreto-lpr"),
            "parsear": lpr_generico.parsear,
            "t": SimpleNamespace(enviar=lambda _lec: None, close=lambda: None),
        },
    )

    async def _empty_stream():
        if False:
            yield b""

    fake_req = SimpleNamespace(headers={}, stream=_empty_stream)
    with pytest.raises(HTTPException) as exc_lpr:
        asyncio.run(lpr_servidor.evento(fake_req, x_lpr_token="ñññ-no-ascii"))
    assert exc_lpr.value.status_code == 401

    with pytest.raises(ValueError):
        lpr_generico.parsear({"patente": "BBCD12", "confianza": True})

    # Scripts: enmascarar_url y escaner_secretos
    masked = configurar_entorno.enmascarar_url("postgresql://user_db:ClaveSuper!@db.supabase.co:5432/postgres?sslmode=require")
    assert "ClaveSuper!" not in masked
    assert "***" in masked
    hall = escaner_secretos.hallazgos_en_texto(
        "DATABASE_URL=postgresql" + "://admin:SuP3rT0k3nZ98!@prod.db.internal:5432/db\n"
        + "-----BEGIN RSA PRIVATE " + "KEY-----\nMIIEowIBAAK\n"
        + "-----END RSA PRIVATE " + "KEY-----\n"
    )
    assert len(hall) >= 2

    # Firmware ESP32: enviar() es fail-closed ante "abrir": "true" o JSON inválido
    esp_dir = RAIZ / "firmware" / "esp32"
    monkeypatch.syspath_prepend(str(esp_dir))
    fake_machine = types.ModuleType("machine")
    fake_machine.Pin = SimpleNamespace(OUT=1)
    fake_network = types.ModuleType("network")
    fake_ujson = types.ModuleType("ujson")
    import json as _pyjson
    fake_ujson.dumps = _pyjson.dumps
    fake_ujson.loads = _pyjson.loads
    fake_time = types.ModuleType("time")
    fake_time.sleep_ms = lambda _ms: None
    fake_time.ticks_ms = lambda: 0
    fake_time.ticks_diff = lambda a, b: a - b

    class _FakeHttpResp:
        def __init__(self, status_code, text):
            self.status_code = status_code
            self.text = text

        def close(self):
            pass

    resp_queue = [
        _FakeHttpResp(200, '{"abrir": "true"}'),
        _FakeHttpResp(200, "{json_roto"),
        _FakeHttpResp(200, '{"abrir": true}'),
    ]
    fake_urequests = types.ModuleType("urequests")
    fake_urequests.post = lambda *_a, **_k: resp_queue.pop(0)

    fake_config = types.ModuleType("config")
    fake_config.SIMULAR = True
    fake_config.EDIFICIO_ID = "edificio_a"
    fake_config.PUNTO = "vehicular"
    fake_config.DIRECCION = ""
    fake_config.API_BASE = "https://panel.ejemplo.cl"
    fake_config.DEVICE_KEY = "dev-key-1234"
    fake_config.TIMEOUT_HTTP_S = 2
    fake_config.REINTENTOS = 0
    fake_config.REINTENTO_MS = 1

    fake_lectores = types.ModuleType("lectores")
    fake_lectores.LectorSimulado = object
    fake_lectores.crear_lector = lambda *_a, **_k: None

    for mod_name, mod_obj in (
        ("machine", fake_machine),
        ("network", fake_network),
        ("ujson", fake_ujson),
        ("urequests", fake_urequests),
        ("time", fake_time),
        ("config", fake_config),
        ("lectores", fake_lectores),
    ):
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)

    spec = importlib.util.spec_from_file_location("esp32_main_test", esp_dir / "main.py")
    esp_main = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(esp_main)
    fake_config.SIMULAR = False  # probar ruta HTTP real fail-closed

    assert esp_main.enviar("E280117000000000000000A1", "rfid") == (200, False)
    assert esp_main.enviar("E280117000000000000000A1", "rfid") == (200, False)
    assert esp_main.enviar("E280117000000000000000A1", "rfid") == (200, True)
