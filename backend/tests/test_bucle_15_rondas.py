"""Regresiones verificadas en el bucle de 15 rondas (P0/P1/P2 backend y BD)."""
from datetime import timedelta
import json
from uuid import uuid4

import httpx
from fastapi import HTTPException
import pytest
from sqlalchemy import func, select, text

from app import db as db_mod, events
from app.commercial_models import ClienteSaaS, CobroSaaS, PlanComercial, Suscripcion
from app.config import ahora_local, hoy_local, settings, utcnow
from app.memory_models import MensajeMemoria, SesionMemoria
from app.models import (Cargo, Edificio, EspacioComun, EstadoTag, EstadoVisita,
                        IntentoLogin, ReservaEspacio, Residente, Rol, Tag, Visita)
from app.operations_models import Dispositivo, Notificacion
from app.security import hash_clave_dispositivo, hash_password
from app.services import access, email as email_svc, notifications, payment_gateways, privacidad
from app.services.realtime import realtime_manager
from conftest import login


def test_pasarelas_fallan_cerrado_si_falta_referencia_o_moneda(db, seed, monkeypatch):
    real_client = httpx.Client

    def _mock_client(handler):
        return lambda *a, **kw: real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(settings, "transbank_commerce_code", "cc")
    monkeypatch.setattr(settings, "transbank_api_key", "key")
    monkeypatch.setattr(payment_gateways.httpx, "Client", _mock_client(
        lambda req: httpx.Response(200, json={
            "status": "AUTHORIZED", "response_code": 0, "amount": 10000, "buy_order": "", "authorization_code": "1213",
        }),
    ))
    with pytest.raises(HTTPException) as exc:
        payment_gateways.confirmar_transaccion("transbank", "tok1", 10000, orden_compra="ORD-123456")
    assert exc.value.status_code == 409

    monkeypatch.setattr(settings, "mercadopago_access_token", "mp_tok")
    monkeypatch.setattr(payment_gateways.httpx, "Client", _mock_client(
        lambda req: httpx.Response(200, json={
            "status": "approved", "transaction_amount": 10000, "external_reference": "", "currency_id": "CLP",
        }),
    ))
    with pytest.raises(HTTPException) as exc_mp:
        payment_gateways.confirmar_transaccion("mercadopago", "tok-mp", 10000, orden_compra="ORD-123456", payment_id="999")
    assert exc_mp.value.status_code == 409

    monkeypatch.setattr(payment_gateways.httpx, "Client", _mock_client(
        lambda req: httpx.Response(200, json={
            "status": "approved", "transaction_amount": 10000, "external_reference": "ORD-123456", "currency_id": "USD",
        }),
    ))
    with pytest.raises(HTTPException) as exc_cur:
        payment_gateways.confirmar_transaccion("mercadopago", "tok-mp", 10000, orden_compra="ORD-123456", payment_id="999")
    assert exc_cur.value.status_code == 409

    monkeypatch.setattr(settings, "khipu_api_key", "kh_key")
    monkeypatch.setattr(payment_gateways.httpx, "Client", _mock_client(
        lambda req: httpx.Response(200, json={
            "status": "done", "amount": 10000, "transaction_id": "ORD-123456", "currency": "USD",
        }),
    ))
    with pytest.raises(HTTPException) as exc_kh:
        payment_gateways.confirmar_transaccion("khipu", "pid-1", 10000, orden_compra="ORD-123456")
    assert exc_kh.value.status_code == 409


def test_cobro_saas_anulado_permite_reemitir_y_activo_duplicado_falla_409(client, db, seed):
    sa = Residente(
        edificio_id="edificio_a", unidad_id=seed["edificio_a", "101"].id,
        nombre="Superadmin SaaS", rut="15.555.555-5", email="saas@x.cl",
        rol=Rol.superadmin, password_hash=hash_password("secreto123"),
    )
    cli = ClienteSaaS(nombre="Inmo Test", rut="76.123.456-7", contacto="cto@test.cl")
    plan = PlanComercial(nombre="Plan Pro Test", precio_mensual=50000, max_unidades=100, max_residentes=400, max_dispositivos=10)
    db.add_all([sa, cli, plan])
    db.flush()
    db.add(Suscripcion(
        edificio_id="edificio_a", cliente_id=cli.id, plan_id=plan.id,
        estado="activa", vigente_hasta=hoy_local() + timedelta(days=365),
    ))
    db.commit()

    hdr = login(client, "edificio_a", "saas@x.cl")
    periodo = hoy_local().strftime("%Y-%m")
    venc1 = (hoy_local() + timedelta(days=10)).isoformat()
    venc2 = (hoy_local() + timedelta(days=20)).isoformat()

    r1 = client.post("/saas/suscripciones/edificio_a/cobros", headers=hdr, json={"periodo": periodo, "vencimiento": venc1})
    assert r1.status_code == 201, r1.text
    cid1 = r1.json()["id"]

    r_dup = client.post("/saas/suscripciones/edificio_a/cobros", headers=hdr, json={"periodo": periodo, "vencimiento": venc2})
    assert r_dup.status_code == 409

    r_anul = client.post(
        f"/saas/cobros/{cid1}/resolver",
        headers=hdr,
        json={"estado": "anulado", "referencia": "REV-001", "motivo": "Error en monto facturado"},
    )
    assert r_anul.status_code == 200, r_anul.text
    r2 = client.post("/saas/suscripciones/edificio_a/cobros", headers=hdr, json={"periodo": periodo, "vencimiento": venc2})
    assert r2.status_code == 201, r2.text
    assert r2.json()["id"] != cid1
    assert db.scalar(select(func.count(CobroSaaS.id)).where(CobroSaaS.edificio_id == "edificio_a", CobroSaaS.periodo == periodo)) == 2


