"use client";
import Operaciones from "./Operaciones";
import { useCallback, useEffect, useRef, useState } from "react";
import { clp } from "../../lib/api";
import { emailValido, mensajeError, telefonoValido } from "../../lib/validar";
import { Cargando, Confirmar, Estado, fh, hoyISO } from "./ui";
import Icono from "./Icono";

const safeUrl = (u) => {
  try {
    const p = new URL(u, typeof window !== "undefined" ? window.location.origin : "https://localhost");
    return p.protocol === "https:" || p.protocol === "http:" ? p.href : null;
  } catch { return null; }
};

const DESGLOSE = [["cuota_base", "Cuota base, según su alícuota"], ["agua", "Agua caliente y calefacción"], ["fondo_reserva", "Aporte al fondo de reserva"], ["intereses_multas", "Intereses y multas"], ["otros", "Otros cargos (reservas)"]];
const ETIQUETAS_PASARELA = { transbank: "Webpay (Transbank)", mercadopago: "Mercado Pago", khipu: "Khipu", sandbox: "Sandbox" };

function Visitas({ api, d, recargar, unidadId }) {
  const vacio = { nombre_visita: "", desde: "", hasta: "", patente: "", usa_estacionamiento: true };
  const [f, setF] = useState(vacio);
  const [cupos, setCupos] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [qrBusy, setQrBusy] = useState(null);
  const [qr, setQr] = useState({}); // id -> object URL
  const [wa, setWa] = useState(null); // visita cuyo pase se está enviando
  const [tel, setTel] = useState("");
  const urls = useRef([]);
  const apiRef = useRef(api);
  const mountedRef = useRef(true);
  apiRef.current = api;
  useEffect(() => {
    apiRef.current.cupos().then(setCupos).catch((x) => setMsg({ ok: false, t: mensajeError(x) }));
  }, [d.visitas_activas.length]);
  useEffect(() => () => { mountedRef.current = false; urls.current.forEach(URL.revokeObjectURL); }, []);

  const crear = async (e) => {
    e.preventDefault();
    if (busy) return;
    const nombreLimpio = f.nombre_visita.trim();
    if (nombreLimpio.length < 2) {
      setMsg({ ok: false, t: "Escribe el nombre de la visita (mínimo 2 caracteres)." });
      return;
    }
    if (f.desde && f.hasta && new Date(f.hasta) <= new Date(f.desde)) {
      setMsg({ ok: false, t: "La fecha de término debe ser posterior a la de inicio." });
      return;
    }
    setBusy(true); setMsg(null);
    try { await api.reservarVisita({ ...f, nombre_visita: nombreLimpio, patente: f.patente.trim(), unidad_id: unidadId, desde: f.desde, hasta: f.hasta }); setF(vacio); setMsg({ ok: true, t: "Pase creado. Envíelo a su visita por WhatsApp." }); await recargar(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const verQr = async (id) => {
    if (qrBusy === id) return;
    if (qr[id] !== undefined) {
      if (qr[id]) { URL.revokeObjectURL(qr[id]); urls.current = urls.current.filter((x) => x !== qr[id]); }
      setQr((q) => { const n = { ...q }; delete n[id]; return n; });
      return;
    }
    setQrBusy(id);
    try {
      const u = await api.qrVisita(id);
      if (!mountedRef.current) {
        if (u?.startsWith("blob:")) URL.revokeObjectURL(u);
        return;
      }
      if (u) urls.current.push(u);
      setQr((q) => ({ ...q, [id]: u }));
    }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setQrBusy(null); }
  };
  const enviar = async () => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.compartirVisita(wa.id, tel);
      const url = safeUrl(r?.url);
      if (!url) throw new Error("Enlace de WhatsApp inválido.");
      window.open(url, "_blank", "noopener,noreferrer");
      setWa(null); setTel("");
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  return (
    <section aria-labelledby="h-vis">
      <h3 id="h-vis">Mis visitas</h3>
      {cupos && <p className="nota">{cupos.libres === 0 ? "No quedan estacionamientos de visita libres en este momento." : `${cupos.libres} de ${cupos.total} estacionamientos de visita libres ahora.`} Si su visita no llega en el plazo, el cupo se libera solo.</p>}
      <form className="fila-form" onSubmit={crear}>
        <label className="ancho">Nombre de la visita<input value={f.nombre_visita} onChange={(e) => setF({ ...f, nombre_visita: e.target.value })} maxLength={120} required /></label>
        <label>Desde<input type="datetime-local" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} required /></label>
        <label>Hasta<input type="datetime-local" value={f.hasta} min={f.desde} onChange={(e) => setF({ ...f, hasta: e.target.value })} required /></label>
        <label>Patente<input value={f.patente} onChange={(e) => setF({ ...f, patente: e.target.value.toUpperCase() })} maxLength={8} placeholder="BBCD12" disabled={!f.usa_estacionamiento} /></label>
        <label className="chk"><input type="checkbox" checked={f.usa_estacionamiento} onChange={(e) => setF({ ...f, usa_estacionamiento: e.target.checked })} />Llega en auto y necesita estacionamiento</label>
        <button className="btn" disabled={busy}>Crear pase</button>
      </form>
      <Estado msg={msg} />
      {d.visitas_activas.length === 0 ? <p className="vacio">No tiene pases vigentes. Cree uno arriba y envíelo por WhatsApp.</p> : (
        <ul className="items">{d.visitas_activas.map((v) => (
          <li key={v.id}>
            <div className="items-cab"><b>{v.nombre}</b><span>{v.patente && <code>{v.patente}</code>}</span><time>{fh(v.desde)} a {fh(v.hasta)}</time></div>
            <div className="acc">
              <button type="button" className="mini con-icono" disabled={busy} onClick={() => { setWa(v); setTel(""); }}><Icono n="whatsapp" />Enviar por WhatsApp</button>
              <button type="button" className="mini" disabled={qrBusy === v.id} aria-expanded={qr[v.id] !== undefined} onClick={() => verQr(v.id)}>{qr[v.id] !== undefined ? "Ocultar código QR" : "Ver código QR"}</button>
            </div>
            {qr[v.id] ? <img className="qr" src={qr[v.id]} alt={`Código QR del pase de ${v.nombre}`} width="160" height="160" /> : qr[v.id] === null ? <p className="nota">El código QR se muestra al conectar con el servidor.</p> : null}
          </li>))}</ul>)}
      {wa && (
        <Confirmar pregunta={`WhatsApp de ${wa.nombre} (opcional):`} etiqueta="Abrir WhatsApp" deshabilitado={busy} onConfirmar={enviar} onCancelar={() => setWa(null)}>
          <input aria-label="Teléfono de la visita" type="tel" inputMode="tel" value={tel} onChange={(e) => setTel(e.target.value)} placeholder="+56 9 1234 5678" autoFocus />
        </Confirmar>)}
    </section>
  );
}

function Reservar({ api, recargar, unidadId }) {
  const [espacios, setEspacios] = useState([]);
  const [f, setF] = useState({ espacio_id: "", fecha: hoyISO(), desde: "", hasta: "", asistentes: "" });
  const [dia, setDia] = useState(null);
  const [errDia, setErrDia] = useState("");
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const apiRefR = useRef(api);
  const diaSeq = useRef(0);
  apiRefR.current = api;
  useEffect(() => { apiRefR.current.espaciosComunes().then(setEspacios).catch((x) => setMsg({ ok: false, t: mensajeError(x) })); }, []);
  const esp = espacios.find((e) => String(e.id) === String(f.espacio_id));
  const cargarDia = useCallback(async () => {
    const seq = ++diaSeq.current;
    if (!f.espacio_id || !f.fecha) { setDia(null); setErrDia(""); return; }
    try {
      const res = await apiRefR.current.disponibilidad(f.espacio_id, f.fecha);
      if (seq === diaSeq.current) { setDia(res); setErrDia(""); }
    } catch (x) {
      if (seq === diaSeq.current) { setDia(null); setErrDia(mensajeError(x)); }
    }
  }, [f.espacio_id, f.fecha]);
  useEffect(() => { cargarDia(); return () => { diaSeq.current++; }; }, [cargarDia]);

  const reservar = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (f.desde && f.hasta && f.hasta <= f.desde) {
      setMsg({ ok: false, t: "La hora de término debe ser posterior a la hora de inicio." });
      return;
    }
    setBusy(true); setMsg(null);
    try {
      const r = await api.reservarEspacio({ espacio_id: Number(f.espacio_id), unidad_id: unidadId, desde: `${f.fecha}T${f.desde}`, hasta: `${f.fecha}T${f.hasta}`, asistentes: Number(f.asistentes) || 0 });
      setMsg({ ok: true, t: r.tarifa > 0 ? `Reserva confirmada. Se cargaron ${clp(r.tarifa)} a su gasto común.` : "Reserva confirmada." });
      setF((prev) => ({ ...prev, desde: "", hasta: "", asistentes: "" }));
      await Promise.all([cargarDia(), recargar()]);
    } catch (x) { setMsg({ ok: false, t: x.detail?.motivos ? x.detail.motivos.join(" ") : mensajeError(x) }); }
    finally { setBusy(false); }
  };
  if (espacios.length === 0) return msg ? <Estado msg={msg} /> : null;
  return (
    <section aria-labelledby="h-res">
      <h3 id="h-res">Reservar un espacio común</h3>
      <form className="fila-form" onSubmit={reservar}>
        <label>Espacio
          <select value={f.espacio_id} onChange={(e) => setF({ ...f, espacio_id: e.target.value })} required>
            <option value="">Elegir</option>{espacios.map((e) => <option key={e.id} value={e.id}>{e.nombre}</option>)}</select></label>
        <label>Día<input type="date" min={hoyISO()} value={f.fecha} onChange={(e) => setF({ ...f, fecha: e.target.value })} required /></label>
        <label>Desde<input type="time" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} required /></label>
        <label>Hasta<input type="time" min={f.desde} value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} required /></label>
        <label>Personas<input type="number" min="1" max={esp?.aforo || 1000} value={f.asistentes} onChange={(e) => setF({ ...f, asistentes: e.target.value })} required /></label>
        <button className="btn" disabled={busy || !f.espacio_id}>Reservar</button>
      </form>
      {esp && <p className="nota">{esp.tarifa ? `Uso: ${clp(esp.tarifa)}, se suma al gasto común. ` : "Sin costo de uso. "}{esp.aforo ? `Máximo ${esp.aforo} personas. ` : ""}{esp.horario ? `Horario permitido: ${esp.horario.desde} a ${esp.horario.hasta}.` : ""}</p>}
      {errDia && <p role="alert" className="aviso err">{errDia}</p>}
      {dia && (dia.abierto === false ? <p className="vacio">Ese día el espacio no está disponible según el reglamento.</p> : dia.ocupadas.length === 0 ? <p className="nota">El {f.fecha.split("-").reverse().join("-")} está libre todo el día.</p> : (
        <div className="nota"><p>Ya reservado ese día:</p><ul className="franjas">{dia.ocupadas.map((o, i) => <li key={i}>{fh(o.desde)} a {String(o.hasta).slice(11, 16)}</li>)}</ul></div>))}
      {dia?.bloqueos?.length > 0 && (
        <div className="nota"><p>Bloqueos por mantención:</p><ul className="franjas">{dia.bloqueos.map((b, i) => <li key={i}>{fh(b.desde)} a {String(b.hasta).slice(11, 16)} · {b.motivo}</li>)}</ul></div>)}
      <Estado msg={msg} />
    </section>
  );
}

