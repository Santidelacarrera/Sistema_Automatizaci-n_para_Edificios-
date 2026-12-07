import { useRef } from "react";
import { clp } from "../../lib/api";
import Icono from "./Icono";

export function estadoUnidad(u) {
  if (u.vencida > 0) return "persiana";            // deuda vencida: persiana baja
  if (u.visitas_activas > 0) return "encendida";   // visita en el edificio: ventana encendida
  if (!u.residentes.length) return "vacia";
  return "clara";
}

export function pisoDe(numero) {
  const m = String(numero).match(/^(\d+?)(\d{2})$/);
  return m ? parseInt(m[1], 10) : 1;
}

export default function Fachada({ data, filtro, seleccionada, onSelect }) {
  const gridRef = useRef(null);
  if (!data.unidades.length) return <p className="vacio">Este edificio aún no tiene departamentos cargados.</p>;
  const pisos = new Map();
  data.unidades.forEach((u) => {
    const p = pisoDe(u.numero);
    if (!pisos.has(p)) pisos.set(p, []);
    pisos.get(p).push(u);
  });
  const orden = [...pisos.keys()].sort((a, b) => b - a);
  const filas = orden.map((p) => ({
    piso: p,
    unidades: [...pisos.get(p)].sort((a, b) => a.numero.localeCompare(b.numero, "es", { numeric: true })),
  }));
  const mover = (e, fi, ci) => {
    let nf = fi;
    let nc = ci;
    if (e.key === "ArrowRight") nc++;
    else if (e.key === "ArrowLeft") nc--;
    else if (e.key === "ArrowDown") nf++;
    else if (e.key === "ArrowUp") nf--;
    else if (e.key === "Home") nc = 0;
    else if (e.key === "End") nc = filas[fi].unidades.length - 1;
    else return;
    e.preventDefault();
    if (nf < 0 || nf >= filas.length) return;
    nc = Math.max(0, Math.min(nc, filas[nf].unidades.length - 1));
    const uDest = filas[nf].unidades[nc];
    if (uDest) {
      gridRef.current?.querySelector(`[data-uid="${uDest.id}"]`)?.focus();
    }
  };
  const cols = Math.max(1, ...filas.map((f) => f.unidades.length));
  const ed = data.edificio;
  const cuposTotales = Math.max(0, ed.cupos_visitas || 0);
  const libres = Math.max(0, cuposTotales - (ed.cupos_ocupados || 0));
  const puedeVerDeuda = data.unidades.some((x) => x.vencida != null);
  return (
    <div className="fachada-wrap">
      <div className="fachada" style={{ "--cols": cols }}>
        <div className="cornisa" aria-hidden="true" />
        {/* El grid contiene sólo filas: la cornisa y el zócalo son decoración e información aparte. */}
        <div ref={gridRef} role="grid" aria-label={`Fachada de ${ed.nombre}`}>
        {filas.map(({ piso: p, unidades: filaU }, fi) => (
          <div className="piso" role="row" key={p}>
            <span className="piso-n" aria-hidden="true">{p}</span>
            {filaU.map((u, ci) => {
              const est = estadoUnidad(u);
              const apagada = filtro && filtro !== est;
              const tabActivo = seleccionada ? seleccionada === u.id : fi === 0 && ci === 0;
              return (
                <button key={u.id} type="button" role="gridcell" data-uid={u.id}
                  tabIndex={tabActivo ? 0 : -1}
                  className={`ventana ${est} ${apagada ? "apagada" : ""} ${seleccionada === u.id ? "sel" : ""}`}
                  aria-selected={seleccionada === u.id}
                  onKeyDown={(e) => mover(e, fi, ci)}
                  onClick={() => onSelect(u.id)}
                  aria-label={`Departamento ${u.numero}: ${est === "persiana" ? "deuda vencida " + clp(u.vencida) : est === "encendida" ? "visita en el edificio" : est === "vacia" ? "sin residentes" : u.vencida == null ? "sin novedad" : "al día"}${u.encomiendas ? `, ${u.encomiendas} encomienda(s) por retirar` : ""}`}>
                  <span className="num">{u.numero}</span>
                  {u.encomiendas > 0 && <span className="paq" title={`${u.encomiendas} encomienda(s) por retirar`}><Icono n="paquete" size={13} /></span>}
                  {u.vehiculos.length > 0 && <span className="autos" aria-hidden="true">{"▪".repeat(u.vehiculos.length)}</span>}
                </button>
              );
            })}
          </div>
        ))}
        </div>
        <div className="zocalo" role="group" aria-label="Portón y estacionamientos de visitas">
          <div className="porton" aria-hidden="true"><span /><span /></div>
          <div className="bahias" title={`${libres} de ${cuposTotales} cupos de visita libres`}>
            {Array.from({ length: Math.min(cuposTotales, 30) }, (_, i) => (
              <span key={i} className={i < ed.cupos_ocupados ? "bahia ocupada" : "bahia"} />
            ))}
            <em>{libres} de {cuposTotales} cupos libres</em>
          </div>
        </div>
      </div>
      <ul className="leyenda">
        {[["clara", puedeVerDeuda ? "Al día" : "Normal"], ...(puedeVerDeuda ? [["persiana", "Deuda vencida"]] : []), ["encendida", "Visita adentro"], ["vacia", "Sin residentes"]].map(([k, t]) => (
          <li key={k}><i className={`ventana-mini ${k}`} />{t}</li>
        ))}
      </ul>
    </div>
  );
}