def test_privacidad_anonimizar_usa_str_bloqueado_y_borra_chat_memoria(db, seed):
    r_beto = db.scalar(select(Residente).where(Residente.edificio_id == "edificio_a", Residente.email == "beto@x.cl"))
    tag = access.asignar_tag(db, db.get(Edificio, "edificio_a"), r_beto.unidad_id, "E28011700000000000000777",
                             access.TipoTag.vehicular, r_beto.id)
    ses = SesionMemoria(sesion_uuid=uuid4().hex, edificio_id="edificio_a", residente_id=r_beto.id, unidad_id=r_beto.unidad_id)
    db.add(ses)
    db.flush()
    db.add(MensajeMemoria(sesion_id=ses.id, rol="usuario", contenido="Mi RUT es 9.876.543-2"))
    db.commit()

    privacidad.anonimizar(db, r_beto)
    db.commit()
    db.expire_all()

    tag_db = db.get(Tag, tag.id)
    assert tag_db.estado == EstadoTag.bloqueado.value == "bloqueado"
    assert db.scalar(select(func.count(SesionMemoria.id)).where(SesionMemoria.residente_id == r_beto.id)) == 0
    assert db.scalar(select(func.count(MensajeMemoria.id)).where(MensajeMemoria.sesion_id == ses.id)) == 0


def test_resolver_reserva_rechazada_es_terminal_y_conserva_cargo_pagado(client, db, seed):
    admin = login(client, "edificio_a", "ana@x.cl")
    uid = seed["edificio_a", "102"].id
    esp = EspacioComun(edificio_id="edificio_a", nombre="quincho_test", accion="reservar_quincho", tarifa=25000, aforo=20)
    db.add(esp)
    db.flush()
    ini = ahora_local() + timedelta(days=5)
    cargo = Cargo(edificio_id="edificio_a", unidad_id=uid, periodo=hoy_local().strftime("%Y-%m"),
                  concepto="Reserva quincho", monto=25000, saldo=0, vencimiento=hoy_local())
    db.add(cargo)
    db.flush()
    res = ReservaEspacio(edificio_id="edificio_a", espacio_id=esp.id, unidad_id=uid,
                         desde=ini, hasta=ini + timedelta(hours=3), estado="pendiente", cargo_id=cargo.id)
    db.add(res)
    db.commit()

    r_rec = client.post(f"/edificios/edificio_a/reservas-espacio/{res.id}/resolver", headers=admin,
                        json={"decision": "rechazada", "motivo": "Mantención"})
    assert r_rec.status_code == 200, r_rec.text
    db.expire_all()
    assert db.get(ReservaEspacio, res.id).cargo_id == cargo.id

    r_reapr = client.post(f"/edificios/edificio_a/reservas-espacio/{res.id}/resolver", headers=admin,
                          json={"decision": "aprobada", "motivo": "Reabrir"})
    assert r_reapr.status_code == 409


def test_liberar_no_show_no_sufre_starvation_con_mas_de_500_visitas_futuras(db, seed):
    uid = seed["edificio_a", "101"].id
    ahora = ahora_local()
    futuro = ahora + timedelta(days=10)
    db.add_all([
        Visita(edificio_id="edificio_a", unidad_id=uid, nombre_visita=f"Futura {i}",
               desde=futuro, hasta=futuro + timedelta(hours=2),
               codigo_qr=f"QR-FUT-{i}-{uuid4().hex[:8]}", estado=EstadoVisita.reservada, usos=0)
        for i in range(520)
    ])
    vencida = Visita(edificio_id="edificio_a", unidad_id=uid, nombre_visita="Vencida Real",
                     desde=ahora - timedelta(hours=2), hasta=ahora + timedelta(hours=1),
                     codigo_qr=f"QR-VENC-{uuid4().hex[:8]}", estado=EstadoVisita.reservada, usos=0)
    db.add(vencida)
    db.commit()

    n = access.liberar_no_show(db)
    db.commit()
    assert n >= 1
    assert db.get(Visita, vencida.id).estado == EstadoVisita.no_show


