"""Pruebas API e integración para plantilla y carga masiva CSV de nómina."""
from datetime import timedelta

from app.commercial_models import ClienteSaaS, PlanComercial, Suscripcion
from app.config import hoy_local
from app.models import Evento, Residente, Rol, Unidad
from app.security import hash_password
from app.services import importacion
from conftest import login


def test_plantilla_csv_y_rbac(client, db, seed):
    conserje = Residente(
        edificio_id="edificio_a",
        unidad_id=seed["edificio_a", "103"].id,
        nombre="Conserje Uno",
        rut="33.333.333-3",
        email="conserje@x.cl",
        rol=Rol.conserje,
        password_hash=hash_password("secreto123"),
    )
    db.add(conserje)
    db.commit()

    hdr_res = login(client, "edificio_a", "beto@x.cl")
    hdr_con = login(client, "edificio_a", "conserje@x.cl")
    hdr_adm = login(client, "edificio_a", "ana@x.cl")

    for hdr in (hdr_res, hdr_con):
        assert client.get("/edificios/edificio_a/nomina/plantilla.csv", headers=hdr).status_code == 403
        r_imp = client.post(
            "/edificios/edificio_a/nomina/importar",
            headers=hdr,
            files={"archivo": ("nomina.csv", b"numero,coeficiente\n201,0.1\n", "text/csv")},
            data={"dry_run": "true"},
        )
        assert r_imp.status_code == 403

    r_tpl = client.get("/edificios/edificio_a/nomina/plantilla.csv", headers=hdr_adm)
    assert r_tpl.status_code == 200
    assert "text/csv" in r_tpl.headers["content-type"]
    assert r_tpl.headers.get("x-content-type-options") == "nosniff"
    texto = r_tpl.content.decode("utf-8-sig")
    assert "numero;coeficiente;estacionamientos;codigo_cobro" in texto
    filas, errs = importacion.leer_filas(r_tpl.content.decode("utf-8"))
    assert errs == [] and len(filas) == 2


def test_importar_nomina_simulacion_persistencia_cp1252_e_idempotencia(client, db, seed):
    hdr_adm = login(client, "edificio_a", "ana@x.cl")

    # Archivo vacío -> 422
    r_vacio = client.post(
        "/edificios/edificio_a/nomina/importar",
        headers=hdr_adm,
        files={"archivo": ("vacio.csv", b"", "text/csv")},
        data={"dry_run": "true"},
    )
    assert r_vacio.status_code == 422

    csv_cp1252 = (
        "numero;coeficiente;estacionamientos;codigo_cobro;nombre;rut;email;telefono;depto\n"
        "201;0,15;1;CC-A-201;María Núñez;22.222.222-2;maria@x.cl;+56955556666;\n"
    ).encode("cp1252")

    # Simulación (dry_run=true): no persiste
    r_sim = client.post(
        "/edificios/edificio_a/nomina/importar",
        headers=hdr_adm,
        files={"archivo": ("nomina.csv", csv_cp1252, "text/csv")},
        data={"dry_run": "true"},
    )
    assert r_sim.status_code == 200, r_sim.text
    sim = r_sim.json()
    assert sim["dry_run"] is True
    assert sim["unidades_creadas"] == 1 and sim["residentes_creados"] == 1
    assert db.query(Unidad).filter_by(edificio_id="edificio_a", numero="201").count() == 0

    # Importación real (dry_run=false)
    r_real = client.post(
        "/edificios/edificio_a/nomina/importar",
        headers=hdr_adm,
        files={"archivo": ("nomina.csv", csv_cp1252, "text/csv")},
        data={"dry_run": "false"},
    )
    assert r_real.status_code == 200, r_real.text
    real = r_real.json()
    assert real["dry_run"] is False
    assert real["unidades_creadas"] == 1 and real["residentes_creados"] == 1
    maria = db.query(Residente).filter_by(edificio_id="edificio_a", email="maria@x.cl").one()
    assert maria.nombre == "María Núñez"
    assert db.query(Evento).filter_by(edificio_id="edificio_a", tipo="nomina.importada").count() == 1

    # Re-importación idempotente
    r_idem = client.post(
        "/edificios/edificio_a/nomina/importar",
        headers=hdr_adm,
        files={"archivo": ("nomina.csv", csv_cp1252, "text/csv")},
        data={"dry_run": "false"},
    )
    assert r_idem.status_code == 200
    idem = r_idem.json()
    assert idem["unidades_creadas"] == 0 and idem["residentes_creados"] == 0 and idem["sin_cambios"] == 2


def test_importar_nomina_protege_admin_emails_activos_y_cupos_saas(client, db, seed):
    hdr_adm = login(client, "edificio_a", "ana@x.cl")

    csv_mix = (
        "numero,coeficiente,estacionamientos,codigo_cobro,nombre,rut,email,telefono,depto\n"
        "202,0.1,1,CC-A-202,Intento Admin,12.345.678-5,otro@x.cl,,\n"
        "203,0.1,1,CC-A-203,Correo Duplicado,44.444.444-4,beto@x.cl,,\n"
        "204,0.1,1,CC-A-204,Sofía Válida,55.555.555-5,sofia@x.cl,,\n"
    ).encode("utf-8")

    r = client.post(
        "/edificios/edificio_a/nomina/importar",
        headers=hdr_adm,
        files={"archivo": ("mix.csv", csv_mix, "text/csv")},
        data={"dry_run": "false"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unidades_creadas"] == 3
    assert body["residentes_creados"] == 1
    assert len(body["errores"]) == 2
    assert any("privilegiada" in e["detalle"] for e in body["errores"])
    assert any("ya está registrado" in e["detalle"] for e in body["errores"])
    assert db.get(Residente, db.query(Residente).filter_by(email="ana@x.cl").one().id).nombre == "Ana Pérez"

    # Cuota SaaS excedida -> 409 y rollback completo
    cli = ClienteSaaS(nombre="Comunidad A", rut="76.111.222-3", contacto="admin@x.cl")
    plan = PlanComercial(nombre="Plan Chico", precio_mensual=50000, max_unidades=6, max_residentes=10, max_dispositivos=2)
    db.add_all([cli, plan])
    db.flush()
    db.add(Suscripcion(
        edificio_id="edificio_a",
        cliente_id=cli.id,
        plan_id=plan.id,
        estado="activa",
        vigente_hasta=hoy_local() + timedelta(days=30),
    ))
    db.commit()

    csv_cupo = (
        "numero,coeficiente,estacionamientos,codigo_cobro,nombre,rut,email,telefono,depto\n"
        "205,0.1,0,CC-A-205,Pedro Tope,66.666.666-6,pedro@x.cl,,\n"
    ).encode("utf-8")
    r_cupo = client.post(
        "/edificios/edificio_a/nomina/importar",
        headers=hdr_adm,
        files={"archivo": ("cupo.csv", csv_cupo, "text/csv")},
        data={"dry_run": "false"},
    )
    assert r_cupo.status_code == 409
    assert db.query(Unidad).filter_by(edificio_id="edificio_a", numero="205").count() == 0
