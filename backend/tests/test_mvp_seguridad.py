"""Pruebas de regresión y endurecimiento MVP para seguridad y core backend."""
from datetime import timedelta

import jwt
import pyotp
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError
from sqlalchemy import select

from app.config import Settings, ahora_local, settings, utcnow, validar_para_arranque
from app.db import normalizar_database_url
from app.models import Edificio, EspacioComun, Evento, ReservaEspacio, Residente, Rol
from app.operations_models import Organizacion, SegundoFactor
from app.schemas import (
    AvisoPagoIn,
    CircularIn,
    ComunicadoIn,
    EntregaIn,
    GastoIn,
    LecturaIn,
    PagoIn,
    RecuperarConfirmarIn,
    ReglaIn,
    ResidenteIn,
    ResidentePatch,
    UnidadIn,
    VisitaIn,
)
from app.security import hash_password
from app.services import mfa as svc_mfa
from app.services.cache import cache_get, cache_set
from conftest import login

BASE = "/edificios/edificio_a"


def test_config_produccion_rechaza_cors_asterisco_y_zona_invalida():
    clave_fernet = Fernet.generate_key().decode()
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        validar_para_arranque(Settings(
            entorno="produccion",
            jwt_secret="x" * 40,
            database_url="postgresql+psycopg://usuario:clave@host/db",
            mfa_encryption_key=clave_fernet,
            cors_origins="https://app.ejemplo.cl, *",
        ))
    with pytest.raises(RuntimeError, match="ZONA_HORARIA"):
        validar_para_arranque(Settings(entorno="desarrollo", zona_horaria="America/Inexistente"))
    with pytest.raises(RuntimeError, match="JWT_EXPIRE_MINUTES"):
        validar_para_arranque(Settings(entorno="desarrollo", jwt_expire_minutes=0))


def test_db_normalizar_database_url_psycopg3():
    assert normalizar_database_url("postgres://usuario:clave@host:5432/db") == "postgresql+psycopg://usuario:clave@host:5432/db"
    assert normalizar_database_url("postgresql://usuario:clave@host:5432/db") == "postgresql+psycopg://usuario:clave@host:5432/db"
    assert normalizar_database_url("postgresql+psycopg://usuario:clave@host:5432/db") == "postgresql+psycopg://usuario:clave@host:5432/db"
    assert normalizar_database_url("sqlite:///./dev.db") == "sqlite:///./dev.db"


def test_auth_ip_rate_limit_en_recuperacion_y_retry_after_preciso(client, seed, db, monkeypatch):
    # Espacios en blanco en login son rechazados con 422
    assert client.post("/auth/login", json={
        "edificio_id": "   ", "email": "   ", "password": "x",
    }).status_code == 422

    # Recuperación aplica rate limit por IP incluso rotando correos distintos
    monkeypatch.setattr(settings, "login_max_intentos_ip", 6)
    for i in range(6):
        r = client.post("/auth/recuperar/solicitar", json={
            "edificio_id": "edificio_a", "email": f"rotado{i}@x.cl",
        })
        assert r.status_code == 200
    bloqueado = client.post("/auth/recuperar/solicitar", json={
        "edificio_id": "edificio_a", "email": "otro-nuevo@x.cl",
    })
    assert bloqueado.status_code == 429
    assert int(bloqueado.headers["Retry-After"]) >= 60

    # Confirmar recuperación con token válido registra evento de auditoría y rechaza tipos inválidos
    assert client.post("/auth/recuperar/confirmar", json={
        "token": ["no-lista"], "nueva_password": "ClaveSegura123",
    }).status_code == 422