def test_notificaciones_lease_expirado_no_sobrescribe_enviado(db, seed, monkeypatch):
    r_beto = db.scalar(select(Residente).where(Residente.edificio_id == "edificio_a", Residente.email == "beto@x.cl"))
    notif = Notificacion(
        edificio_id="edificio_a", residente_id=r_beto.id, clave=f"lease-{uuid4().hex}",
        canal="email", titulo="Aviso", texto="Cuerpo", estado="pendiente",
        intentos=0, proximo_intento=utcnow() - timedelta(minutes=10),
    )
    db.add(notif)
    db.commit()

    def simular_reclamo_concurrente(_dest, _asunto, _html):
        with db.bind.connect() as conn:
            conn.execute(
                text("UPDATE notificaciones SET estado = 'enviado', intentos = 99 WHERE id = :nid"),
                {"nid": notif.id},
            )
            conn.commit()
        raise RuntimeError("timeout simulado worker A")

    monkeypatch.setattr(email_svc, "configurado", lambda: True)
    monkeypatch.setattr(email_svc, "enviar", simular_reclamo_concurrente)

    stats = notifications.procesar_desacoplado(db_mod.SessionLocal, limite=10)
    assert isinstance(stats, dict)
    db.expire_all()
    n_db = db.get(Notificacion, notif.id)
    assert n_db.estado == "enviado"
    assert n_db.intentos == 99


def test_eventos_ws_solo_se_emiten_despues_de_commit(db, seed, monkeypatch):
    emitidos = []
    monkeypatch.setattr(realtime_manager, "emitir_desde_sync", lambda eid, payload: emitidos.append((eid, payload)))
    uid = seed["edificio_a", "101"].id

    events.publish(db, "edificio_a", "pago.conciliado", {"unidad_id": uid, "monto": 1000, "deuda": 5000})
    assert emitidos == []
    db.rollback()
    assert emitidos == []

    events.publish(db, "edificio_a", "pago.conciliado", {"unidad_id": uid, "monto": 2000, "deuda": 3000})
    assert emitidos == []
    db.commit()
    assert len(emitidos) == 1
    assert emitidos[0][1]["payload"]["monto"] == 2000


def test_iot_abrir_limpia_intentos_fallidos_tras_exito(client, db, seed):
    disp = Dispositivo(edificio_id="edificio_a", nombre="Porton Principal", punto="porton",
                       clave_hash=hash_clave_dispositivo("dev-secret-1"), ultima_comunicacion=utcnow())
    db.add(disp)
    db.commit()

    admin = login(client, "edificio_a", "ana@x.cl")
    uid_admin = db.scalar(select(Residente.id).where(Residente.edificio_id == "edificio_a", Residente.email == "ana@x.cl"))
    for i in range(2):
        r_bad = client.post(f"/edificios/edificio_a/dispositivos/{disp.id}/abrir", headers=admin,
                            json={"motivo": "Prueba de apertura", "password": "incorrecta", "idempotencia": f"bad-{i}-{uuid4().hex[:16]}"})
        assert r_bad.status_code == 401
    assert db.scalar(select(func.count(IntentoLogin.id)).where(
        IntentoLogin.clave == f"abrir:{uid_admin}", IntentoLogin.exitoso.is_(False))) == 2

    r_ok = client.post(f"/edificios/edificio_a/dispositivos/{disp.id}/abrir", headers=admin,
                       json={"motivo": "Emergencia validada", "password": "secreto123", "idempotencia": f"ok-{uuid4().hex[:20]}"})
    assert r_ok.status_code == 201, r_ok.text
    assert db.scalar(select(func.count(IntentoLogin.id)).where(
        IntentoLogin.clave == f"abrir:{uid_admin}", IntentoLogin.exitoso.is_(False))) == 0


def test_validacion_inputs_perfil_reglamento_torre_y_asistencia(client, db, seed):
    admin = login(client, "edificio_a", "ana@x.cl")

    r_torre = client.post("/edificios/edificio_a/comunicados-torre", headers=admin,
                          json={"torre": None, "titulo": "Aviso", "cuerpo": "Cuerpo"})
    assert r_torre.status_code == 422

    r_prof = client.patch("/edificios/edificio_a/mi-perfil", headers=admin, json={"email": ""})
    assert r_prof.status_code == 422

    reg_resp = client.post("/edificios/edificio_a/reglamentos", headers=admin,
                           json={"titulo": "Reglamento Base", "version": "1.0", "contenido": "Contenido valido largo"})
    assert reg_resp.status_code == 201, reg_resp.text
    reg = reg_resp.json()
    r_upd = client.patch(f"/edificios/edificio_a/reglamentos/{reg['id']}", headers=admin, json={"titulo": "X"})
    assert r_upd.status_code == 422

    trab_r = client.post("/edificios/edificio_a/personal", headers=admin,
                         json={"nombre": "Luis Guardia", "rut": "11.111.111-1", "cargo": "conserje"})
    assert trab_r.status_code == 201, trab_r.text
    trab = trab_r.json()
    asis = client.post("/edificios/edificio_a/personal/asistencia", headers=admin,
                       json={"trabajador_id": trab["id"], "tipo": "asistencia", "entrada": "08:00", "salida": "17:00"})
    assert asis.status_code == 201, asis.text
    body = asis.json()
    assert body["entrada"] == "08:00"
    assert body["salida"] == "17:00"
    assert body["fecha"] == hoy_local().isoformat()
    assert json.loads(json.dumps(body))["creado"].endswith("Z")
