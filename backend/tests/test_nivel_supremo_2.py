"""Suite de regresión integral del Ciclo 2 (10 rondas adicionales)."""
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import ahora_local, utcnow
from app.models import (
    Edificio,
    EstadoVisita,
    Evento,
    ModoAcceso,
    Pago,
    Residente,
    Rol,
    Tag,
    TipoTag,
    Vehiculo,
    Visita,
)
from app.operations_models import (
    ComandoAcceso,
    Dispositivo,
    Documento,
    MovimientoContable,
    PlanMantenimiento,
    PresupuestoRubro,
    RegistroComunidad,
)
from app.security import hash_clave_dispositivo, hash_password
from app.services import access, automation, cache, docmind, llm
from app.services.realtime import realtime_manager
from integraciones.lpr import servidor as lpr_servidor
from tests.conftest import login

BASE = "/edificios/edificio_a"


def _crear_conserje(db, seed):
    r = Residente(
        edificio_id="edificio_a",
        unidad_id=seed["edificio_a", "103"].id,
        nombre="Conserje C2",
        rut="22.222.222-2",
        email="conserje.c2@x.cl",
        rol=Rol.conserje,
        password_hash=hash_password("secreto123"),
    )
    db.add(r)
    db.commit()
    return r


def _crear_superadmin(db, seed):
    r = Residente(
        edificio_id="edificio_a",
        unidad_id=seed["edificio_a", "101"].id,
        nombre="Super C2",
        rut="33.333.333-3",
        email="super.c2@x.cl",
        rol=Rol.superadmin,
        password_hash=hash_password("secreto123"),
    )
    db.add(r)
    db.commit()
    return r


def test_c2_ronda1_registros_personal_y_cache_operaciones(client, seed, db):
    _crear_conserje(db, seed)
    admin = login(client, "edificio_a", "ana@x.cl")
    residente = login(client, "edificio_a", "beto@x.cl")
    conserje = login(client, "edificio_a", "conserje.c2@x.cl")
    uid_101 = seed["edificio_a", "101"].id
    uid_102 = seed["edificio_a", "102"].id

    # Registros sin unidad_id de categorías sensibles vs públicas
    db.add_all([
        RegistroComunidad(edificio_id="edificio_a", unidad_id=None, categoria="copropietario", titulo="Propietario Privado", rut="11111111-1"),
        RegistroComunidad(edificio_id="edificio_a", unidad_id=None, categoria="arrendatario", titulo="Arrendatario Privado", rut="22222222-2"),
        RegistroComunidad(edificio_id="edificio_a", unidad_id=None, categoria="comite", titulo="Presidente Comité"),
        RegistroComunidad(edificio_id="edificio_a", unidad_id=None, categoria="bien_comun", titulo="Ascensor Sur"),
        RegistroComunidad(edificio_id="edificio_a", unidad_id=uid_102, categoria="contacto_emergencia", titulo="Contacto 102"),
    ])
    db.commit()

    regs_res = client.get(f"{BASE}/registros-comunidad", headers=residente).json()
    titulos_res = {r["titulo"] for r in regs_res}
    assert "Presidente Comité" in titulos_res
    assert "Ascensor Sur" in titulos_res
    assert "Contacto 102" in titulos_res
    assert "Propietario Privado" not in titulos_res
    assert "Arrendatario Privado" not in titulos_res

    regs_cons = client.get(f"{BASE}/registros-comunidad", headers=conserje).json()
    titulos_cons = {r["titulo"] for r in regs_cons}
    assert "Propietario Privado" not in titulos_cons
    assert "Arrendatario Privado" not in titulos_cons
    assert "Ascensor Sur" in titulos_cons

    # Validación de email y teléfono en crear_personal
    assert client.post(f"{BASE}/personal", headers=admin, json={
        "nombre": "Pedro", "rut": "12.345.678-5", "email": "correo-malo",
    }).status_code == 422
    assert client.post(f"{BASE}/personal", headers=admin, json={
        "nombre": "Pedro", "rut": "12.345.678-5", "telefono": "12",
    }).status_code == 422
    trab = client.post(f"{BASE}/personal", headers=admin, json={
        "nombre": "Pedro", "rut": "12.345.678-5", "telefono": "912345678", "email": "pedro@ed.cl",
    })
    assert trab.status_code == 201
    assert trab.json()["telefono"] == "56912345678"

    # Validación de hora HH:MM en asistencia personal
    assert client.post(f"{BASE}/personal/asistencia", headers=admin, json={
        "trabajador_id": trab.json()["id"], "entrada": "25:99",
    }).status_code == 422

    # Invalidación de caché dashboard tras incidencia y encomienda
    cache.cache_invalidate("dash:")
    d0 = client.get(f"{BASE}/dashboard", headers=admin).json()
    assert d0["incidencias_abiertas"] == 0
    assert client.post(f"{BASE}/incidencias", headers=residente, json={
        "titulo": "Luz pasillo", "descripcion": "Ampolleta quemada en piso 2",
    }).status_code == 201
    d1 = client.get(f"{BASE}/dashboard", headers=admin).json()
    assert d1["incidencias_abiertas"] == 1

    enc = client.post(f"{BASE}/encomiendas", headers=conserje, json={
        "unidad_id": uid_101, "transportista": "Starken", "descripcion": "Caja",
    }).json()
    d2 = client.get(f"{BASE}/dashboard", headers=admin).json()
    assert d2["encomiendas_pendientes"] == 1
    assert client.post(f"{BASE}/encomiendas/{enc['id']}/entregar", headers=conserje, json={"retirada_por": "Ana"}).status_code == 200
    d3 = client.get(f"{BASE}/dashboard", headers=admin).json()
    assert d3["encomiendas_pendientes"] == 0