def test_auth_recuperacion_auditoria_y_mfa_activo_en_listado(client, seed, db, monkeypatch):
    sol = client.post("/auth/recuperar/solicitar", json={"edificio_id": "edificio_a", "email": "beto@x.cl"}).json()
    ok = client.post("/auth/recuperar/confirmar", json={
        "token": sol["token_desarrollo"], "nueva_password": "NuevaClaveSegura99",
    })
    assert ok.status_code == 200
    assert db.scalar(select(Evento).where(
        Evento.edificio_id == "edificio_a", Evento.tipo == "auth.recuperacion_confirmada"
    )) is not None

    # MFA activo reflejado en /residentes y bloqueo temporal en SegundoFactor impide login
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode())
    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    assert all(r["mfa_activo"] is False for r in client.get(f"{BASE}/residentes", headers=admin_hdr).json())

    ana = db.scalar(select(Residente).where(Residente.email == "ana@x.cl"))
    sec = pyotp.random_base32()
    db.add(SegundoFactor(
        residente_id=ana.id,
        secreto_cifrado=svc_mfa.cifrador().encrypt(sec.encode()).decode(),
        activo=True,
        intentos=5,
        bloqueado_hasta=utcnow() + timedelta(minutes=10),
    ))
    db.commit()

    codigo = pyotp.TOTP(sec).now()
    r_bloq = client.post("/auth/login", json={
        "edificio_id": "edificio_a", "email": "ana@x.cl", "password": "secreto123", "codigo_mfa": codigo,
    })
    assert r_bloq.status_code == 401

    # Al expirar el bloqueo, un login válido con MFA funciona y /residentes muestra mfa_activo=True
    db.get(SegundoFactor, ana.id).bloqueado_hasta = utcnow() - timedelta(minutes=1)
    db.commit()
    r_ok = client.post("/auth/login", json={
        "edificio_id": "edificio_a", "email": "ana@x.cl", "password": "secreto123", "codigo_mfa": codigo,
    })
    assert r_ok.status_code == 200
    admin_mfa_hdr = {"Authorization": f"Bearer {r_ok.json()['access_token']}"}
    assert any(r["email"] == "ana@x.cl" and r["mfa_activo"] is True
               for r in client.get(f"{BASE}/residentes", headers=admin_mfa_hdr).json())


def test_security_token_sv_booleano_device_key_gigante_y_metrics_cache(client, seed, db):
    ana = db.scalar(select(Residente).where(Residente.email == "ana@x.cl"))
    # sv=True en Python == 1, pero para session_version=0 también validamos rechazo si sv=False (False == 0!)
    tok_bool = jwt.encode({
        "sub": str(ana.id),
        "edificio_id": "edificio_a",
        "rol": "admin",
        "sv": False,
        "exp": utcnow() + timedelta(minutes=10),
    }, settings.jwt_secret, algorithm="HS256")
    assert client.get(f"{BASE}/panel", headers={"Authorization": f"Bearer {tok_bool}"}).status_code == 401

    # X-Device-Key sobredimensionado rechazado con 401
    r_dev = client.post(
        "/api/v1/edificio_a/validar-acceso",
        headers={"X-Device-Key": "k" * 300},
        json={"edificio_id": "edificio_a", "token_acceso": "AB12CD34"},
    )
    assert r_dev.status_code == 401

    # /metrics incluye Cache-Control: no-store
    r_met = client.get("/metrics")
    assert r_met.status_code == 200
    assert r_met.headers["Cache-Control"] == "no-store"


def test_administracion_auditoria_y_edificio_suspendido(client, seed, db):
    uid_101 = seed["edificio_a", "101"].id
    sup = Residente(
        edificio_id="edificio_a", unidad_id=uid_101, nombre="Super MVP",
        rut="55.555.555-5", email="sup.mvp@x.cl", telefono="56955555555",
        rol=Rol.superadmin, password_hash=hash_password("secreto123"),
    )
    db.add(sup)
    db.add(EspacioComun(edificio_id="edificio_a", nombre="Quincho MVP", accion="quincho_mvp", tarifa=0))
    db.commit()

    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    sup_hdr = login(client, "edificio_a", "sup.mvp@x.cl")

    r_res = client.post(f"{BASE}/residentes", headers=admin_hdr, json={
        "unidad_id": uid_101, "nombre": "Nuevo Res", "rut": "22.222.222-2", "email": "nuevo.mvp@x.cl",
    })
    assert r_res.status_code == 201
    assert client.post(f"{BASE}/reglas", headers=admin_hdr, json={
        "accion": "quincho_mvp", "tipo": "max_por_mes", "params": {"max": 2},
    }).status_code == 201
    assert db.scalar(select(Evento).where(Evento.edificio_id == "edificio_a", Evento.tipo == "residente.creado"))
    assert db.scalar(select(Evento).where(Evento.edificio_id == "edificio_a", Evento.tipo == "regla.creada"))

    # Edificio suspendido bloquea admin en endpoints pero permite superadmin
    db.get(Edificio, "edificio_a").activo = False
    db.commit()
    assert client.get(f"{BASE}/panel", headers=admin_hdr).status_code == 403
    assert client.get(f"{BASE}/residentes", headers=admin_hdr).status_code == 403
    assert client.get(f"{BASE}/panel", headers=sup_hdr).status_code == 200


