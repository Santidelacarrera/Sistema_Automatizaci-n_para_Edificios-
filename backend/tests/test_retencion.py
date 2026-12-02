from datetime import timedelta

from app.config import ahora_local, settings, utcnow
from app.models import AccesoLog, EstadoVisita, Evento, IntentoLogin, LecturaPendiente, Visita
from app.services import retencion


def _vieja(dias):
    return utcnow() - timedelta(days=dias)


def test_borra_lo_vencido_y_conserva_lo_reciente(db, seed):
    db.add_all([
        AccesoLog(edificio_id="edificio_a", token="BBCD12", punto="vehicular", permitido=True, creado=_vieja(settings.retencion_accesos_dias + 1)),
        AccesoLog(edificio_id="edificio_a", token="KLPR45", punto="vehicular", permitido=True, creado=_vieja(1)),
        Evento(edificio_id="edificio_a", tipo="x", payload={}, creado=_vieja(settings.retencion_eventos_dias + 1)),
        Evento(edificio_id="edificio_a", tipo="y", payload={}, creado=_vieja(2)),
        IntentoLogin(clave="a|b", creado=_vieja(settings.retencion_intentos_login_dias + 1)),
        LecturaPendiente(edificio_id="edificio_a", punto="p", fuente="sticker", valor="V", creado=_vieja(2)),
    ])
    db.flush()
    res = retencion.purgar(db)
    assert res["accesos"] == 1 and res["eventos"] == 1 and res["intentos_login"] == 1 and res["lecturas_pendientes"] == 1
    assert [a.token for a in db.query(AccesoLog).all()] == ["KLPR45"]
    assert [e.tipo for e in db.query(Evento).all()] == ["y"]


def test_visitas_viejas_se_anonimizan_sin_perder_el_registro(db, seed):
    vieja = ahora_local() - timedelta(days=settings.retencion_visitas_dias + 5)
    reciente = ahora_local() - timedelta(days=2)
    uid = seed["edificio_a", "101"].id
    for i, fin in enumerate((vieja, reciente)):
        db.add(Visita(edificio_id="edificio_a", unidad_id=uid, nombre_visita=f"Persona {i}", patente="BBCD12",
                      desde=fin - timedelta(hours=2), hasta=fin, codigo_qr=f"qr{i}", estado=EstadoVisita.llego))
    db.flush()
    assert retencion.purgar(db)["visitas_anonimizadas"] == 1
    por_qr = {v.codigo_qr: v for v in db.query(Visita)}
    assert por_qr["qr0"].nombre_visita == "[eliminado]" and por_qr["qr0"].patente == ""
    assert por_qr["qr1"].nombre_visita == "Persona 1" and por_qr["qr1"].patente == "BBCD12"
    assert retencion.purgar(db)["visitas_anonimizadas"] == 0  # idempotente


def test_plazo_cero_desactiva_la_purga(db, seed, monkeypatch):
    monkeypatch.setattr(settings, "retencion_accesos_dias", 0)
    db.add(AccesoLog(edificio_id="edificio_a", token="T", punto="p", permitido=True, creado=_vieja(9999)))
    db.flush()
    assert retencion.purgar(db)["accesos"] == 0


def test_purga_estado_tecnico_de_whatsapp(db, seed):
    from app.models import ConversacionWA, MensajeWA
    db.add_all([MensajeWA(msg_id="viejo", creado=_vieja(8)), MensajeWA(msg_id="nuevo", creado=_vieja(1)),
                ConversacionWA(telefono="1", estado="pidiendo", datos={}, actualizado=_vieja(2)),
                ConversacionWA(telefono="2", estado="pidiendo", datos={}, actualizado=utcnow())])
    db.flush()
    res = retencion.purgar(db)
    assert res["mensajes_wa"] == 1 and res["conversaciones_wa"] == 1
    assert [m.msg_id for m in db.query(MensajeWA)] == ["nuevo"] and [c.telefono for c in db.query(ConversacionWA)] == ["2"]


def test_purga_errores_auditoria_ia_y_porteria_ampliada(db, seed):
    from app.memory_models import AuditoriaConsultaIA
    from app.models import Residente
    from app.operations_models import AdjuntoOperacion, ErrorLog, RegistroPorteria
    adm = db.query(Residente).filter_by(email="ana@x.cl").one()
    db.add_all([
        ErrorLog(ruta="/x", metodo="GET", edificio_id="edificio_a", mensaje="err", creado=_vieja(settings.retencion_eventos_dias + 2)),
        AuditoriaConsultaIA(edificio_id="edificio_a", residente_id=adm.id, rol="admin", pregunta_sanitizada="q", modo_respuesta="rag", creado=_vieja(settings.retencion_eventos_dias + 2)),
        RegistroPorteria(edificio_id="edificio_a", tipo="delivery", nombre="Repartidor Viejo", rut="11-1", empresa="Correos", registrado_por=adm.id, entrada=_vieja(settings.retencion_visitas_dias + 2)),
        AdjuntoOperacion(edificio_id="edificio_a", entidad="porteria_visita", entidad_id=1, nombre_archivo="a.png", mime_type="image/png", contenido_b64="YQ==", autorizado_por=adm.id, creado=_vieja(settings.retencion_visitas_dias + 2)),
    ])
    db.flush()
    res = retencion.purgar(db)
    assert res["errores_log"] == 1 and res["auditoria_ia"] == 1
    assert res["porteria_anonimizados"] == 1 and res["adjuntos_porteria"] == 1
    assert db.query(RegistroPorteria).one().nombre == "[eliminado]"