def test_c2_ronda2_request_id_websocket_y_lpr_servidor(client, seed, db, monkeypatch):
    r = client.get("/health", headers={"X-Request-Id": "req-c2-trace.01"})
    assert r.status_code == 200
    assert r.headers.get("x-request-id") == "req-c2-trace.01"

    r_auto = client.get("/health")
    assert r_auto.headers.get("x-request-id")

    admin_hdrs = login(client, "edificio_a", "ana@x.cl")
    tok_admin = admin_hdrs["Authorization"].split(" ", 1)[1]

    # Edificio inexistente en WebSocket -> close 4404
    try:
        with client.websocket_connect(f"/ws/edificios/no_existe?token={tok_admin}"):
            assert False, "Debió rechazar edificio inexistente"
    except Exception:
        pass

    # Edificio suspendido -> close 4403 y limpieza de salas
    ed = db.get(Edificio, "edificio_a")
    ed.activo = False
    db.commit()
    try:
        with client.websocket_connect(f"/ws/edificios/edificio_a?token={tok_admin}"):
            assert False, "Debió rechazar edificio suspendido"
    except Exception:
        pass
    assert not realtime_manager._salas.get("edificio_a")

    # Servidor LPR rechaza payload JSON no-dict (422) y entrega cabeceras de seguridad
    class _CfgStub:
        token_camara = "cam-c2-tok"

    class _TradStub:
        def procesar(self, _):
            raise AssertionError("No debe procesarse payload inválido")

    monkeypatch.setitem(lpr_servidor._estado, "cfg", _CfgStub())
    monkeypatch.setitem(lpr_servidor._estado, "parsear", lambda p: p)
    monkeypatch.setitem(lpr_servidor._estado, "t", _TradStub())
    lpr_client = TestClient(lpr_servidor.app)
    rl = lpr_client.post("/lpr/evento", headers={"X-LPR-Token": "cam-c2-tok"}, json=["lista", "invalida"])
    assert rl.status_code == 422
    assert rl.headers.get("x-frame-options") == "DENY"
    assert rl.headers.get("referrer-policy") == "no-referrer"