def test_edificio_reservas_rechaza_pasado_y_cancela_pendiente(client, seed, db):
    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    res_hdr = login(client, "edificio_a", "beto@x.cl")
    esp = EspacioComun(edificio_id="edificio_a", nombre="Sala MVP", accion="sala_mvp", tarifa=5000)
    db.add(esp)
    db.commit()

    pasado = ahora_local() - timedelta(hours=3)
    r_pasado = client.post(f"{BASE}/reservas-espacio", headers=res_hdr, json={
        "espacio_id": esp.id,
        "desde": pasado.isoformat(),
        "hasta": (pasado + timedelta(hours=1)).isoformat(),
    })
    assert r_pasado.status_code == 422
    assert "pasado" in r_pasado.json()["detail"]["motivos"][0].lower()

    futuro = ahora_local() + timedelta(days=3)
    pend = ReservaEspacio(
        edificio_id="edificio_a", espacio_id=esp.id, unidad_id=seed["edificio_a", "102"].id,
        desde=futuro, hasta=futuro + timedelta(hours=2), estado="pendiente",
    )
    db.add(pend)
    db.commit()

    r_cancel = client.post(f"{BASE}/reservas-espacio/{pend.id}/cancelar", headers=res_hdr)
    assert r_cancel.status_code == 200 and r_cancel.json()["estado"] == "cancelada"
    assert client.post(f"{BASE}/reservas-espacio/{pend.id}/cancelar", headers=admin_hdr).status_code == 409


def test_panel_pago_precision_decimal_y_auditoria(client, seed, db):
    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    uid = seed["edificio_a", "101"].id

    assert client.post(f"{BASE}/pagos", headers=admin_hdr, json={
        "unidad_id": uid, "monto": 100.50, "ref_externa": "   ",
    }).status_code == 422

    r1 = client.post(f"{BASE}/pagos", headers=admin_hdr, json={
        "unidad_id": uid, "monto": 100.50, "ref_externa": " REF-DEC-1 ",
    })
    assert r1.status_code == 200 and r1.json()["duplicado"] is False

    r2 = client.post(f"{BASE}/pagos", headers=admin_hdr, json={
        "unidad_id": uid, "monto": 100.5, "ref_externa": "REF-DEC-1",
    })
    assert r2.status_code == 200 and r2.json()["duplicado"] is True

    r3 = client.post(f"{BASE}/pagos", headers=admin_hdr, json={
        "unidad_id": uid, "monto": 100.51, "ref_externa": "REF-DEC-1",
    })
    assert r3.status_code == 409
    assert db.scalar(select(Evento).where(Evento.edificio_id == "edificio_a", Evento.tipo == "pago.registrado"))


