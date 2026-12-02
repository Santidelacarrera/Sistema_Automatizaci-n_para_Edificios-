from app.models import Evento, Residente

from conftest import login


def _id(db, email):
    return db.query(Residente).filter_by(email=email).one().id


def test_exportar_datos_personales_y_queda_registrado(client, seed, db):
    h = login(client, "edificio_a", "ana@x.cl")
    rid = _id(db, "beto@x.cl")
    r = client.get(f"/edificios/edificio_a/residentes/{rid}/datos-personales", headers=h)
    assert r.status_code == 200 and r.json()["residente"]["nombre"] == "Beto Soto"
    assert db.query(Evento).filter_by(tipo="privacidad.exportacion").count() == 1


def test_anonimizar_borra_datos_y_quita_acceso(client, seed, db):
    h = login(client, "edificio_a", "ana@x.cl")
    rid = _id(db, "beto@x.cl")
    assert client.post(f"/edificios/edificio_a/residentes/{rid}/anonimizar", headers=h).status_code == 200
    db.expire_all()
    r = db.get(Residente, rid)
    assert (r.nombre, r.rut, r.email, r.telefono, r.password_hash, r.activo) == ("[eliminado]", "", "", "", "", False)
    mal = client.post("/auth/login", json={"edificio_id": "edificio_a", "email": "beto@x.cl", "password": "secreto123"})
    assert mal.status_code == 401


def test_no_se_anonimiza_a_uno_mismo_ni_a_otro_edificio_ni_siendo_residente(client, seed, db):
    ha = login(client, "edificio_a", "ana@x.cl")
    assert client.post(f"/edificios/edificio_a/residentes/{_id(db, 'ana@x.cl')}/anonimizar", headers=ha).status_code == 409
    rid_b = _id(db, "carla@x.cl")
    assert client.post(f"/edificios/edificio_a/residentes/{rid_b}/anonimizar", headers=ha).status_code == 404
    hb = login(client, "edificio_a", "beto@x.cl")
    assert client.post(f"/edificios/edificio_a/residentes/{_id(db, 'ana@x.cl')}/anonimizar", headers=hb).status_code == 403
    assert client.get(f"/edificios/edificio_a/residentes/{_id(db, 'ana@x.cl')}/datos-personales", headers=hb).status_code == 403


def test_privacidad_ampliada_y_diagnostico_whatsapp_cloud(client, seed, db, monkeypatch):
    import hashlib
    import hmac
    import json
    from datetime import date
    import httpx
    from app.config import settings
    from app.models import ConversacionWA
    from app.memory_models import AuditoriaConsultaIA, MemoriaEpisodica
    from app.operations_models import EncuestaComunidad, RespuestaEncuesta, SuscripcionPush, VisitaRecurrente
    from app.services import diagnostico, whatsapp

    ha = login(client, "edificio_a", "ana@x.cl")
    rid = _id(db, "beto@x.cl")
    beto = db.get(Residente, rid)
    enc = EncuestaComunidad(edificio_id="edificio_a", titulo="Enc Priv", pregunta="¿Todo bien?")
    db.add(enc)
    db.flush()
    db.add_all([
        SuscripcionPush(edificio_id="edificio_a", residente_id=rid, endpoint="https://push.test/sub1"),
        RespuestaEncuesta(edificio_id="edificio_a", encuesta_id=enc.id, residente_id=rid, puntaje=5, comentario="Excelente atención de Beto"),
        VisitaRecurrente(edificio_id="edificio_a", unidad_id=beto.unidad_id, nombre_visita="Enfermera", vigente_hasta=date(2030, 1, 1)),
        MemoriaEpisodica(edificio_id="edificio_a", residente_id=rid, unidad_id=beto.unidad_id, categoria="consulta", clave_tema="clave", resumen="Beto preguntó deuda"),
        AuditoriaConsultaIA(edificio_id="edificio_a", residente_id=rid, rol="residente", pregunta_sanitizada="Mi deuda Beto", modo_respuesta="rag"),
        ConversacionWA(telefono="56933334444", estado="pidiendo", datos={"nombre": "Visita"}),
    ])
    db.commit()

    exp = client.get(f"/edificios/edificio_a/residentes/{rid}/datos-personales", headers=ha).json()
    assert len(exp["encuestas_respondidas"]) == 1 and len(exp["visitas_recurrentes"]) == 1 and len(exp["memorias_ia"]) == 1

    assert client.post(f"/edificios/edificio_a/residentes/{rid}/anonimizar", headers=ha).status_code == 200
    db.expire_all()
    assert db.query(SuscripcionPush).filter_by(residente_id=rid).count() == 0
    assert db.query(RespuestaEncuesta).filter_by(residente_id=rid).one().comentario == "[eliminado]"
    assert db.query(MemoriaEpisodica).filter_by(residente_id=rid).one().vigente is False
    assert db.query(AuditoriaConsultaIA).filter_by(residente_id=rid).one().pregunta_sanitizada == "[eliminado]"
    assert db.query(VisitaRecurrente).filter_by(unidad_id=beto.unidad_id).one().activa is False
    assert db.query(ConversacionWA).filter_by(telefono="56933334444").count() == 0

    # Meta Cloud enviar_imagen + webhook conversacional + diagnostico
    monkeypatch.setattr(settings, "whatsapp_cloud_token", "tok-cloud")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "999888")
    monkeypatch.setattr(settings, "whatsapp_app_secret", "sec-meta")
    llamadas = []
    def mock_post(url, **kw):
        llamadas.append(url)
        if url.endswith("/media"):
            return httpx.Response(200, json={"id": "media-123"}, request=httpx.Request("POST", url))
        return httpx.Response(200, json={"messages": [{"id": "m1"}]}, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", mock_post)

    res_img = whatsapp.enviar_imagen("56911112222", b"\x89PNG\r\n\x1a\nfake", "Pase QR")
    assert res_img.estado == "enviado" and any(u.endswith("/media") for u in llamadas)

    payload_bytes = json.dumps({
        "entry": [{"changes": [{"value": {"messages": [
            {"id": "wamid.vis.1", "from": "56911112222", "type": "text", "text": {"body": "visita Juan mañana 18:00"}}
        ]}}]}]
    }).encode()
    sig = "sha256=" + hmac.new(b"sec-meta", payload_bytes, hashlib.sha256).hexdigest()
    w = client.post("/webhooks/whatsapp/cloud", content=payload_bytes,
                    headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})
    assert w.status_code == 200 and w.json()["intent"] == "reservar_visita"

    rep = diagnostico.reporte()
    assert rep["whatsapp"]["proveedor"] == "meta_cloud"
    assert "mfa" in rep and "pasarela" in rep and "docmind" in rep and "canales_extra" in rep
