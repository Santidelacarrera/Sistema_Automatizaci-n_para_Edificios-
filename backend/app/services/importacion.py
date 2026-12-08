"""Importación masiva idempotente de departamentos y residentes desde CSV."""
import csv
import io
import math
import re
from dataclasses import dataclass, field

from sqlalchemy import select

from .. import validacion
from ..models import Residente, Rol, Unidad

RE_CODIGO = re.compile(r"^CC-[A-Z0-9]+-[A-Z0-9]+$")
CAMPOS_UNIDAD = ("coeficiente", "estacionamientos", "codigo_cobro")
MAX_FILAS = 5000


@dataclass
class Reporte:
    unidades_creadas: int = 0
    unidades_actualizadas: int = 0
    residentes_creados: int = 0
    residentes_actualizados: int = 0
    sin_cambios: int = 0
    errores: list[tuple[int, str]] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def _normalizar_cabeceras(fila: dict) -> dict:
    return {(k or "").strip().lower(): (v.strip() if isinstance(v, str) else "") for k, v in fila.items() if k is not None}


def _detectar_separador(texto: str) -> str:
    primera = texto.splitlines()[0] if texto.strip() else ""
    return ";" if primera.count(";") > primera.count(",") else ","


def leer_filas(texto: str) -> tuple[list[tuple[int, dict]], list[tuple[int, str]]]:
    """Devuelve ([(linea, fila)], errores_de_cabecera). Sin cabecera 'numero' no hay nada que importar."""
    texto = texto.lstrip("\ufeff")
    lector = csv.DictReader(io.StringIO(texto), delimiter=_detectar_separador(texto))
    if not lector.fieldnames or "numero" not in [c.strip().lower() for c in lector.fieldnames]:
        return [], [(1, "La cabecera debe incluir la columna 'numero'")]
    filas, errores = [], []
    for f in lector:
        if None in f:
            extras = [x for x in (f.get(None) or []) if isinstance(x, str) and x.strip()]
            if extras:
                errores.append((lector.line_num, "La fila tiene columnas extra fuera de la cabecera"))
                continue
        norm = _normalizar_cabeceras(f)
        if any(norm.values()):
            filas.append((lector.line_num, norm))
    return filas, errores


def _unidad_fila(fila: dict, eid: str, linea: int, rep: Reporte) -> dict | None:
    """Valida los datos de departamento de una fila. None si la fila no define departamento o si tiene errores."""
    if not any(fila.get(c) for c in CAMPOS_UNIDAD):
        return None
    datos = {"numero": fila["numero"][:20]}
    try:
        coef = fila.get("coeficiente", "").replace(",", ".")
        datos["coeficiente"] = float(coef) if coef else None
        if datos["coeficiente"] is not None and (not math.isfinite(datos["coeficiente"]) or not 0 < datos["coeficiente"] <= 1):
            raise ValueError
    except ValueError:
        rep.errores.append((linea, f"coeficiente inválido '{fila.get('coeficiente')}' (decimal entre 0 y 1)"))
        return None
    try:
        est = fila.get("estacionamientos", "")
        datos["estacionamientos"] = int(est) if est else None  # None = no tocar el valor existente
        if datos["estacionamientos"] is not None and datos["estacionamientos"] < 0:
            raise ValueError
    except ValueError:
        rep.errores.append((linea, f"estacionamientos inválido '{fila.get('estacionamientos')}' (entero >= 0)"))
        return None
    codigo = fila.get("codigo_cobro", "").upper()
    if codigo and not RE_CODIGO.match(codigo):
        rep.errores.append((linea, f"codigo_cobro '{codigo}' debe tener la forma CC-XXXX-NNN"))
        return None
    datos["codigo_cobro"] = codigo or None
    return datos


