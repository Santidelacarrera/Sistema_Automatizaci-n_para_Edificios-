"""Conciliación bancaria automática: match por RUT o código de cobro (regex)."""
from collections import defaultdict
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal
import math

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import events
from ..models import AplicacionPago, AvisoPago, Cargo, Pago, Residente, Unidad
from .finance import deuda_unidad
from .transactions import bloquear_edificio

RE_CODIGO = re.compile(r"\bCC[-\s]([A-Z0-9]+)[-\s]([A-Z0-9]+)\b", re.I)
RE_RUT = re.compile(r"\b(\d{1,2})\.?(\d{3})\.?(\d{3})-?([\dkK])\b")


def normalizar_rut(s: str) -> str:
    return re.sub(r"[.\-\s]", "", s).upper()


def leer_cartola(contenido: bytes | str) -> list[dict]:
    """CSV con columnas: fecha, descripcion, monto, id (opcional). Sólo abonos (>0)."""
    if isinstance(contenido, bytes):
        try:
            contenido = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            contenido = contenido.decode("cp1252")
    primera = next((ln for ln in contenido.splitlines() if ln.strip()), "")
    sep = ";" if (";" in primera and "," not in primera) else ","
    try:
        df = pd.read_csv(io.StringIO(contenido), dtype=str, sep=sep).rename(columns=lambda c: str(c).strip().lower())
    except (pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
        raise ValueError("Cartola CSV vacía o con formato inválido") from exc
    for col in ("fecha", "descripcion", "monto"):
        if col not in df.columns:
            raise ValueError(f"Cartola sin columna '{col}'")
    movs = []
    for i, r in df.iterrows():
        if pd.isna(r["monto"]):
            raise ValueError(f"Monto inválido en fila {i + 2}")
        raw_m = str(r["monto"]).strip().replace("$", "").replace(" ", "")
        try:
            if "," in raw_m:
                monto = float(raw_m.replace(".", "").replace(",", "."))
            elif re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", raw_m):
                monto = float(raw_m.replace(".", ""))
            else:
                monto = float(raw_m)
        except ValueError as exc:
            raise ValueError(f"Monto inválido en fila {i + 2}") from exc
        if not math.isfinite(monto) or monto > 999999999999:
            raise ValueError("Monto inválido")
        if monto <= 0:
            continue
        if pd.isna(r["fecha"]):
            raise ValueError(f"Fecha inválida en fila {i + 2}")
        try:
            ts = pd.to_datetime(r["fecha"], dayfirst=True)
            if pd.isna(ts):
                raise ValueError(f"Fecha inválida en fila {i + 2}")
            fecha_val = ts.date()
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Fecha inválida en fila {i + 2}") from exc
        desc = "" if pd.isna(r["descripcion"]) else str(r["descripcion"]).strip()
        raw_id = str(r.get("id") if "id" in df.columns and pd.notna(r.get("id")) else f"{r['fecha']}|{desc}|{monto}|{i}")
        if len(raw_id) > 80:
            raw_id = "h:" + hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:62]
        movs.append({"fecha": fecha_val,
                     "descripcion": desc, "monto": monto,
                     "id": raw_id})
    return movs


def _buscar_unidad(db: Session, edificio_id: str, texto: str) -> Unidad | None:
    for m in RE_CODIGO.finditer(texto):
        u = db.scalar(select(Unidad).where(Unidad.edificio_id == edificio_id,
                                           Unidad.codigo_cobro == re.sub(r"\s", "-", m.group(0)).upper()))
        if u:
            return u
    for m in RE_RUT.finditer(texto):
        rut = normalizar_rut(m.group(0))
        for r in db.scalars(select(Residente).where(Residente.edificio_id == edificio_id).order_by(Residente.activo.desc())):
            if normalizar_rut(r.rut) == rut:
                return r.unidad
    return None


def _distribuir(db, unidad_id, monto, pago=None):
    cargos = db.scalars(select(Cargo).where(Cargo.unidad_id == unidad_id, Cargo.saldo > 0)
                        .order_by(Cargo.periodo, Cargo.id).with_for_update()
                        .execution_options(populate_existing=True)).all()
    resto = Decimal(str(monto)).quantize(Decimal("0.01"))
    for c in cargos:
        if resto <= 0:
            break
        abono = min(Decimal(str(c.saldo)), resto)
        c.saldo = Decimal(str(c.saldo)) - abono
        resto -= abono
        if pago is not None:
            db.add(AplicacionPago(edificio_id=c.edificio_id, pago_id=pago.id, cargo_id=c.id, monto=abono))
    db.flush()
    return resto


