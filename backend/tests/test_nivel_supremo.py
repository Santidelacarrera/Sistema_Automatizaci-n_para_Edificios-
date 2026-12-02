"""Suite de regresión integral para las 10 rondas de auditoría, seguridad, concurrencia y UX."""
from datetime import date, datetime, timedelta

from app import validacion
from app.config import ahora_local, settings
from app.models import (
    Cargo,
    Edificio,
    EspacioComun,
    EstadoVisita,
    ReservaEspacio,
    Residente,
    Rol,
    Tag,
    TipoTag,
    Vehiculo,
    Visita,
)
from app.security import hash_password
from app.services import cache, finance, payment_gateways, reports, wa_parser
from app.services.qa_engine.chunking import chunkear_documento
from tests.conftest import login

BASE = "/edificios/edificio_a"


def _crear_conserje(db, seed):
    r = Residente(
        edificio_id="edificio_a",
        unidad_id=seed["edificio_a", "103"].id,
        nombre="Carlos Conserje",
        rut="22.222.222-2",
        email="conserje.supremo@x.cl",
        rol=Rol.conserje,
        password_hash=hash_password("secreto123"),
    )
    db.add(r)
    db.commit()
    return r


def test_ronda1_pasarela_url_retorno_escape_rbac_y_validacion(client, seed, db, monkeypatch):
    _crear_conserje(db, seed)
    admin = login(client, "edificio_a", "ana@x.cl")
    residente = login(client, "edificio_a", "beto@x.cl")
    conserje = login(client, "edificio_a", "conserje.supremo@x.cl")
    uid_102 = seed["edificio_a", "102"].id

    # Cargo pendiente para la unidad 102
    db.add(Cargo(
        edificio_id="edificio_a",
        unidad_id=uid_102,
        periodo="2026-10",
        concepto="GC:ordinario:Mantenimiento",
        monto=50000,
        saldo=50000,
        vencimiento=date(2026, 10, 10),
    ))
    db.commit()

    # Open redirect rechazado
    r_evil = client.post(f"{BASE}/pagos/pasarela/iniciar", headers=residente, json={
        "monto": 25000,
        "url_retorno": "https://evil.example/phish",
    })
    assert r_evil.status_code == 422

    # Origen permitido en desarrollo aceptado
    r_ok = client.post(f"{BASE}/pagos/pasarela/iniciar", headers=residente, json={
        "monto": 25000,
        "url_retorno": "http://localhost:3000/mi-depto",
    })
    assert r_ok.status_code == 201, r_ok.text
    tx = r_ok.json()

    # Validación estricta de monto y unidad_id en pasarela
    for payload in (
        {"monto": "NaN"},
        {"monto": "Infinity"},
        {"monto": True},
        {"unidad_id": "abc", "monto": 1000},
    ):
        assert client.post(f"{BASE}/pagos/pasarela/iniciar", headers=admin, json=payload).status_code == 422

    # RBAC conserje bloqueado (403) en convenios, avisos y confirmaciones pasarela
    assert client.get(f"{BASE}/convenios-pago", headers=conserje).status_code == 403
    assert client.post(f"{BASE}/pagos/pasarela/confirmar-token", headers=conserje, json={"token": tx["token_pasarela"]}).status_code == 403
    assert client.post(f"{BASE}/pagos/pasarela/{tx['id']}/confirmar", headers=conserje, json={}).status_code == 403
    assert client.post(f"{BASE}/avisos-pago", headers=conserje, json={
        "monto": 10000, "banco": "BancoEstado", "nro_operacion": "OP123", "fecha_transferencia": "2026-10-05",
    }).status_code == 403

    # URL-escape de token en confirmar_transaccion (evita path traversal)
    urls_llamadas = []

    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"status": "done", "amount": 25000, "payment_id": "k1"}

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **kw):
            urls_llamadas.append(url)
            return _FakeResp()

    monkeypatch.setattr(settings, "khipu_api_key", "clave-khipu-demo")
    monkeypatch.setattr(payment_gateways.httpx, "Client", _FakeClient)
    payment_gateways.confirmar_transaccion("khipu", "../otros/123", 25000)
    assert urls_llamadas and "..%2Fotros%2F123" in urls_llamadas[0]