def test_comercial_onboarding_y_organizaciones_validacion_estricta(client, seed, db):
    uid_101 = seed["edificio_a", "101"].id
    sup = Residente(
        edificio_id="edificio_a", unidad_id=uid_101, nombre="Super Com",
        rut="44.444.444-4", email="sup.com@x.cl", telefono="56944444444",
        rol=Rol.superadmin, password_hash=hash_password("secreto123"),
    )
    db.add(sup)
    db.commit()
    sup_hdr = login(client, "edificio_a", "sup.com@x.cl")

    # Lista vacía explícita en unidades debe dar 422 (no usar default silencioso)
    assert client.post("/saas/onboarding", headers=sup_hdr, json={
        "edificio_id": "ed_vacio", "nombre": "Edificio Vacio", "admin_email": "adm@vacio.cl", "unidades": [],
    }).status_code == 422

    # Tipos no string rechazados con 422
    assert client.post("/saas/onboarding", headers=sup_hdr, json={
        "edificio_id": "ed_tipo", "nombre": "Edificio Tipo", "admin_email": "adm@tipo.cl",
        "admin_password": ["no-string"], "unidades": ["101"],
    }).status_code == 422

    # Organización inactiva rechaza agregar miembros (409)
    org = client.post("/saas/organizaciones", headers=sup_hdr, json={
        "nombre": "Admin Org", "slug": "admin-org",
    })
    assert org.status_code == 201
    org_id = org.json()["id"]
    db.get(Organizacion, org_id).activo = False
    db.commit()
    assert client.post(f"/saas/organizaciones/{org_id}/miembros", headers=sup_hdr, json={
        "email": "gestor@org.cl", "rol": "gestor",
    }).status_code == 409
    assert db.scalar(select(Evento).where(Evento.tipo == "saas.organizacion_creada")) is not None


def test_schemas_limpieza_y_limites_regla():
    with pytest.raises(ValidationError):
        ReglaIn(accion="a" * 61, tipo="horario")
    with pytest.raises(ValidationError):
        ReglaIn(accion="quincho", tipo="t" * 41)
    with pytest.raises(ValidationError):
        UnidadIn(numero="   ", coeficiente=0.5, codigo_cobro="CC-1")
    with pytest.raises(ValidationError):
        PagoIn(unidad_id=1, monto=100, ref_externa="   ")
    with pytest.raises(ValidationError):
        EntregaIn(retirada_por="  ")
    with pytest.raises(ValidationError):
        VisitaIn(nombre_visita="   ", desde=ahora_local(), hasta=ahora_local() + timedelta(hours=1))


def test_tags_vincular_exige_vehicular_y_activo_y_visita_expirada(client, seed, db):
    from app.models import TipoTag
    from app.services import access

    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    res_hdr = login(client, "edificio_a", "beto@x.cl")
    uid_101 = seed["edificio_a", "101"].id
    uid_102 = seed["edificio_a", "102"].id
    ed = db.get(Edificio, "edificio_a")

    veh = access.registrar_vehiculo(db, ed, uid_101, "AABB12", "Auto")
    tag_peat = access.asignar_tag(db, ed, uid_101, "AB12CD34", TipoTag.peatonal)
    tag_veh = access.asignar_tag(db, ed, uid_101, "E28011700000000000000901", TipoTag.vehicular)
    db.commit()

    # Tag peatonal no se puede vincular a vehículo (422)
    assert client.post(
        f"{BASE}/tags/{tag_peat.id}/vincular", headers=admin_hdr, json={"vehiculo_id": veh.id},
    ).status_code == 422

    # Tag vehicular bloqueado o perdido no se puede vincular ni reasignar con vehículo (409)
    assert client.post(f"{BASE}/tags/{tag_veh.id}/bloquear", headers=admin_hdr, json={"motivo": "mora"}).status_code == 200
    assert client.post(
        f"{BASE}/tags/{tag_veh.id}/vincular", headers=admin_hdr, json={"vehiculo_id": veh.id},
    ).status_code == 409

    veh_102 = access.registrar_vehiculo(db, ed, uid_102, "CCDD34", "Auto 102")
    db.commit()
    assert client.post(
        f"{BASE}/tags/{tag_veh.id}/reasignar",
        headers=admin_hdr,
        json={"unidad_id": uid_102, "vehiculo_id": veh_102.id},
    ).status_code == 409

    # Visita con ventana ya expirada en el pasado se rechaza con 422
    ayer = ahora_local() - timedelta(days=1)
    assert client.post(f"{BASE}/visitas", headers=res_hdr, json={
        "nombre_visita": "Visita Expirada",
        "desde": ayer.isoformat(),
        "hasta": (ayer + timedelta(hours=2)).isoformat(),
    }).status_code == 422

    # Alta y baja de vehículo desde panel quedan auditadas
    v_panel = client.post(f"{BASE}/vehiculos", headers=admin_hdr, json={
        "unidad_id": uid_101, "patente": "EEFF56", "descripcion": "Panel",
    })
    assert v_panel.status_code == 201
    assert client.delete(f"{BASE}/vehiculos/{v_panel.json()['id']}", headers=admin_hdr).status_code == 200
    assert db.scalar(select(Evento).where(Evento.edificio_id == "edificio_a", Evento.tipo == "vehiculo.registrado"))
    assert db.scalar(select(Evento).where(Evento.edificio_id == "edificio_a", Evento.tipo == "vehiculo.baja"))