const DIAS_SEMANA = [[0, "Lun"], [1, "Mar"], [2, "Mié"], [3, "Jue"], [4, "Vie"], [5, "Sáb"], [6, "Dom"]];

function VisitasRecurrentes({ api, unidadId }) {
  const [lista, setLista] = useState([]);
  const [f, setF] = useState({ nombre_visita: "", patente: "", hora_desde: "08:00", hora_hasta: "20:00", dias: [0, 2, 4] });
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const cargar = useCallback(async () => {
    try {
      const todas = await api.operar("GET", "/visitas-recurrentes");
      setLista(unidadId ? (todas || []).filter((x) => x.unidad_id === unidadId) : (todas || []));
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
  }, [unidadId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { cargar(); }, [cargar]);

  const toggleDia = (d) => setF((prev) => ({
    ...prev, dias: prev.dias.includes(d) ? prev.dias.filter((x) => x !== d) : [...prev.dias, d].sort((a, b) => a - b),
  }));

  const crear = async (e) => {
    e.preventDefault(); if (busy) return;
    if (f.hora_hasta <= f.hora_desde) {
      setMsg({ ok: false, t: "La hora de término debe ser posterior a la hora de inicio." });
      return;
    }
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", "/visitas-recurrentes", {
        ...(unidadId ? { unidad_id: unidadId } : {}),
        nombre_visita: f.nombre_visita.trim(),
        patente: f.patente.trim().toUpperCase(),
        dias_semana: f.dias,
        hora_desde: f.hora_desde,
        hora_hasta: f.hora_hasta,
      });
      setF({ nombre_visita: "", patente: "", hora_desde: "08:00", hora_hasta: "20:00", dias: [0, 2, 4] });
      setMsg({ ok: true, t: "Visita recurrente autorizada." });
      await cargar();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  const revocar = async (id) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("DELETE", `/visitas-recurrentes/${id}`);
      setMsg({ ok: true, t: "Autorización recurrente revocada." });
      await cargar();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  return (
    <section aria-labelledby="h-vrec">
      <h3 id="h-vrec">Visitas recurrentes</h3>
      <form className="fila-form" onSubmit={crear}>
        <label className="ancho">Nombre persona recurrente<input value={f.nombre_visita} onChange={(e) => setF({ ...f, nombre_visita: e.target.value })} minLength={2} maxLength={120} required /></label>
        <label>Patente (opcional)<input value={f.patente} onChange={(e) => setF({ ...f, patente: e.target.value.toUpperCase() })} maxLength={8} /></label>
        <label>Hora desde<input type="time" value={f.hora_desde} onChange={(e) => setF({ ...f, hora_desde: e.target.value })} required /></label>
        <label>Hora hasta<input type="time" value={f.hora_hasta} onChange={(e) => setF({ ...f, hora_hasta: e.target.value })} required /></label>
        <div className="fila-form">
          {DIAS_SEMANA.map(([num, etq]) => (
            <label key={num} className="chk"><input type="checkbox" checked={f.dias.includes(num)} onChange={() => toggleDia(num)} />{etq}</label>
          ))}
        </div>
        <button className="btn" disabled={busy || f.dias.length === 0}>Autorizar visita recurrente</button>
      </form>
      <Estado msg={msg} />
      {lista.length > 0 && (
        <ul className="items compacta">
          {lista.map((v) => (
            <li key={v.id}>
              <b>{v.nombre_visita}</b>{v.patente && <> · <code>{v.patente}</code></>} · {v.hora_desde}–{v.hora_hasta} · días {(v.dias_semana || []).map((d) => DIAS_SEMANA.find((x) => x[0] === d)?.[1]).filter(Boolean).join(", ")}
              <button type="button" className="mini" disabled={busy} onClick={() => revocar(v.id)}>Revocar</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function MiPerfil({ api, onSalir }) {
  const [p, setP] = useState(null);
  const [pw, setPw] = useState({ password_actual: "", password: "" });
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const salirTimer = useRef(null);

  useEffect(() => {
    api.operar("GET", "/mi-perfil").then(setP).catch((x) => setMsg({ ok: false, t: mensajeError(x) }));
    return () => { if (salirTimer.current) clearTimeout(salirTimer.current); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const guardarDatos = async (e) => {
    e.preventDefault(); if (busy || !p) return;
    if ((p.nombre || "").trim().length < 2) { setMsg({ ok: false, t: "El nombre debe tener al menos 2 caracteres." }); return; }
    if (!emailValido(p.email)) { setMsg({ ok: false, t: "El correo no tiene un formato válido." }); return; }
    if (!telefonoValido(p.telefono)) { setMsg({ ok: false, t: "Teléfono: entre 8 y 15 dígitos (con +56 si es de Chile)." }); return; }
    setBusy(true); setMsg(null);
    try {
      const r = await api.operar("PATCH", "/mi-perfil", { nombre: p.nombre.trim(), email: p.email?.trim() || "", telefono: p.telefono?.trim() || "" });
      setP(r); setMsg({ ok: true, t: "Datos de contacto actualizados." });
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  const cambiarClave = async (e) => {
    e.preventDefault(); if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("PATCH", "/mi-perfil", pw);
      setPw({ password_actual: "", password: "" });
      setMsg({ ok: true, t: "Contraseña actualizada. Por seguridad inicie sesión nuevamente." });
      salirTimer.current = setTimeout(() => onSalir(), 900);
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  if (!p) return msg ? <Estado msg={msg} /> : <section aria-labelledby="h-perf"><h3 id="h-perf">Mi perfil y seguridad</h3><Cargando filas={2} /></section>;
  return (
    <section aria-labelledby="h-perf">
      <h3 id="h-perf">Mi perfil y seguridad</h3>
      <form className="fila-form" onSubmit={guardarDatos}>
        <label>Mi nombre<input value={p.nombre || ""} onChange={(e) => setP({ ...p, nombre: e.target.value })} minLength={2} maxLength={120} required /></label>
        <label>Correo de contacto<input type="email" value={p.email || ""} onChange={(e) => setP({ ...p, email: e.target.value })} maxLength={160} /></label>
        <label>Teléfono de contacto<input value={p.telefono || ""} onChange={(e) => setP({ ...p, telefono: e.target.value })} maxLength={20} /></label>
        <button className="btn" disabled={busy}>Guardar datos de perfil</button>
      </form>
      <form className="fila-form" style={{ marginTop: "0.75rem" }} onSubmit={cambiarClave}>
        <label>Contraseña actual<input type="password" value={pw.password_actual} onChange={(e) => setPw({ ...pw, password_actual: e.target.value })} required autoComplete="current-password" /></label>
        <label>Nueva contraseña<input type="password" value={pw.password} onChange={(e) => setPw({ ...pw, password: e.target.value })} minLength={8} required autoComplete="new-password" /></label>
        <button className="btn sec" disabled={busy}>Actualizar contraseña</button>
      </form>
      <Estado msg={msg} />
    </section>
  );
}

// Portal del residente: todo viene de /mi-depto, limitado a su unidad.
export default function MiDepto({ api, nombre, onSalir, unidadId, embebido = false, tema, alternarTema }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [f, setF] = useState({ monto: "", banco: "", nro_operacion: "", fecha_transferencia: hoyISO() });
  const [msg, setMsg] = useState(null);
  const [pagoMsg, setPagoMsg] = useState(null);
  const [provPago, setProvPago] = useState("");
  const [pagando, setPagando] = useState(false);
  const [busyAviso, setBusyAviso] = useState(false);
  const [descargando, setDescargando] = useState(false);
  const apiRef = useRef(api);
  apiRef.current = api;
  const cargaSeq = useRef(0);
  const cargar = useCallback(async () => {
    const ticket = ++cargaSeq.current;
    try {
      const res = await apiRef.current.miDepto(unidadId);
      if (ticket !== cargaSeq.current) return;
      setD(res); setErr("");
    } catch (e) {
      if (ticket !== cargaSeq.current) return;
      if (e.status === 401) onSalir(); else setErr(mensajeError(e));
    }
  }, [unidadId]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { cargar(); const t = setInterval(cargar, 20000); return () => clearInterval(t); }, [cargar]);

  const avisar = async (e) => {
    e.preventDefault();
    if (busyAviso) return;
    setBusyAviso(true); setMsg(null);
    try { await api.avisarPago({ ...f, unidad_id: unidadId, monto: Number(f.monto) }); setF((prev) => ({ ...prev, monto: "", nro_operacion: "" })); setMsg({ ok: true, t: "Aviso enviado. El administrador lo revisa y abona el pago." }); await cargar(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusyAviso(false); }
  };

  if (!d) {
    if (!err) return <main className="cargando" role="status">Abriendo su departamento…</main>;
    return (
      <main className="cargando">
        <div className="cargando-err">
          <p role="alert" className="aviso err">{err}</p>
          <div className="acciones">
            <button type="button" className="btn" onClick={cargar}>Reintentar</button>
            {!embebido && <button type="button" className="btn sec" onClick={onSalir}>Salir</button>}
          </div>
        </div>
      </main>
    );
  }
  const c = d.cuenta;
  const pasarela = d.pasarela;
  const provActual = provPago || pasarela?.proveedor || "";
  const pagarEnLinea = async () => {
    if (pagando || !provActual) return;
    setPagando(true); setErr(""); setPagoMsg(null);
    try {
      const retorno = typeof window !== "undefined" ? `${window.location.origin}/mi-depto` : "";
      const payload = {
        proveedor: provActual,
        monto: c.deuda,
        url_retorno: retorno,
        ...(unidadId ? { unidad_id: unidadId } : {}),
      };
      const tx = await api.operar("POST", "/pagos/pasarela/iniciar", payload);
      if (provActual === "sandbox") {
        await api.operar("POST", `/pagos/pasarela/${tx.id}/confirmar`, { resultado_sandbox: "autorizada" });
        setPagoMsg({ ok: true, t: `Pago en línea sandbox autorizado (${tx.orden_compra}).` });
        await cargar();
      } else if (tx.url_pago && typeof window !== "undefined") {
        const destino = safeUrl(tx.url_pago);
        if (!destino) throw new Error("URL de pasarela inválida.");
        window.location.assign(destino);
      } else {
        throw new Error("La pasarela no devolvió una URL de pago.");
      }
    } catch (e) { setPagoMsg({ ok: false, t: mensajeError(e) }); }
    finally { setPagando(false); }
  };
  const contenido = (
    <>
        {err && <p role="alert" className="banda">{err}</p>}
        <header className="vista-cab"><h2>Mi depto</h2>
          <p className={c.estado === "al_dia" ? "estado-ok" : "estado-mora"}>
            {c.estado === "al_dia" ? (c.deuda > 0 ? `Al día. Su próximo pago es de ${clp(c.deuda)}.` : "Al día, sin saldo pendiente.") : `Con deuda vencida: ${clp(c.vencida)} de un total de ${clp(c.deuda)}.`}
          </p></header>

        <section aria-labelledby="h-cuenta">
          <h3 id="h-cuenta">Gastos comunes</h3>
          {api.descargar && <button type="button" className="btn sec" disabled={descargando} onClick={async () => {
            if (descargando) return;
            setDescargando(true); setPagoMsg(null);
            try { await api.descargar(`/unidades/${d.unidad.id}/estado-cuenta.pdf`, "estado-cuenta.pdf"); }
            catch (e) { setPagoMsg({ ok: false, t: mensajeError(e) }); }
            finally { setDescargando(false); }
          }}>Descargar estado de cuenta PDF</button>}
          {c.saldo_favor > 0 && <p className="estado-ok">Saldo a favor: {clp(c.saldo_favor)}. Se aplicará a sus próximos gastos comunes.</p>}
          {c.deuda === 0 ? <p className="vacio">No tiene cargos pendientes.</p> : (
            <table className="tabla"><tbody>
              {DESGLOSE.filter(([k]) => c.desglose[k] > 0).map(([k, t]) => <tr key={k}><td>{t}</td><td className="der">{clp(c.desglose[k])}</td></tr>)}
            </tbody><tfoot><tr><th>Total a pagar</th><th className="der">{clp(c.deuda)}</th></tr></tfoot></table>)}
            {api.operar && c.deuda > 0 && pasarela?.habilitada && <div className="fila-form" style={{ marginTop: "0.75rem" }}>
              {pasarela.proveedores?.length > 1 && <label>Medio de pago<select disabled={pagando} value={provActual} onChange={(e) => setProvPago(e.target.value)}>{pasarela.proveedores.map((p) => <option key={p} value={p}>{ETIQUETAS_PASARELA[p] || p}</option>)}</select></label>}
              <button type="button" className="btn" disabled={pagando} onClick={pagarEnLinea}>
                {provActual === "sandbox" ? "Pagar en línea (Sandbox)" : "Pagar en línea"}
              </button>
            </div>}
          <Estado msg={pagoMsg} />
          <p className="nota">Al transferir, escriba el código <code>{d.unidad.codigo_cobro}</code> en el comentario para que se asigne solo.</p>
        </section>

        <section aria-labelledby="h-aviso">
          <h3 id="h-aviso">Ya transferí: avisar el pago</h3>
          <form className="fila-form" onSubmit={avisar}>
            <label>Monto (CLP)<input type="number" min="1" step="1" value={f.monto} onChange={(e) => setF({ ...f, monto: e.target.value })} required /></label>
            <label>Banco<input value={f.banco} onChange={(e) => setF({ ...f, banco: e.target.value })} minLength={2} maxLength={60} required /></label>
            <label>N.º de operación<input value={f.nro_operacion} onChange={(e) => setF({ ...f, nro_operacion: e.target.value })} pattern="[A-Za-z0-9\-]{3,40}" title="Letras, números y guiones" required /></label>
            <label>Fecha<input type="date" max={hoyISO()} value={f.fecha_transferencia} onChange={(e) => setF({ ...f, fecha_transferencia: e.target.value })} required /></label>
            <button className="btn" disabled={busyAviso}>Avisar pago</button>
          </form>
          <Estado msg={msg} />
          {d.avisos_pago.length > 0 && <ul className="items compacta">{d.avisos_pago.map((a) => <li key={a.id}>{clp(a.monto)} · {a.banco} · operación {a.nro_operacion} <span className={`etq etq-${a.estado}`}>{{ pendiente: "Por revisar", aprobado: "Abonado", rechazado: "Rechazado" }[a.estado]}</span>{a.motivo ? ` — ${a.motivo}` : ""}</li>)}</ul>}
        </section>

        <section aria-labelledby="h-paq">
          <h3 id="h-paq">Encomiendas en recepción</h3>
          {d.encomiendas_pendientes.length === 0 ? <p className="vacio">No tiene paquetes por retirar.</p> :
            <ul className="items compacta">{d.encomiendas_pendientes.map((e) => <li key={e.id}><span className="con-icono"><Icono n="paquete" />{e.transportista || "Encomienda"}</span> llegó el {fh(e.recibida_at)}{e.descripcion ? ` · ${e.descripcion}` : ""}</li>)}</ul>}
        </section>

        <Visitas api={api} d={d} recargar={cargar} unidadId={unidadId} />
        <Reservar api={api} recargar={cargar} unidadId={unidadId} />

        <section aria-labelledby="h-veh">
          <h3 id="h-veh">Mis vehículos y tags</h3>
          {d.vehiculos.length === 0 && d.tags.length === 0 ? <p className="vacio">No tiene vehículos ni tags autorizados. Pídale al administrador que los registre.</p> : (
            <ul className="items compacta">
              {d.vehiculos.map((v) => <li key={v.id}><code>{v.patente}</code> {v.descripcion}{v.sticker ? " · con sticker" : ""}</li>)}
              {d.tags.map((t) => <li key={t.id}>Tag <code>{t.uid}</code> ({t.tipo}): {t.estado}{t.patente ? ` · ${t.patente}` : ""}</li>)}
            </ul>)}
        </section>

        <section aria-labelledby="h-muro">
          <h3 id="h-muro">Comunicados de la comunidad</h3>
          {d.comunicados.length === 0 ? <p className="vacio">No hay avisos vigentes.</p> : (
            <ul className="items">{d.comunicados.map((m) => (
              <li key={m.id}><div className="items-cab"><b>{m.fijado ? <Icono n="fijar" titulo="Fijado" /> : null} {m.titulo}</b><time>{fh(m.publicado_at)}</time></div><p>{m.cuerpo}</p></li>))}</ul>)}
        </section>

        {!embebido && api.operar && <VisitasRecurrentes api={api} unidadId={unidadId} />}
        {!embebido && api.operar && <MiPerfil api={api} onSalir={onSalir} />}
    </>
  );
  if (embebido) return <div className="seccion-vista mi-depto">{contenido}</div>;
  return (
    <div className="shell">
      <header className="cab">
        <div className="marca"><b>Depto {d.unidad.numero}</b><span>{nombre || "Residente"}</span></div>
        <div className="cab-acciones">
          {alternarTema && (
            <button type="button" className="btn-tema" title="Cambiar tema claro u oscuro" onClick={alternarTema}>
              {tema === "oscuro" ? "Modo claro" : "Modo oscuro"}
            </button>
          )}
          <button type="button" className="salir" onClick={onSalir}>Salir</button>
        </div>
      </header>
      <main className="vista seccion-vista mi-depto">{contenido}{api.operar && <Operaciones api={api} esAdmin={false} />}</main>
    </div>
  );
}