def _residente_fila(fila: dict, linea: int, rep: Reporte) -> dict | None:
    """Valida los datos de residente. None si la fila no trae residente o si tiene errores."""
    if not (fila.get("nombre") or fila.get("rut")):
        return None
    if not fila.get("nombre"):
        rep.errores.append((linea, "residente sin nombre"))
        return None
    if not validacion.rut_valido(fila.get("rut", "")):
        rep.errores.append((linea, f"RUT inválido '{fila.get('rut', '')}' (revisa el dígito verificador)"))
        return None
    if fila.get("email") and not validacion.email_valido(fila["email"]):
        rep.errores.append((linea, f"email inválido '{fila['email']}'"))
        return None
    if fila.get("telefono") and not validacion.telefono_valido(fila["telefono"]):
        rep.errores.append((linea, f"teléfono inválido '{fila['telefono']}' (8 a 15 dígitos)"))
        return None
    return {"nombre": fila["nombre"][:120], "rut": validacion.rut_normalizar(fila["rut"]),
            "email": fila.get("email", "")[:160], "telefono": validacion.telefono_normalizar(fila.get("telefono", "")),
            "depto": (fila.get("depto") or fila.get("numero", ""))[:20]}


def importar(db, edificio_id: str, texto: str, dry_run: bool = False, commit: bool = True) -> Reporte:
    """Importa departamentos y residentes desde texto CSV. Devuelve un Reporte detallado."""
    rep = Reporte()
    filas, err_cab = leer_filas(texto)
    rep.errores.extend(err_cab)
    if err_cab:
        return rep
    if len(filas) > MAX_FILAS:
        rep.errores.append((1, f"El archivo supera el máximo de {MAX_FILAS} filas"))
        return rep

    # Pasada 1: departamentos.
    unidades_db = {u.numero: u for u in db.scalars(select(Unidad).where(Unidad.edificio_id == edificio_id))}
    codigos_archivo, definidos = {}, set()
    for linea, fila in filas:
        if not fila.get("numero"):
            if any(fila.get(c) for c in CAMPOS_UNIDAD):
                rep.errores.append((linea, "fila con datos de departamento pero sin 'numero'"))
            continue  # fila sólo de residente: se resuelve en la pasada 2 con 'depto'
        datos = _unidad_fila(fila, edificio_id, linea, rep)
        if datos is None:  # fila sin datos de departamento, o con errores ya reportados
            continue
        numero = datos["numero"]
        if numero in definidos:
            rep.errores.append((linea, f"departamento {numero} definido más de una vez en el archivo"))
            continue
        existente = unidades_db.get(numero)
        if existente is None and (datos["coeficiente"] is None or not datos["codigo_cobro"]):
            rep.errores.append((linea, f"departamento nuevo {numero}: requiere coeficiente y codigo_cobro"))
            continue
        codigo = datos["codigo_cobro"]
        if codigo:
            if codigos_archivo.get(codigo, numero) != numero:
                rep.errores.append((linea, f"codigo_cobro {codigo} repetido en el archivo"))
                continue
            dueno = db.scalar(select(Unidad).where(Unidad.codigo_cobro == codigo))  # es global en la base
            if dueno and not (dueno.edificio_id == edificio_id and dueno.numero == numero):
                rep.errores.append((linea, f"codigo_cobro {codigo} ya lo usa otro departamento"))
                continue
            codigos_archivo[codigo] = numero
        definidos.add(numero)
        if existente is None:
            u = Unidad(edificio_id=edificio_id, numero=numero, coeficiente=datos["coeficiente"],
                       estacionamientos=datos["estacionamientos"] or 0, codigo_cobro=codigo)
            db.add(u)
            db.flush()
            unidades_db[numero] = u
            rep.unidades_creadas += 1
            continue
        cambios = False
        if datos["coeficiente"] is not None and abs(float(existente.coeficiente) - datos["coeficiente"]) > 1e-9:
            existente.coeficiente, cambios = datos["coeficiente"], True
        if datos["estacionamientos"] is not None and existente.estacionamientos != datos["estacionamientos"]:
            existente.estacionamientos, cambios = datos["estacionamientos"], True
        if codigo and existente.codigo_cobro != codigo:
            existente.codigo_cobro, cambios = codigo, True
        if cambios:
            rep.unidades_actualizadas += 1
        else:
            rep.sin_cambios += 1

    # Pasada 2: residentes (identificados por RUT dentro del edificio).
    residentes_db = {validacion.rut_normalizar(r.rut): r for r in
                     db.scalars(select(Residente).where(Residente.edificio_id == edificio_id))}
    emails_activos = {r.email.strip().lower(): rut for rut, r in residentes_db.items()
                      if r.activo and r.email and r.email.strip()}
    for linea, fila in filas:
        datos = _residente_fila(fila, linea, rep)
        if datos is None:
            continue
        if not datos["depto"]:
            rep.errores.append((linea, "residente sin departamento: usa las columnas 'depto' o 'numero'"))
            continue
        unidad = unidades_db.get(datos["depto"])
        if unidad is None:
            rep.errores.append((linea, f"departamento '{datos['depto']}' no existe en el edificio"))
            continue
        existente = residentes_db.get(datos["rut"])
        if existente is not None and existente.rol in (Rol.admin, Rol.superadmin):
            rep.errores.append((linea, "no se puede modificar una cuenta privilegiada desde CSV"))
            continue
        mail_low = datos["email"].strip().lower()
        if mail_low and mail_low in emails_activos and emails_activos[mail_low] != datos["rut"]:
            rep.errores.append((linea, f"correo '{datos['email']}' ya está registrado en este edificio"))
            continue
        if existente is None:
            r = Residente(edificio_id=edificio_id, unidad_id=unidad.id, nombre=datos["nombre"], rut=datos["rut"],
                          email=datos["email"], telefono=datos["telefono"], rol=Rol.residente)
            db.add(r)
            db.flush()
            residentes_db[datos["rut"]] = r
            if mail_low:
                emails_activos[mail_low] = datos["rut"]
            rep.residentes_creados += 1
            continue
        old_mail = (existente.email or "").strip().lower()
        cambios = False
        for campo, valor in (("nombre", datos["nombre"]), ("email", datos["email"]),
                             ("telefono", datos["telefono"]), ("unidad_id", unidad.id)):
            if getattr(existente, campo) != valor:
                setattr(existente, campo, valor)
                cambios = True
        if existente.activo:
            if old_mail and old_mail != mail_low and emails_activos.get(old_mail) == datos["rut"]:
                emails_activos.pop(old_mail, None)
            if mail_low:
                emails_activos[mail_low] = datos["rut"]
        if cambios:
            rep.residentes_actualizados += 1
        else:
            rep.sin_cambios += 1

    coef_total = sum(float(u.coeficiente) for u in unidades_db.values())
    if unidades_db and abs(coef_total - 1) > 0.001:
        rep.avisos.append(f"Los coeficientes del edificio suman {coef_total:.6f}, no 1")
    if dry_run:
        db.rollback()
    elif commit:
        db.commit()
    return rep


def plantilla_csv(edificio_id: str) -> str:
    """Genera una plantilla CSV con BOM UTF-8 lista para abrir y guardar desde Excel."""
    pref = re.sub(r"[^A-Z0-9]", "", edificio_id.upper())[:8] or "EDIF"
    return (
        "\ufeff"
        "numero;coeficiente;estacionamientos;codigo_cobro;nombre;rut;email;telefono;depto\n"
        f"101;0,5000;1;CC-{pref}-101;Ana Pérez;12.345.678-5;ana.perez@ejemplo.cl;+56912345678;\n"
        f"102;0,5000;1;CC-{pref}-102;Carlos Soto;11.111.111-1;carlos.soto@ejemplo.cl;+56987654321;\n"
    )