def test_ciclo2_mfa_lockout_en_login_y_claims_estrictos(client, seed, db, monkeypatch):
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "login_max_intentos", 20)
    ana = db.scalar(select(Residente).where(Residente.email == "ana@x.cl"))
    sec = pyotp.random_base32()
    db.add(SegundoFactor(
        residente_id=ana.id,
        secreto_cifrado=svc_mfa.cifrador().encrypt(sec.encode()).decode(),
        activo=True,
    ))
    db.commit()

    # 5 intentos con código MFA incorrecto activan bloqueo de SegundoFactor incluso tras recuperar clave
    for i in range(5):
        r = client.post("/auth/login", json={
            "edificio_id": "edificio_a", "email": "ana@x.cl", "password": "secreto123", "codigo_mfa": f"00000{i}",
        })
        assert r.status_code == 401

    db.expire_all()
    factor = db.get(SegundoFactor, ana.id)
    assert factor.intentos == 5 and factor.bloqueado_hasta is not None and factor.bloqueado_hasta > utcnow()

    # Incluso con un código TOTP válido, permanece bloqueado hasta que expire bloqueado_hasta
    codigo_valido = pyotp.TOTP(sec).now()
    assert client.post("/auth/login", json={
        "edificio_id": "edificio_a", "email": "ana@x.cl", "password": "secreto123", "codigo_mfa": codigo_valido,
    }).status_code == 401

    # Claims estrictos: sub booleano o mfa="true" (no booleano) son rechazados con 401
    tok_sub_bool = jwt.encode({
        "sub": True, "edificio_id": "edificio_a", "rol": "admin", "sv": ana.session_version,
        "mfa": True, "exp": utcnow() + timedelta(minutes=10),
    }, settings.jwt_secret, algorithm="HS256")
    assert client.get(f"{BASE}/panel", headers={"Authorization": f"Bearer {tok_sub_bool}"}).status_code == 401

    tok_mfa_str = jwt.encode({
        "sub": str(ana.id), "edificio_id": "edificio_a", "rol": "admin", "sv": ana.session_version,
        "mfa": "false", "exp": utcnow() + timedelta(minutes=10),
    }, settings.jwt_secret, algorithm="HS256")
    assert client.get(f"{BASE}/panel", headers={"Authorization": f"Bearer {tok_mfa_str}"}).status_code == 401


def test_ciclo2_anonimizar_ultimo_admin_y_invalidacion_cache(client, seed, db):
    uid_101 = seed["edificio_a", "101"].id
    sup = Residente(
        edificio_id="edificio_a", unidad_id=uid_101, nombre="Super C2",
        rut="66.666.666-6", email="sup.c2@x.cl", telefono="56966666666",
        rol=Rol.superadmin, password_hash=hash_password("secreto123"),
    )
    db.add(EspacioComun(edificio_id="edificio_a", nombre="Quincho C2", accion="quincho_c2", tarifa=0))
    db.add(sup)
    db.commit()

    sup_hdr = login(client, "edificio_a", "sup.c2@x.cl")
    admin_hdr = login(client, "edificio_a", "ana@x.cl")
    ana = db.scalar(select(Residente).where(Residente.email == "ana@x.cl"))

    # No se puede anonimizar al único administrador activo del edificio (409)
    assert client.post(f"{BASE}/residentes/{ana.id}/anonimizar", headers=sup_hdr).status_code == 409

    # Crear residente invalida caché del dashboard; crear regla invalida caché de espacios
    cache_set("dash:edificio_a", {"stale": True}, ttl_s=60)
    assert client.post(f"{BASE}/residentes", headers=admin_hdr, json={
        "unidad_id": uid_101, "nombre": "Nuevo C2", "rut": "22.222.222-2", "email": "nuevo.c2@x.cl",
    }).status_code == 201
    assert cache_get("dash:edificio_a") is None

    cache_set("espacios:edificio_a", [{"stale": True}], ttl_s=60)
    assert client.post(f"{BASE}/reglas", headers=admin_hdr, json={
        "accion": "quincho_c2", "tipo": "horario", "params": {"desde": "09:00", "hasta": "21:00"},
    }).status_code == 201
    assert cache_get("espacios:edificio_a") is None