def test_c2_ronda3_acceso_vehicular_y_descarga_documentos(client, seed, db, monkeypatch):
    admin = login(client, "edificio_a", "ana@x.cl")
    ed = db.get(Edificio, "edificio_a")
    uid_101 = seed["edificio_a", "101"].id
    uid_102 = seed["edificio_a", "102"].id

    # 1) Dos visitas con la misma patente: una futura y una activa ahora -> abre con la activa
    ahora_loc = ahora_local()
    db.add_all([
        Visita(
            edificio_id="edificio_a", unidad_id=uid_101, nombre_visita="Visita Futura",
            patente="VIS123", usa_estacionamiento=True,
            desde=ahora_loc + timedelta(hours=3), hasta=ahora_loc + timedelta(hours=5),
            codigo_qr="qr-futura-1", estado=EstadoVisita.reservada,
        ),
        Visita(
            edificio_id="edificio_a", unidad_id=uid_101, nombre_visita="Visita Activa",
            patente="VIS123", usa_estacionamiento=True,
            desde=ahora_loc - timedelta(minutes=10), hasta=ahora_loc + timedelta(hours=1),
            codigo_qr="qr-activa-1", estado=EstadoVisita.reservada,
        ),
    ])
    db.commit()
    dec = access.decidir(db, ed, "VIS123", punto="vehicular", tipo="patente")
    assert dec.abrir is True

    # 2) Correlación sticker_y_patente con dos vehículos intercalados no produce falso positivo
    ed.modo_acceso = ModoAcceso.sticker_y_patente.value
    ed.antirrebote_s = 0
    t_a = Tag(edificio_id="edificio_a", unidad_id=uid_101, uid="E20000172211014418900001", tipo=TipoTag.vehicular, formato="epc")
    t_b = Tag(edificio_id="edificio_a", unidad_id=uid_102, uid="E20000172211014418900002", tipo=TipoTag.vehicular, formato="epc")
    db.add_all([t_a, t_b])
    db.flush()
    db.add_all([
        Vehiculo(edificio_id="edificio_a", unidad_id=uid_101, patente="AAAA11", tag_id=t_a.id),
        Vehiculo(edificio_id="edificio_a", unidad_id=uid_102, patente="BBBB22", tag_id=t_b.id),
    ])
    db.commit()

    d1 = access.decidir(db, ed, t_a.uid, punto="vehicular", tipo="sticker")
    d2 = access.decidir(db, ed, t_b.uid, punto="vehicular", tipo="sticker")
    assert d1.codigo == "esperando" and d2.codigo == "esperando"
    d_match_a = access.decidir(db, ed, "AAAA11", punto="vehicular", tipo="patente")
    assert d_match_a.abrir is True and d_match_a.codigo == "ok"

    # 3) Descarga de documento usa nombre saneado + extensión
    res_adm = db.scalar(select(Residente).where(Residente.email == "ana@x.cl"))
    doc = Documento(
        edificio_id="edificio_a", externo_id="00000000-0000-0000-0000-000000000123",
        titulo="Reglamento Copropiedad 2026!", categoria="reglamento",
        publico_comunidad=True, creado_por=res_adm.id,
    )
    db.add(doc)
    db.commit()
    monkeypatch.setattr(docmind, "request", lambda *a, **kw: (b"%PDF-demo", "application/pdf"))
    dl = client.get(f"{BASE}/documentos/{doc.id}/descargar", headers=admin)
    assert dl.status_code == 200
    assert 'filename="Reglamento_Copropiedad_2026.pdf"' in dl.headers.get("content-disposition", "")


