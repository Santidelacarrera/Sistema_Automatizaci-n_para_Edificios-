"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { mensajeError } from "../../lib/validar";
import Icono from "./Icono";

export const fh = (iso) => (iso ? new Date(iso).toLocaleString("es-CL", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }) : "");
export const fd = (iso) => (iso ? new Date(iso).toLocaleDateString("es-CL", { day: "2-digit", month: "short" }) : "");
export const hoyISO = () => {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "America/Santiago",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }
};

// Carga una lista y expone recargar(); el error queda como texto, no como excepción.
export function useLista(cargarFn, dep = []) {
  const [lista, setLista] = useState(null);
  const [err, setErr] = useState("");
  const fn = useRef(cargarFn);
  const seq = useRef(0);
  fn.current = cargarFn;
  const claves = dep.filter((d) => typeof d !== "function"); // las funciones del cliente cambian en cada render del padre
  const recargar = useCallback(async () => {
    const id = ++seq.current;
    try {
      const res = await fn.current();
      if (id === seq.current) { setLista(res); setErr(""); }
    } catch (e) {
      if (id === seq.current) { setErr(mensajeError(e)); setLista((l) => l ?? []); }
    }
  }, claves); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { recargar(); }, [recargar]);
  return [lista, recargar, err];
}

export function BannerProximamente({ modulo, detalle }) {
  return (
    <aside className="banner-prox" aria-label="Módulo próximamente">
      <div className="banner-prox-cab">
        <span className="pill-prox-lg">Próximamente · Fase 2</span>
        <strong>{modulo}</strong>
      </div>
      <p>{detalle}</p>
    </aside>
  );
}

// Mensaje de resultado: el estado se dice con icono y texto, no sólo con color.
export function Estado({ msg }) {
  if (!msg) return null;
  return (
    <p role={msg.ok ? "status" : "alert"} className={`aviso ${msg.ok ? "ok" : "err"}`}>
      <Icono n={msg.ok ? "ok" : "alerta"} />{msg.t}
    </p>
  );
}

export function Cargando({ filas = 3 }) {
  return <div className="esqueleto" aria-busy="true" aria-label="Cargando">{Array.from({ length: filas }, (_, i) => <span key={i} />)}</div>;
}

// Confirmación en línea: sustituye a window.confirm/prompt. `children` son los campos extra (p. ej. el motivo).
export function Confirmar({ pregunta, etiqueta, peligro, deshabilitado, onConfirmar, onCancelar, children }) {
  return (
    <form className="confirmar" onSubmit={(e) => { e.preventDefault(); onConfirmar(); }} onKeyDown={(e) => { if (e.key === "Escape") onCancelar(); }}>
      <span>{pregunta}</span>
      {children}
      <button className={peligro ? "btn peligro" : "btn"} disabled={deshabilitado}>{etiqueta}</button>
      <button type="button" className="btn sec" onClick={onCancelar}>Cancelar</button>
    </form>
  );
}