def test_ronda2_validaciones_intereses_multas_y_cache_dashboard(client, seed, db):
    admin = login(client, "edificio_a", "ana@x.cl")
    uid_101 = seed["edificio_a", "101"].id
    esp = EspacioComun(edificio_id="edificio_a", nombre="Quincho A", accion="quincho", tarifa=10000, aforo=15)
    db.add(esp)
    db.flush()
    res_esp = ReservaEspacio(
        edificio_id="edificio_a",
        espacio_id=esp.id,
        unidad_id=uid_101,
        desde=ahora_local() + timedelta(days=2),
        hasta=ahora_local() + timedelta(days=2, hours=2),
        estado="confirmada",
    )
    db.add(res_esp)
    db.commit()

    # Validación estricta de monto en penalizar_reserva
    for malo in ("NaN", "Infinity", True, -100, "abc"):
        assert client.post(
            f"{BASE}/reservas-espacio/{res_esp.id}/penalizar",
            headers=admin,
            json={"monto": malo, "motivo": "Ruido"},
        ).status_code == 422

    # Validación de período YYYY-MM
    assert client.post(f"{BASE}/contabilidad/movimientos", headers=admin, json={
        "tipo": "egreso", "monto": 5000, "concepto": "Gasto menor", "periodo": "2026-13",
    }).status_code == 422
    assert client.post(f"{BASE}/contabilidad/presupuestos", headers=admin, json={
        "periodo": "octubre", "categoria": "aseo", "monto_presupuestado": 10000,
    }).status_code == 422
    assert client.post(f"{BASE}/finanzas/multas", headers=admin, json={
        "unidad_id": uid_101, "monto": 5000, "periodo": "bad",
    }).status_code == 422

    # Multa y penalización vencidas no generan interés sobre multa/penalización
    r_pen = client.post(f"{BASE}/reservas-espacio/{res_esp.id}/penalizar", headers=admin, json={"monto": 20000, "motivo": "Atraso"})
    assert r_pen.status_code == 200
    cargo_pen = db.get(Cargo, r_pen.json()["cargo_id"])
    assert cargo_pen.categoria == "intereses_multas"
    cargo_pen.vencimiento = date(2020, 1, 1)

    r_mul = client.post(f"{BASE}/finanzas/multas", headers=admin, json={"unidad_id": uid_101, "monto": 15000, "motivo": "Ruidos molestos"})
    assert r_mul.status_code == 201
    cargo_mul = db.get(Cargo, r_mul.json()["id"])
    cargo_mul.vencimiento = date(2020, 1, 1)
    db.commit()

    interes_res = finance.aplicar_intereses(db, "edificio_a", "2026-11", 5.0, hoy=date(2026, 11, 5))
    assert interes_res["unidades"] == 0
    db.commit()  # libera el bloqueo FOR UPDATE sobre Edificio antes de las peticiones HTTP del TestClient

    # Caché de dashboard se invalida inmediatamente al registrar pago o multa
    cache.cache_invalidate("dash:")
    d1 = client.get(f"{BASE}/dashboard", headers=admin).json()
    deuda_inicial = d1["deuda"]

    client.post(f"{BASE}/finanzas/multas", headers=admin, json={"unidad_id": uid_101, "monto": 5000, "motivo": "Nueva multa"})
    d2 = client.get(f"{BASE}/dashboard", headers=admin).json()
    assert d2["deuda"] == deuda_inicial + 5000

    r_pago = client.post(f"{BASE}/pagos", headers=admin, json={
        "unidad_id": uid_101, "monto": 5000, "ref_externa": "PAG-SUPREMO-1", "referencia": "Pago de prueba",
    })
    assert r_pago.status_code == 200
    d3 = client.get(f"{BASE}/dashboard", headers=admin).json()
    assert d3["deuda"] < d2["deuda"]


