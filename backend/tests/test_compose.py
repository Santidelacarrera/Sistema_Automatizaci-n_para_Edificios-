"""Propiedades de docker-compose.yml para base externa (Supabase) y base local opcional."""
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]


def _compose():
    return yaml.safe_load((RAIZ / "docker-compose.yml").read_text(encoding="utf-8"))


def test_la_base_local_es_opcional_con_perfil():
    db = _compose()["services"]["db"]
    assert db["profiles"] == ["db-local"]


def test_api_worker_y_beat_no_dependen_de_la_base_local():
    servicios = _compose()["services"]
    for nombre in ("api", "worker", "beat"):
        dependencias = servicios[nombre].get("depends_on", [])
        assert "db" not in dependencias, nombre


def test_api_y_worker_usan_database_url_del_env():
    servicios = _compose()["services"]
    for nombre in ("api", "worker", "beat"):
        url = servicios[nombre]["environment"]["DATABASE_URL"]
        assert url.startswith("${DATABASE_URL:-"), nombre
        assert servicios[nombre]["env_file"] == ".env"


def test_ningun_servicio_tiene_secretos_escritos_a_mano():
    import re
    texto = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
    # tras "edificios:" sólo puede venir una variable de .env, nunca una clave escrita a mano
    assert not re.search(r"edificios:(?!\$\{)[^\s@}]+@", texto)


def test_produccion_por_defecto_en_servicios_de_python():
    servicios = _compose()["services"]
    for nombre in ("api", "worker", "beat"):
        assert servicios[nombre]["environment"]["ENTORNO"] == "${ENTORNO:-produccion}", nombre


def test_los_servicios_rotan_sus_logs():
    servicios = _compose()["services"]
    for nombre in ("redis", "api", "panel", "proxy", "worker", "beat"):
        assert servicios[nombre]["logging"]["options"]["max-size"], nombre


def test_docs_interactivas_solo_fuera_de_produccion():
    texto = (RAIZ / "Caddyfile").read_text(encoding="utf-8")
    assert "/docs" not in texto and "/openapi.json" not in texto


def test_caddyfile_enruta_saas_y_ws():
    texto = (RAIZ / "Caddyfile").read_text(encoding="utf-8")
    assert "/saas/*" in texto
    assert "/ws/*" in texto
    assert "/health" in texto
    assert "/docs" not in texto and "/openapi.json" not in texto and "/metrics" not in texto


def test_contenedores_endurecidos():
    servicios = _compose()["services"]
    for nombre in ("redis", "api", "panel", "proxy", "worker", "beat"):
        s = servicios[nombre]
        assert "no-new-privileges:true" in s.get("security_opt", []), nombre
        assert "ALL" in s.get("cap_drop", []), nombre
        assert s.get("pids_limit"), nombre
    assert "NET_BIND_SERVICE" in servicios["proxy"].get("cap_add", [])
    assert servicios["redis"].get("user") == "redis"
    assert servicios["worker"].get("healthcheck") and servicios["beat"].get("healthcheck")


def test_servicio_lpr_opcional_y_endurecido():
    lpr = _compose()["services"]["lpr"]
    assert lpr["profiles"] == ["lpr"]
    assert "LPR_BACKEND_URL" in lpr["environment"]
    assert lpr["environment"].get("ENTORNO") == "${ENTORNO:-produccion}"
    assert "no-new-privileges:true" in lpr.get("security_opt", [])
    assert "ALL" in lpr.get("cap_drop", [])
    assert lpr.get("pids_limit")
    assert lpr.get("healthcheck")


def test_caddyfile_cabeceras_y_tamano_maximo_y_dockerfile_healthcheck():
    caddy = (RAIZ / "Caddyfile").read_text(encoding="utf-8")
    assert "max_size 22MB" in caddy
    assert 'X-Content-Type-Options "nosniff"' in caddy
    assert 'Referrer-Policy "no-referrer"' in caddy
    df = (RAIZ / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "HEALTHCHECK" in df and "/health" in df
