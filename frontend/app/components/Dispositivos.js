"use client";
import { useState } from "react";
import { mensajeError } from "../../lib/validar";
import { BannerProximamente, Estado, fh } from "./ui";

function uuidSegura() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export default function Dispositivos({ api, lista, recargar }) {
  const [msg, setMsg] = useState(null);
  const [clave, setClave] = useState(null);
  const [copiado, setCopiado] = useState(false);
  const [seleccionado, setSeleccionado] = useState(null);
  const [historial, setHistorial] = useState([]);
  const [busy, setBusy] = useState(false);
  const ver = async (fn) => {
    if (busy) return null;
    setBusy(true); setMsg(null);
    try { return await fn(); }
    catch (e) { setMsg({ ok: false, t: mensajeError(e) }); return null; }
    finally { setBusy(false); }
  };
  const ejecutar = async (fn, aviso = "Operación registrada.") => {
    if (busy) return null;
    setBusy(true); setMsg(null);
    try { const r = await fn(); await recargar(); setMsg({ ok: true, t: aviso }); return r; }
    catch (e) { setMsg({ ok: false, t: mensajeError(e) }); return null; }
    finally { setBusy(false); }
  };
  return <>
    <BannerProximamente
      modulo="Controladores físicos ESP32 y relés"
      detalle="Integración física en pausa para Fase 2. Las automatizaciones de comunicaciones, cobranza y mantenciones siguen funcionando sin hardware."
    />
    <p className="nota">Las aperturas de esta sección se simulan en laboratorio. El control físico con ESP32 conserva su protocolo de acceso existente.</p>
    <Estado msg={msg} />
    <section className="gestion-card"><h3>Registrar controlador</h3><form className="gestion-form" onSubmit={async (e) => {
      e.preventDefault(); const f = e.currentTarget; const b = Object.fromEntries(new FormData(f));
      const r = await ejecutar(() => api.operar("POST", "/dispositivos", { nombre: b.nombre, punto: b.punto, laboratorio: b.laboratorio === "on" }));
      if (r) { setClave(r); f.reset(); }
    }}><label>Nombre del controlador<input name="nombre" required minLength={2} maxLength={80} /></label>
      <label>Puerta o punto de acceso<input name="punto" required minLength={2} maxLength={40} /></label>
      <label className="gestion-checkbox"><input name="laboratorio" type="checkbox" defaultChecked />Dispositivo de laboratorio</label>
      <button className="btn" disabled={busy}>Registrar controlador</button></form>
      {clave && <div role="status" className="aviso ok"><p>Clave del dispositivo #{clave.id}. Guárdela ahora; no se vuelve a mostrar.</p><code className="gestion-recibo">{clave.clave}</code> <button type="button" className="mini" onClick={() => { navigator.clipboard?.writeText(clave.clave).then(() => { setCopiado(true); setTimeout(() => setCopiado(false), 2000); }).catch(() => {}); }}>{copiado ? "Copiado" : "Copiar"}</button> <button type="button" className="mini" onClick={() => { setClave(null); setCopiado(false); }}>Ocultar clave</button></div>}
    </section>
    <button type="button" className="btn sec" disabled={busy} onClick={() => ver(recargar)}>Actualizar estado</button>
    {!lista?.length && <p className="vacio">No hay controladores registrados.</p>}
    <ul className="items">{lista?.map((d) => <li key={d.id}><b>{d.nombre}</b> · {d.punto} · {d.activo ? (d.conectado ? "Conectado" : "Sin comunicación reciente") : "Desactivado"}
      <p>{d.laboratorio ? "Laboratorio" : "Sólo telemetría"} · Firmware {d.firmware || "sin informar"} · Última señal: {fh(d.ultima_comunicacion)}{d.bateria != null && ` · Batería ${d.bateria}%`}</p>
      <button type="button" className="mini" disabled={busy} onClick={() => ver(async () => { const cmds = await api.operar("GET", `/dispositivos/${d.id}/comandos`); setSeleccionado(d); setHistorial(cmds); })}>Gestionar {d.nombre}</button>
    </li>)}</ul>
    {seleccionado && <section className="gestion-card"><h3>{seleccionado.nombre}</h3>
      <button type="button" className="btn sec" disabled={busy} onClick={() => ejecutar(async () => { await api.operar("PATCH", `/dispositivos/${seleccionado.id}`, { activo: !seleccionado.activo }); setSeleccionado(null); })}>{seleccionado.activo ? "Desactivar dispositivo" : "Activar dispositivo"}</button>
      <details><summary>Rotar la clave del controlador</summary><p>La clave anterior dejará de funcionar y se cancelarán los comandos pendientes.</p>
        <button type="button" className="btn peligro" disabled={busy} onClick={() => ejecutar(async () => { setClave(await api.operar("POST", `/dispositivos/${seleccionado.id}/rotar`)); })}>Confirmar rotación</button></details>
      {seleccionado.laboratorio && seleccionado.activo && <form className="gestion-form" onSubmit={async (e) => {
        e.preventDefault(); const f = e.currentTarget; const b = Object.fromEntries(new FormData(f));
        const r = await ejecutar(async () => {
          const cmd = await api.operar("POST", `/dispositivos/${seleccionado.id}/abrir`, { ...b, idempotencia: uuidSegura() });
          setHistorial(await api.operar("GET", `/dispositivos/${seleccionado.id}/comandos`));
          return cmd;
        });
        if (r) f.reset();
      }}><label>Motivo del ensayo<input name="motivo" required minLength={10} maxLength={200} /></label>
        <label>Contraseña para autorizar<input name="password" type="password" required autoComplete="current-password" /></label>
        <button className="btn" disabled={busy}>Autorizar apertura simulada</button></form>}
      <h4>Historial de comandos</h4><button type="button" className="mini" disabled={busy} onClick={() => ver(async () => setHistorial(await api.operar("GET", `/dispositivos/${seleccionado.id}/comandos`)))}>Actualizar confirmaciones</button>
      {historial.length === 0 ? <p className="vacio">Sin comandos registrados todavía.</p> : (
        <ul className="items">{historial.map((c) => <li key={c.id}>#{c.id} · {c.estado} · {c.motivo} · {fh(c.creado)}{c.confirmado && ` · Confirmado ${fh(c.confirmado)}`}</li>)}</ul>
      )}
    </section>}
  </>;
}