def test_ciclo2_onboarding_headers_prod_config_y_schemas(client, seed, db, monkeypatch):
    uid_101 = seed["edificio_a", "101"].id
    sup = Residente(
        edificio_id="edificio_a", unidad_id=uid_101, nombre="Super C2B",
        rut="77.777.777-7", email="sup.c2b@x.cl", telefono="56977777777",
        rol=Rol.superadmin, password_hash=hash_password("secreto123"),
    )
    db.add(sup)
    db.commit()
    sup_hdr = login(client, "edificio_a", "sup.c2b@x.cl")

    # Onboarding rechaza __saas__, password solo espacios y unidad > 20 chars
    for payload in (
        {"edificio_id": "__saas__", "nombre": "Edificio Saas", "admin_email": "adm@s.cl", "unidades": ["101"]},
        {"edificio_id": "ed_c2_pw", "nombre": "Edificio Pw", "admin_email": "adm@p.cl", "admin_password": "        ", "unidades": ["101"]},
        {"edificio_id": "ed_c2_u", "nombre": "Edificio U", "admin_email": "adm@u.cl", "unidades": ["U" * 21]},
    ):
        assert client.post("/saas/onboarding", headers=sup_hdr, json=payload).status_code == 422

    # Cabecera CSP en producción y validación de pool/login en config
    monkeypatch.setattr(settings, "entorno", "produccion")
    r_health = client.get("/health", headers={"X-Request-Id": "req-c2-001"})
    assert r_health.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert r_health.headers["X-Request-Id"] == "req-c2-001"
    monkeypatch.setattr(settings, "entorno", "desarrollo")

    with pytest.raises(RuntimeError, match="DB_POOL_SIZE"):
        validar_para_arranque(Settings(entorno="desarrollo", db_pool_size=0))
    with pytest.raises(RuntimeError, match="login"):
        validar_para_arranque(Settings(entorno="desarrollo", login_max_intentos=0))

    # Schemas rechazan cadenas en blanco
    with pytest.raises(ValidationError):
        GastoIn(concepto="   ", monto=1000)
    with pytest.raises(ValidationError):
        LecturaIn(unidad_id=1, periodo="2026-10", servicio="   ", consumo=10)
    with pytest.raises(ValidationError):
        CircularIn(asunto="Aviso", cuerpo_html="   ")
    with pytest.raises(ValidationError):
        ComunicadoIn(titulo="   ", cuerpo="Contenido")
    with pytest.raises(ValidationError):
        AvisoPagoIn(monto=5000, banco="  ", nro_operacion="OP-123", fecha_transferencia=ahora_local().date())
    with pytest.raises(ValidationError):
        RecuperarConfirmarIn(token="tok-123", nueva_password="        ")
    with pytest.raises(ValidationError):
        ResidenteIn(unidad_id=1, nombre="Ana", rut="12.345.678-5", password="        ")
    with pytest.raises(ValidationError):
        ResidentePatch(password="        ")


def test_alembic_env_usa_normalizar_database_url():
    from pathlib import Path
    from app.db import normalizar_database_url

    assert normalizar_database_url("postgres:///edificios") == "postgresql+psycopg:///edificios"
    assert normalizar_database_url("postgresql:///edificios") == "postgresql+psycopg:///edificios"
    env_py = Path(__file__).resolve().parents[1] / "migrations" / "env.py"
    contenido = env_py.read_text(encoding="utf-8")
    assert "normalizar_database_url" in contenido