def test_c2_ronda4_llm_automation_saas_iot_y_memoria(client, seed, db):
    _crear_superadmin(db, seed)
    admin = login(client, "edificio_a", "ana@x.cl")
    sup = login(client, "edificio_a", "super.c2@x.cl")
    ed = db.get(Edificio, "edificio_a")
    res_adm = db.scalar(select(Residente).where(Residente.email == "ana@x.cl"))

    # 1) llm.analizar_edificio: desviación filtra por período y proyección no descuenta 2 veces cuentas por pagar
    db.add(PresupuestoRubro(edificio_id="edificio_a", periodo="2026-10", categoria="aseo", monto_presupuestado=100000))
    db.add(Pago(edificio_id="edificio_a", unidad_id=seed["edificio_a", "101"].id, monto=500000, fecha=date(2026, 10, 5), referencia="P1", ref_banco="P-LLM-1", conciliado=True))
    db.add_all([
        MovimientoContable(edificio_id="edificio_a", fecha=date(2026, 9, 10), periodo="2026-09", tipo="egreso", categoria="aseo", concepto="Aseo sept", monto=90000, estado="pagado"),
        MovimientoContable(edificio_id="edificio_a", fecha=date(2026, 10, 10), periodo="2026-10", tipo="egreso", categoria="aseo", concepto="Aseo oct", monto=40000, estado="pendiente"),
    ])
    db.commit()
    ia = llm.analizar_edificio(db, "edificio_a")
    aseo_dev = next(d for d in ia["desviaciones_presupuesto"] if d["categoria"] == "aseo")
    assert aseo_dev["ejecutado"] == 40000.0
    assert aseo_dev["alerta_desviacion"] is False
    # saldo_caja = 500000 - 90000 (pagado) = 410000; proyeccion = 410000 + 0 - 40000 (pendiente) = 370000
    assert ia["resumen_financiero"]["saldo_caja"] == 410000.0
    assert ia["resumen_financiero"]["proyeccion_caja_30d"] == 370000.0

    # 2) automation tolera intervalo_dias=0 sin ZeroDivisionError
    db.add(PlanMantenimiento(
        edificio_id="edificio_a", titulo="Revisión ascensor",
        responsable_id=res_adm.id, intervalo_dias=0, proxima_fecha=date(2020, 1, 1), activo=True,
    ))
    db.commit()
    res_auto = automation.ejecutar(db, "edificio_a", hoy=date(2026, 12, 1))
    db.commit()
    assert res_auto["creadas"] >= 1

    # 3) Comercial onboarding valida admin_rut y audita evento
    assert client.post("/saas/onboarding", headers=sup, json={
        "edificio_id": "ed_bad_rut", "nombre": "Ed Bad", "admin_email": "adm@bad.cl",
        "admin_rut": "99.999.999-1", "unidades": ["101"],
    }).status_code == 422
    ok_onb = client.post("/saas/onboarding", headers=sup, json={
        "edificio_id": "ed_good_c2", "nombre": "Ed Good", "admin_email": "adm@good.cl",
        "admin_rut": "12.345.678-5", "unidades": ["101", "102"],
    })
    assert ok_onb.status_code == 201
    assert db.scalar(select(Evento).where(Evento.edificio_id == "ed_good_c2", Evento.tipo == "saas.onboarding")) is not None

    # 4) Organizaciones cuentan miembros vía SQL
    org = client.post("/saas/organizaciones", headers=sup, json={"nombre": "Gestora C2", "slug": "gestora-c2"}).json()
    assert client.post(f"/saas/organizaciones/{org['id']}/miembros", headers=sup, json={"email": "ops@c2.cl", "rol": "gestor"}).status_code == 201
    orgs = client.get("/saas/organizaciones", headers=sup).json()
    assert next(o for o in orgs if o["id"] == org["id"])["miembros"] == 1

    # 5) IoT confirmar registra evento de auditoría
    disp = Dispositivo(edificio_id="edificio_a", nombre="Lab 1", punto="vehicular", clave_hash=hash_clave_dispositivo("dev-secret-c2"), laboratorio=True)
    db.add(disp)
    db.flush()
    cmd = ComandoAcceso(
        edificio_id="edificio_a", dispositivo_id=disp.id, actor_id=res_adm.id,
        idempotencia="idemp-iot-c2-0001", nonce="n" * 36, motivo="Prueba laboratorio",
        estado="entregado", expira=utcnow() + timedelta(seconds=60),
    )
    db.add(cmd)
    db.commit()
    conf = client.post(
        f"/api/v1/{ed.id}/dispositivos/{disp.id}/comandos/{cmd.id}/confirmar",
        headers={"X-Device-Key": "dev-secret-c2"},
        json={"nonce": "n" * 36, "estado": "ejecutado"},
    )
    assert conf.status_code == 200
    assert db.scalar(select(Evento).where(Evento.edificio_id == "edificio_a", Evento.tipo == "dispositivo.comando_confirmado")) is not None

    # 6) memoria_qa rechaza resumen > 4000 caracteres
    assert client.post(f"{BASE}/ia/memoria", headers=admin, json={
        "clave_tema": "tema_largo", "resumen": "x" * 4001,
    }).status_code == 422