def test_ronda3_reservas_bloqueos_cupos_calendario_e_informe(client, seed, db):
    admin = login(client, "edificio_a", "ana@x.cl")
    residente = login(client, "edificio_a", "beto@x.cl")
    uid_101 = seed["edificio_a", "101"].id
    uid_102 = seed["edificio_a", "102"].id

    esp = EspacioComun(edificio_id="edificio_a", nombre="Sala Gourmet", accion="sala", tarifa=10000, aforo=20)
    db.add(esp)
    db.flush()
    dia = date(2026, 12, 15)
    # Reserva pendiente que luego intentaremos aprobar sobre un bloqueo
    r_pend = ReservaEspacio(
        edificio_id="edificio_a", espacio_id=esp.id, unidad_id=uid_101,
        desde=datetime(2026, 12, 15, 10, 0), hasta=datetime(2026, 12, 15, 12, 0),
        estado="pendiente",
    )
    # Reserva aprobada en otro horario
    r_apr = ReservaEspacio(
        edificio_id="edificio_a", espacio_id=esp.id, unidad_id=uid_102,
        desde=datetime(2026, 12, 15, 14, 0), hasta=datetime(2026, 12, 15, 16, 0),
        estado="aprobada",
    )
    db.add_all([r_pend, r_apr])
    db.commit()

    # Bloqueo de mantenimiento 09:00-11:00
    assert client.post(f"{BASE}/espacios-comunes/{esp.id}/bloqueos", headers=admin, json={
        "desde": "2026-12-15T09:00:00",
        "hasta": "2026-12-15T11:00:00",
        "motivo": "Mantención eléctrica",
    }).status_code == 201

    disp = client.get(f"{BASE}/espacios-comunes/{esp.id}/disponibilidad?fecha={dia.isoformat()}", headers=residente).json()
    assert len(disp["bloqueos"]) == 1
    assert len(disp["ocupadas"]) == 2  # bloqueo + reserva aprobada

    # Intentar aprobar la reserva pendiente que choca con el bloqueo -> 409
    assert client.post(f"{BASE}/reservas-espacio/{r_pend.id}/resolver", headers=admin, json={
        "decision": "aprobada",
    }).status_code == 409

    # Cupos nunca negativos aunque cupos_visitas < ocupados
    ed = db.get(Edificio, "edificio_a")
    ed.cupos_visitas = 0
    ahora = ahora_local()
    db.add(Visita(
        edificio_id="edificio_a", unidad_id=uid_101, nombre_visita="Juan",
        usa_estacionamiento=True, desde=ahora - timedelta(minutes=5), hasta=ahora + timedelta(hours=2),
        codigo_qr="qr-cupos-supremo", estado=EstadoVisita.reservada,
    ))
    db.commit()
    cup = client.get(f"{BASE}/visitas/cupos", headers=residente).json()
    assert cup["libres"] == 0

    # Calendario oculta asamblea borrador al residente y la muestra al admin
    assert client.post(f"{BASE}/asambleas", headers=admin, json={
        "titulo": "Asamblea Secreta Borrador", "agenda": "Temas internos",
        "fecha": "2026-12-20T19:00:00", "opciones": ["Sí", "No"],
    }).status_code == 201
    cal_res = client.get(f"{BASE}/calendario", headers=residente).json()
    cal_adm = client.get(f"{BASE}/calendario", headers=admin).json()
    assert not any(ev["titulo"] == "Asamblea Secreta Borrador" for ev in cal_res["eventos"])
    assert any(ev["titulo"] == "Asamblea Secreta Borrador" for ev in cal_adm["eventos"])
    assert any(ev["tipo"] == "bloqueo" for ev in cal_res["eventos"])

    # Informe comité SQL y PDF
    inf = client.get(f"{BASE}/asambleas/informe-comite", headers=admin).json()
    assert "deuda_pendiente" in inf and "recaudado_acumulado" in inf
    pdf_resp = client.get(f"{BASE}/asambleas/informe-comite.pdf", headers=admin)
    assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")