def _aplicar(db: Session, unidad_id: int, monto: float, pago: Pago | None = None) -> float:
    """Abona exactamente y conserva el excedente. La transacción incluye pago, aplicaciones y crédito."""
    u = db.get(Unidad, unidad_id)
    bloquear_edificio(db, u.edificio_id)
    db.refresh(u)
    if pago is not None:
        db.flush()
    resto = _distribuir(db, unidad_id, monto, pago)
    u.saldo_favor = Decimal(str(u.saldo_favor)) + resto
    if pago is not None:
        pago.excedente = resto
    db.flush()
    return float(resto)


def aplicar_credito(db, edificio_id):
    """Al generar cargos consume anticipos, conservando el vínculo con cada pago original."""
    for u in db.scalars(select(Unidad).where(Unidad.edificio_id == edificio_id, Unidad.saldo_favor > 0)):
        for p in db.scalars(select(Pago).where(Pago.unidad_id == u.id, Pago.excedente > 0,
                                               Pago.revertido.is_(False), Pago.duplicado_de_id.is_(None)).order_by(Pago.id)):
            antes = Decimal(str(p.excedente))
            p.excedente = _distribuir(db, u.id, antes, p)
            u.saldo_favor = Decimal(str(u.saldo_favor)) - (antes - p.excedente)
        db.flush()


def op_en_texto(nro_operacion: str, texto: str) -> bool:
    """El número de operación aparece como token completo (no dentro de otro número)."""
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(nro_operacion)}(?![A-Za-z0-9])", texto, re.I))


def aviso_aprobado_para(db: Session, edificio_id: str, texto: str, monto: float) -> AvisoPago | None:
    """Aviso ya aprobado cuyo n.º de operación y monto coinciden con el movimiento de la cartola."""
    for a in db.scalars(select(AvisoPago).where(AvisoPago.edificio_id == edificio_id,
                                                AvisoPago.estado == "aprobado")):
        if abs(float(a.monto) - monto) < 0.005 and op_en_texto(a.nro_operacion, texto):
            return a
    return None


def pago_de_cartola_para(db: Session, edificio_id: str, unidad_id: int, nro_operacion: str,
                         monto: float) -> Pago | None:
    """Movimiento de cartola ya conciliado que corresponde a un aviso (se aprueba después de subir la cartola)."""
    for p in db.scalars(select(Pago).where(Pago.edificio_id == edificio_id, Pago.unidad_id == unidad_id,
                                           Pago.conciliado.is_(True), Pago.revertido.is_(False),
                                           Pago.duplicado_de_id.is_(None), ~Pago.ref_banco.like("aviso:%"))):
        if abs(float(p.monto) - monto) < 0.005 and op_en_texto(nro_operacion, p.referencia):
            return p
    return None


def pago_sin_match_para(db: Session, edificio_id: str, nro_operacion: str, monto: float) -> Pago | None:
    """Movimiento de cartola aún sin unidad asignada que coincide en monto y n.º de operación con un aviso."""
    for p in db.scalars(select(Pago).where(Pago.edificio_id == edificio_id, Pago.unidad_id.is_(None),
                                           Pago.conciliado.is_(False), Pago.revertido.is_(False),
                                           Pago.duplicado_de_id.is_(None)).with_for_update()):
        if abs(float(p.monto) - monto) < 0.005 and op_en_texto(nro_operacion, p.referencia):
            return p
    return None


