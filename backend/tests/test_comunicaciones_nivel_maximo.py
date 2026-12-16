"""Pruebas de confiabilidad máxima para comunicaciones, correo HTML/texto, outbox y automatizaciones."""
from datetime import timedelta

from app import db as db_mod, tasks
from app.config import hoy_local, settings, utcnow
from app.models import Cargo, Evento, Residente
from app.operations_models import AutomatizacionConfig, Dispositivo, Notificacion, Proveedor
from app.security import hash_clave_dispositivo
from app.services import automation, email as email_svc, notifications
from conftest import login


def test_email_texto_plano_headers_y_puertos_tls(monkeypatch):
    enviados = []

    class _FakeSMTPBase:
        def __init__(self, host, port, timeout=15, context=None):
            self.host = host
            self.port = port
            self.tls = False
            self.logged = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self, context=None):
            self.tls = True

        def login(self, user, pwd):
            self.logged = True

        def send_message(self, msg):
            enviados.append((type(self).__name__, self.port, self.tls, self.logged, msg))

    class _FakeSMTP(_FakeSMTPBase):
        pass

    class _FakeSMTPSSL(_FakeSMTPBase):
        pass

    monkeypatch.setattr(email_svc.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(email_svc.smtplib, "SMTP_SSL", _FakeSMTPSSL)
    monkeypatch.setattr(settings, "smtp_host", "smtp.prueba.local")
    monkeypatch.setattr(settings, "smtp_user", "mailer")
    monkeypatch.setattr(settings, "smtp_password", "clave")

    html = email_svc.render(
        email_svc.PLANTILLA_GASTO_COMUN,
        edificio="Edificio Piloto",
        periodo="2026-12",
        nombre="Ana Pérez",
        unidad="101",
        monto="$45.000",
        vencimiento="2026-12-30",
        codigo_cobro="CC-A-101",
    )

    monkeypatch.setattr(settings, "smtp_port", 587)
    r587 = email_svc.enviar("ana@x.cl", "Gastos 2026-12", html)
    assert r587.estado == "enviado"

    monkeypatch.setattr(settings, "smtp_port", 465)
    r465 = email_svc.enviar("ana@x.cl", "Gastos 2026-12 SSL", html)
    assert r465.estado == "enviado"

    assert enviados[0][0] == "_FakeSMTP" and enviados[0][1] == 587 and enviados[0][2] is True and enviados[0][3] is True
    assert enviados[1][0] == "_FakeSMTPSSL" and enviados[1][1] == 465 and enviados[1][3] is True

    msg_obj = enviados[0][4]
    assert msg_obj["Date"] and msg_obj["Message-ID"]
    plain_part = msg_obj.get_body(preferencelist=("plain",)).get_content()
    html_part = msg_obj.get_body(preferencelist=("html",)).get_content()
    assert "Hola Ana Pérez" in plain_part and "$45.000" in plain_part and "CC-A-101" in plain_part
    assert "#f6f4ef" in html_part.lower()


def test_outbox_masivo_gastos_y_circulares_idempotente_cero_perdidas(db, seed, monkeypatch):
    uid_101 = seed["edificio_a", "101"].id
    db.add(Cargo(
        edificio_id="edificio_a", unidad_id=uid_101, periodo="2027-01",
        concepto="GC:ordinario:Mantención", categoria="cuota_base",
        monto=55000, saldo=55000, vencimiento=hoy_local() + timedelta(days=10),
    ))
    db.commit()

    entregas_reales = []
    monkeypatch.setattr(settings, "smtp_host", "")  # primero encola sin red (sin pérdida)

    n1 = tasks.enviar_gastos_comunes("edificio_a", "2027-01")
    n2 = tasks.enviar_gastos_comunes("edificio_a", "2027-01")
    assert n1 == 1 and n2 == 0  # idempotente

    c1 = tasks.enviar_circular("edificio_a", "Corte programado de agua", "<p>Jueves 10:00 a 12:00</p>")
    c2 = tasks.enviar_circular("edificio_a", "Corte programado de agua", "<p>Jueves 10:00 a 12:00</p>")
    assert c1 == 2 and c2 == 0  # Ana + Beto, idempotente

    filas_outbox = db.query(Notificacion).filter_by(edificio_id="edificio_a", canal="email").all()
    assert len(filas_outbox) == 3 and all(f.estado == "pendiente" for f in filas_outbox)

    monkeypatch.setattr(settings, "smtp_host", "smtp.prueba.local")
    monkeypatch.setattr(email_svc, "enviar", lambda dest, asu, html: (
        entregas_reales.append((dest, asu, html)) or email_svc.ResultadoEnvio("correo", "enviado")
    ))
    res = notifications.procesar_desacoplado(db_mod.SessionLocal)
    assert res["enviados"] == 3 and res["fallidos"] == 0
    assert any("Corte programado" in asu and "Jueves 10:00" in html for _, asu, html in entregas_reales)


def test_centro_comunicaciones_resumen_reintento_y_prueba_correo(client, db, seed, monkeypatch):
    ana = db.query(Residente).filter_by(edificio_id="edificio_a", email="ana@x.cl").one()
    db.add_all([
        Notificacion(edificio_id="edificio_a", residente_id=ana.id, clave="k1", canal="email",
                     titulo="T1", texto="M1", estado="enviado", intentos=1),
        Notificacion(edificio_id="edificio_a", residente_id=ana.id, clave="k2", canal="email",
                     titulo="T2", texto="M2", estado="fallido", intentos=5, ultimo_error="Timeout"),
        Notificacion(edificio_id="edificio_a", residente_id=ana.id, clave="k3", canal="whatsapp",
                     titulo="T3", texto="M3", estado="cancelado", intentos=0),
        Notificacion(edificio_id="edificio_a", residente_id=ana.id, clave="k4", canal="app",
                     titulo="App", texto="Solo app", estado="disponible"),
    ])
    db.commit()

    hdr_res = login(client, "edificio_a", "beto@x.cl")
    hdr_adm = login(client, "edificio_a", "ana@x.cl")

    assert client.get("/edificios/edificio_a/notificaciones/entregas/resumen", headers=hdr_res).status_code == 403
    assert client.post("/edificios/edificio_a/notificaciones/entregas/reintentar", headers=hdr_res).status_code == 403
    assert client.post("/edificios/edificio_a/comunicaciones/prueba-correo", headers=hdr_res).status_code == 403

    r_res = client.get("/edificios/edificio_a/notificaciones/entregas/resumen", headers=hdr_adm)
    assert r_res.status_code == 200
    data = r_res.json()
    assert data["total"] == 3 and data["enviado"] == 1 and data["fallido"] == 1 and data["cancelado"] == 1
    assert data["por_canal"]["email"]["fallido"] == 1

    r_re = client.post("/edificios/edificio_a/notificaciones/entregas/reintentar", headers=hdr_adm, json={})
    assert r_re.status_code == 200 and r_re.json()["reencoladas"] == 1
    fallida = db.query(Notificacion).filter_by(edificio_id="edificio_a", clave="k2").one()
    db.refresh(fallida)
    assert fallida.estado == "pendiente" and fallida.intentos == 0 and fallida.ultimo_error == ""
    assert db.query(Evento).filter_by(edificio_id="edificio_a", tipo="notificaciones.reintento").count() == 1

    monkeypatch.setattr(settings, "smtp_host", "smtp.prueba.local")
    monkeypatch.setattr(email_svc, "enviar", lambda dest, asu, html: email_svc.ResultadoEnvio("correo", "enviado"))
    for _ in range(5):
        r_tst = client.post("/edificios/edificio_a/comunicaciones/prueba-correo", headers=hdr_adm)
        assert r_tst.status_code == 200 and r_tst.json() == {"estado": "enviado", "motivo": "", "destino": "ana@x.cl"}
    assert client.post("/edificios/edificio_a/comunicaciones/prueba-correo", headers=hdr_adm).status_code == 429


def test_automatizacion_encola_outbox_externo_sin_hardware(db, seed, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.prueba.local")
    hoy = hoy_local()
    db.add(AutomatizacionConfig(edificio_id="edificio_a", activa=True, recordatorios_pago=True,
                                contratos_dias=30, max_notificaciones=50))
    db.add(Proveedor(edificio_id="edificio_a", nombre="Mantención Ascensores", rut="76.222.333-4",
                     contacto="prov@x.cl", servicio="Ascensores", contrato_hasta=hoy + timedelta(days=5), activo=True))
    # Dispositivo desconectado debe generar alerta interna (app) sin disparar correo externo
    db.add(Dispositivo(edificio_id="edificio_a", nombre="ESP32 Portón", punto="vehicular",
                       clave_hash=hash_clave_dispositivo("esp-test"), activo=True,
                       creado=utcnow() - timedelta(days=1)))
    db.commit()

    res1 = automation.ejecutar(db, "edificio_a", hoy=hoy)
    db.commit()
    assert res1["alertas"] >= 2

    emails = db.query(Notificacion).filter_by(edificio_id="edificio_a", canal="email").all()
    assert any("Mantención Ascensores" in n.texto for n in emails)
    assert not any("ESP32 Portón" in n.texto for n in emails)

    res2 = automation.ejecutar(db, "edificio_a", hoy=hoy)
    db.commit()
    assert res2["alertas"] == 0