def test_ronda4_tags_vehiculos_limites_y_rut(client, seed, db):
    admin = login(client, "edificio_a", "ana@x.cl")
    uid_102 = seed["edificio_a", "102"].id  # estacionamientos = 1
    uid_101 = seed["edificio_a", "101"].id  # estacionamientos = 2

    # Alta vehículo + sticker + vincular + baja vehículo debe liberar sticker
    v1_id = client.post(f"{BASE}/vehiculos", headers=admin, json={
        "unidad_id": uid_102, "patente": "ABCD12", "descripcion": "Auto 1",
    }).json()["id"]
    t1_id = client.post(f"{BASE}/tags", headers=admin, json={
        "unidad_id": uid_102, "uid": "E2000017221101441890ABCD", "tipo": "vehicular",
    }).json()["id"]
    assert client.post(f"{BASE}/tags/{t1_id}/vincular", headers=admin, json={"vehiculo_id": v1_id}).status_code == 200
    assert client.delete(f"{BASE}/vehiculos/{v1_id}", headers=admin).status_code == 200

    db.expire_all()
    assert db.get(Vehiculo, v1_id).tag_id is None

    v2_id = client.post(f"{BASE}/vehiculos", headers=admin, json={
        "unidad_id": uid_102, "patente": "EFGH34", "descripcion": "Auto 2",
    }).json()["id"]
    assert client.post(f"{BASE}/tags/{t1_id}/vincular", headers=admin, json={"vehiculo_id": v2_id}).status_code == 200

    # No permite reactivar ni reasignar sticker si unidad destino ya alcanzó su límite
    t2 = Tag(edificio_id="edificio_a", unidad_id=uid_101, uid="E20000172211014418909999", tipo=TipoTag.vehicular, formato="epc", estado="perdido")
    db.add(t2)
    db.commit()
    t2.estado = "activo"
    db.commit()
    assert client.post(f"{BASE}/tags/{t2.id}/reasignar", headers=admin, json={"unidad_id": uid_102}).status_code == 409

    # Si t1 se marca perdido y mientras tanto se crea otro sticker en 102, activar t1 falla con 409
    assert client.post(f"{BASE}/tags/{t1_id}/perder", headers=admin, json={"motivo": "Extravío"}).status_code == 200
    assert client.post(f"{BASE}/tags", headers=admin, json={
        "unidad_id": uid_102, "uid": "E2000017221101441890CAFE", "tipo": "vehicular",
    }).status_code == 201
    assert client.post(f"{BASE}/tags/{t1_id}/activar", headers=admin).status_code == 409

    # rut_formato defensivo no lanza ValueError
    assert validacion.rut_formato("SIN-GUION") == "SIN-GUION"
    assert validacion.rut_formato("ABC-1") == "ABC-1"