def conciliar(db: Session, edificio_id: str, movimientos: list[dict]) -> dict:
    bloquear_edificio(db, edificio_id)
    res = {"conciliados": [], "sin_match": [], "duplicados": 0, "ya_abonados_por_aviso": 0}
    if not movimientos:
        return res

    raw_ids = [m["id"] for m in movimientos]
    ya_ref = set(db.scalars(select(Pago.ref_banco).where(
        Pago.edificio_id == edificio_id, Pago.ref_banco.in_(raw_ids))))

    unidades_list = db.scalars(select(Unidad).where(Unidad.edificio_id == edificio_id)).all()
    unidades_by_id = {u.id: u for u in unidades_list}
    unidades_by_codigo = {u.codigo_cobro.upper(): u for u in unidades_list}
    unidad_by_rut: dict[str, Unidad] = {}
    for r in db.scalars(select(Residente).where(Residente.edificio_id == edificio_id).order_by(Residente.activo.desc())):
        rn = normalizar_rut(r.rut)
        if rn not in unidad_by_rut and r.unidad_id in unidades_by_id:
            unidad_by_rut[rn] = unidades_by_id[r.unidad_id]

    avisos_by_cent: dict[int, list[AvisoPago]] = defaultdict(list)
    for a in db.scalars(select(AvisoPago).where(AvisoPago.edificio_id == edificio_id, AvisoPago.estado == "aprobado")):
        avisos_by_cent[int(round(float(a.monto) * 100))].append(a)

    orig_por_ref: dict[str, Pago] = {
        p.ref_banco: p
        for p in db.scalars(select(Pago).where(
            Pago.edificio_id == edificio_id, Pago.ref_banco.like("aviso:%"), Pago.revertido.is_(False)))
    }
    cartola_por_unidad: dict[int, list[Pago]] = defaultdict(list)
    for p in db.scalars(select(Pago).where(
        Pago.edificio_id == edificio_id, Pago.conciliado.is_(True),
        Pago.revertido.is_(False), Pago.duplicado_de_id.is_(None), ~Pago.ref_banco.like("aviso:%"),
    )):
        if p.unidad_id is not None:
            cartola_por_unidad[p.unidad_id].append(p)

    for m in movimientos:
        if m["id"] in ya_ref:
            res["duplicados"] += 1  # idempotente: la misma cartola dos veces no duplica abonos
            continue
        ya_ref.add(m["id"])

        cent = int(round(float(m["monto"]) * 100))
        aviso = next(
            (a for k in (cent - 1, cent, cent + 1) for a in avisos_by_cent.get(k, ())
             if abs(float(a.monto) - m["monto"]) < 0.005 and op_en_texto(a.nro_operacion, m["descripcion"])),
            None,
        )
        if aviso:
            u = unidades_by_id.get(aviso.unidad_id)
        else:
            u = None
            for match in RE_CODIGO.finditer(m["descripcion"]):
                cand = unidades_by_codigo.get(re.sub(r"\s", "-", match.group(0)).upper())
                if cand:
                    u = cand
                    break
            if not u:
                for match in RE_RUT.finditer(m["descripcion"]):
                    cand = unidad_by_rut.get(normalizar_rut(match.group(0)))
                    if cand:
                        u = cand
                        break

        pago = Pago(edificio_id=edificio_id, unidad_id=u.id if u else None, monto=m["monto"],
                    fecha=m["fecha"] if isinstance(m["fecha"], date) else datetime.fromisoformat(str(m["fecha"])).date(),
                    referencia=m["descripcion"][:200], ref_banco=m["id"], conciliado=bool(u))
        db.add(pago)
        if aviso:  # ya se abonó al aprobar el aviso (o ya vino en cartola): no vuelve a abonar si no fue revertido
            original = orig_por_ref.get(f"aviso:{aviso.id}") or next(
                (p for p in cartola_por_unidad.get(aviso.unidad_id, ())
                 if abs(float(p.monto) - float(aviso.monto)) < 0.005 and op_en_texto(aviso.nro_operacion, p.referencia)),
                None,
            )
            if original:
                pago.duplicado_de_id = original.id
                db.flush()
                res["ya_abonados_por_aviso"] += 1
                continue
        if u:
            excedente = _aplicar(db, u.id, m["monto"], pago)
            cartola_por_unidad[u.id].append(pago)
            res["conciliados"].append({"id": m["id"], "unidad": u.numero, "monto": m["monto"], "excedente": excedente})
            events.publish(db, edificio_id, "pago.conciliado",
                           {"unidad_id": u.id, "monto": m["monto"], "deuda": deuda_unidad(db, u.id)})
        else:
            res["sin_match"].append({"id": m["id"], "descripcion": m["descripcion"], "monto": m["monto"]})
        db.flush()
    db.flush()
    return res