def test_ronda5_cache_pdf_cartola_webhook_parser_chunking_y_reglamentos(client, seed, db, monkeypatch):
    admin = login(client, "edificio_a", "ana@x.cl")
    residente = login(client, "edificio_a", "beto@x.cl")

    # Cache acotado en memoria + reutilización de cliente Redis
    cache._MEM.clear()
    for i in range(cache._MEM_MAX + 50):
        cache.cache_set(f"supremo:{i}", {"i": i}, ttl_s=60)
    assert len(cache._MEM) <= cache._MEM_MAX

    llamadas_redis = []

    class _FakeRedis:
        def get(self, k):
            return None

    import redis
    monkeypatch.setattr(cache, "_REDIS_CLIENT", None)
    monkeypatch.setattr(cache, "_REDIS_URL", None)
    monkeypatch.setattr(settings, "celery_eager", False)
    monkeypatch.setattr(settings, "redis_url", "redis://localhost:6379/15")
    monkeypatch.setattr(redis.Redis, "from_url", classmethod(lambda cls, url, **kw: llamadas_redis.append(url) or _FakeRedis()))
    c1 = cache._redis_client()
    c2 = cache._redis_client()
    assert c1 is c2 and len(llamadas_redis) == 1
    monkeypatch.setattr(settings, "celery_eager", True)
    monkeypatch.setattr(cache, "_REDIS_CLIENT", None)
    monkeypatch.setattr(cache, "_REDIS_URL", None)

    # PDF seguro con textos largos y XML
    data = reports.pdf(
        "Título <script> & Prueba",
        "Subtítulo & 'edificio'",
        ["Columna Uno", "Descripción Larga", "Monto"],
        [["Valor <1>", "Texto sumamente largo " * 15, "CLP 100.000"]],
        ["Nota final <safe> & check"],
    )
    assert data.startswith(b"%PDF-")

    # Cartola vacía o inválida -> 422
    r_csv = client.post(
        f"{BASE}/conciliacion",
        headers=admin,
        files={"cartola": ("vacia.csv", b"", "text/csv")},
    )
    assert r_csv.status_code == 422

    # Encuesta rechaza boolean True como puntaje
    enc = client.post(f"{BASE}/encuestas", headers=admin, json={
        "titulo": "Encuesta Aseo", "pregunta": "¿Qué nota le pones al servicio de aseo?",
    }).json()
    assert client.post(f"{BASE}/encuestas/{enc['id']}/responder", headers=residente, json={"puntaje": True}).status_code == 422

    # Reglamentos no vigentes ocultos a residentes
    client.post(f"{BASE}/reglamentos", headers=admin, json={
        "titulo": "Reglamento Borrador", "contenido": "Contenido borrador extenso para revisar.", "vigente": False,
    })
    assert not any(r["titulo"] == "Reglamento Borrador" for r in client.get(f"{BASE}/reglamentos", headers=residente).json())
    assert any(r["titulo"] == "Reglamento Borrador" for r in client.get(f"{BASE}/reglamentos", headers=admin).json())

    # wa_parser bisiesto 29/02
    res_wa = wa_parser.extraer_visita("visita Juan 29/02 18:00", datetime(2024, 5, 1, 10, 0))
    assert res_wa["fecha"] == "2025-02-28"

    # chunking garantiza progreso aun cuando overlap >= max_chars
    chunks = chunkear_documento("hola mundo " * 40, max_chars=20, overlap_chars=30)
    assert len(chunks) > 1

    # Webhook WhatsApp ignora edificio suspendido
    ed = db.get(Edificio, "edificio_a")
    ed.activo = False
    db.commit()
    w = client.post("/webhooks/whatsapp", headers={"X-Webhook-Token": "tok"}, json={
        "event": "messages.upsert",
        "data": {
            "key": {"id": "MSG-SUSP-1", "remoteJid": "56933334444@s.whatsapp.net", "fromMe": False},
            "message": {"conversation": "deuda"},
        },
    })
    assert w.status_code == 200
    assert w.json().get("residente") is None and "intent" not in w.json()
    # Y si identificar_residente es mockeado devolviendo un residente cuyo edificio está suspendido, defensa en profundidad bloquea
    from sqlalchemy import select
    from app.services import whatsapp
    beto = db.scalar(select(Residente).where(Residente.email == "beto@x.cl"))
    monkeypatch.setattr(whatsapp, "identificar_residente", lambda _db, _tel: beto)
    w2 = client.post("/webhooks/whatsapp", headers={"X-Webhook-Token": "tok"}, json={
        "event": "messages.upsert",
        "data": {
            "key": {"id": "MSG-SUSP-2", "remoteJid": "56933334444@s.whatsapp.net", "fromMe": False},
            "message": {"conversation": "deuda"},
        },
    })
    assert w2.status_code == 200
    assert w2.json().get("edificio_inactivo") is True
