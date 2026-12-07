import { useEffect, useMemo, useState } from "react";
import { mensajeError } from "../../lib/validar";

const pad = (n) => String(n).padStart(2, "0");
// Valor para <input type="datetime-local"> en horario de America/Santiago.
const santiagoISO = (d) => {
  try {
    return new Intl.DateTimeFormat("sv-SE", {
      timeZone: "America/Santiago", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hour12: false,
    }).format(d).replace(" ", "T");
  } catch {
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
};
const local = (d) => santiagoISO(d);
const proximaHora = (masHoras = 1) => { const d = new Date(); d.setMinutes(0, 0, 0); d.setHours(d.getHours() + masHoras); return d; };
const fmt = (iso) => new Date(iso).toLocaleString("es-CL", { dateStyle: "short", timeStyle: "short", hour12: false });

function Aviso({ msg }) {
  return msg ? <p role="status" aria-live={msg.ok ? "polite" : "assertive"} className={`aviso ${msg.ok ? "ok" : "err"}`}>{msg.t}</p> : null;
}
function Campo({ id, label, error, ayuda, children }) {
  return (
    <div className="campo">
      <label htmlFor={id}>{label}</label>
      {children}
      {ayuda && !error && <span className="ayuda" id={`${id}-ayuda`}>{ayuda}</span>}
      {error && <span className="error-campo" id={`${id}-error`}>{error}</span>}
    </div>
  );
}

function ReservarVisita({ api, data, onChange }) {
  const unidades = useMemo(() => [...data.unidades].sort((a, b) => a.numero.localeCompare(b.numero)), [data]);
  const [f, setF] = useState({ unidad_id: "", nombre_visita: "", patente: "", usa_estacionamiento: true, desde: local(proximaHora(1)), hasta: local(proximaHora(3)) });
  const [err, setErr] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [qr, setQr] = useState(null); // { url, nombre, depto }
  useEffect(() => () => { if (qr?.url?.startsWith("blob:")) URL.revokeObjectURL(qr.url); }, [qr]);
  const set = (k) => (e) => setF((prev) => ({ ...prev, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));

  const enviar = async (e) => {
    e.preventDefault();
    if (busy) return;
    const x = {};
    if (!f.unidad_id) x.unidad_id = "Elige el departamento que recibe la visita.";
    if (!f.nombre_visita.trim()) x.nombre_visita = "Escribe el nombre de la visita.";
    if (f.patente && !/^[A-Za-z0-9\- ]{5,8}$/.test(f.patente)) x.patente = "La patente tiene entre 5 y 7 letras o números.";
    if (!f.desde || !f.hasta || new Date(f.hasta) <= new Date(f.desde)) x.hasta = "La salida debe ser posterior a la llegada.";
    setErr(x);
    if (Object.keys(x).length) { setMsg({ ok: false, t: "Revisa los campos marcados." }); return; }
    setBusy(true); setMsg(null); setQr(null);
    try {
      const r = await api.reservarVisita({ ...f, unidad_id: Number(f.unidad_id), nombre_visita: f.nombre_visita.trim() });
      const depto = unidades.find((u) => u.id === Number(f.unidad_id))?.numero;
      const nombre = f.nombre_visita.trim();
      setF((prev) => ({ ...prev, nombre_visita: "", patente: "" }));
      onChange();
      try {
        const url = await api.qrVisita(r.id);
        setQr({ url, nombre, depto });
        setMsg({ ok: true, t: "Visita reservada. Muestre o envíe el QR a la visita." });
      } catch {
        setMsg({ ok: true, t: "Visita reservada, pero no se pudo cargar la vista previa del QR." });
      }
    } catch (x2) { setMsg({ ok: false, t: mensajeError(x2) }); }
    finally { setBusy(false); }
  };

  return (
    <form className="form-admin" onSubmit={enviar} noValidate aria-labelledby="rv-titulo">
      <h3 id="rv-titulo">Reservar una visita</h3>
      <div className="grid-form">
        <Campo id="rv-depto" label="Departamento" error={err.unidad_id}>
          <select id="rv-depto" value={f.unidad_id} onChange={set("unidad_id")} aria-invalid={!!err.unidad_id} aria-describedby={err.unidad_id ? "rv-depto-error" : undefined}>
            <option value="">Elegir…</option>{unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
          </select>
        </Campo>
        <Campo id="rv-nombre" label="Nombre de la visita" error={err.nombre_visita}>
          <input id="rv-nombre" value={f.nombre_visita} onChange={set("nombre_visita")} maxLength={120} aria-invalid={!!err.nombre_visita} aria-describedby={err.nombre_visita ? "rv-nombre-error" : undefined} />
        </Campo>
        <Campo id="rv-llega" label="Llega"><input id="rv-llega" type="datetime-local" value={f.desde} onChange={set("desde")} /></Campo>
        <Campo id="rv-sale" label="Se va" error={err.hasta}><input id="rv-sale" type="datetime-local" value={f.hasta} onChange={set("hasta")} aria-invalid={!!err.hasta} aria-describedby={err.hasta ? "rv-sale-error" : undefined} /></Campo>
        <Campo id="rv-pat" label="Patente (opcional)" error={err.patente} ayuda="Con patente, el lector de la cámara abre sin mostrar el QR.">
          <input id="rv-pat" value={f.patente} onChange={(e) => setF((prev) => ({ ...prev, patente: e.target.value.toUpperCase() }))} maxLength={8} aria-invalid={!!err.patente} aria-describedby={err.patente ? "rv-pat-error" : "rv-pat-ayuda"} autoComplete="off" />
        </Campo>
        <label className="chk"><input type="checkbox" checked={f.usa_estacionamiento} onChange={set("usa_estacionamiento")} />Usa estacionamiento de visitas</label>
      </div>
      <div className="acciones"><button className="btn" disabled={busy}>Reservar visita</button></div>
      <Aviso msg={msg} />
      {qr && (
        <figure className="qr-visita">
          <img src={qr.url} alt={`Código QR de la visita de ${qr.nombre} al departamento ${qr.depto}`} width={160} height={160} />
          <figcaption>{qr.nombre}, depto {qr.depto}. El QR sirve sólo dentro del horario reservado.</figcaption>
        </figure>
      )}
    </form>
  );
}

function ReservarEspacio({ api, data, espacios, onGuardado }) {
  const unidades = useMemo(() => [...data.unidades].sort((a, b) => a.numero.localeCompare(b.numero)), [data]);
  const [f, setF] = useState({ espacio_id: "", unidad_id: "", desde: local(proximaHora(24)), hasta: local(proximaHora(28)) });
  const [err, setErr] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((prev) => ({ ...prev, [k]: e.target.value }));

  const enviar = async (e) => {
    e.preventDefault();
    if (busy) return;
    const x = {};
    if (!f.espacio_id) x.espacio_id = "Elige el espacio.";
    if (!f.unidad_id) x.unidad_id = "Elige el departamento.";
    if (new Date(f.hasta) <= new Date(f.desde)) x.hasta = "El término debe ser posterior al inicio.";
    setErr(x);
    if (Object.keys(x).length) { setMsg({ ok: false, t: "Revisa los campos marcados." }); return; }
    setBusy(true); setMsg(null);
    try {
      const r = await api.reservarEspacio({ espacio_id: Number(f.espacio_id), unidad_id: Number(f.unidad_id), desde: f.desde, hasta: f.hasta });
      setMsg({ ok: true, t: r.tarifa > 0 ? `Reserva confirmada. Se cargó la tarifa de $${Number(r.tarifa).toLocaleString("es-CL")} a la cuenta del departamento.` : "Reserva confirmada." });
      setF((prev) => ({ ...prev, desde: local(proximaHora(24)), hasta: local(proximaHora(28)) }));
      onGuardado();
    } catch (x2) {
      const d = x2.detail;
      setMsg({ ok: false, t: d?.motivos ? d.motivos.join(" ") : mensajeError(x2) });
    }
    finally { setBusy(false); }
  };

  return (
    <form className="form-admin" onSubmit={enviar} noValidate aria-labelledby="re-titulo">
      <h3 id="re-titulo">Reservar un espacio común</h3>
      {espacios.length === 0 ? <p className="vacio">No hay espacios comunes configurados. Se cargan en la base de datos del edificio.</p> : (
        <>
          <div className="grid-form">
            <Campo id="re-esp" label="Espacio" error={err.espacio_id}>
              <select id="re-esp" value={f.espacio_id} onChange={set("espacio_id")} aria-invalid={!!err.espacio_id} aria-describedby={err.espacio_id ? "re-esp-error" : undefined}>
                <option value="">Elegir…</option>{espacios.map((e) => <option key={e.id} value={e.id}>{e.nombre}{e.tarifa > 0 ? ` ($${Number(e.tarifa).toLocaleString("es-CL")})` : ""}</option>)}
              </select>
            </Campo>
            <Campo id="re-depto" label="Departamento" error={err.unidad_id}>
              <select id="re-depto" value={f.unidad_id} onChange={set("unidad_id")} aria-invalid={!!err.unidad_id} aria-describedby={err.unidad_id ? "re-depto-error" : undefined}>
                <option value="">Elegir…</option>{unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
              </select>
            </Campo>
            <Campo id="re-ini" label="Desde"><input id="re-ini" type="datetime-local" value={f.desde} onChange={set("desde")} /></Campo>
            <Campo id="re-fin" label="Hasta" error={err.hasta}><input id="re-fin" type="datetime-local" value={f.hasta} onChange={set("hasta")} aria-invalid={!!err.hasta} aria-describedby={err.hasta ? "re-fin-error" : undefined} /></Campo>
          </div>
          <p className="ayuda">Se aplican las reglas del edificio: horario, máximo por mes, morosidad y anticipación.</p>
          <div className="acciones"><button className="btn" disabled={busy}>Reservar espacio</button></div>
        </>
      )}
      <Aviso msg={msg} />
    </form>
  );
}

const ESTADOS_RESERVA = { confirmada: "Confirmada", aprobada: "Aprobada", pendiente: "Pendiente", rechazada: "Rechazada", cancelada: "Cancelada" };

function ListaReservas({ reservas, api, onCambio }) {
  const [confirmar, setConfirmar] = useState(null);
  const [garantiaId, setGarantiaId] = useState(null);
  const [penalId, setPenalId] = useState(null);
  const [penalForm, setPenalForm] = useState({ monto: "", motivo: "" });
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const cancelar = async (id) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.cancelarReserva(id);
      setMsg({ ok: true, t: r.multa > 0 ? `Reserva cancelada. Se cargó una multa de $${Number(r.multa).toLocaleString("es-CL")} por cancelar con poco aviso.` : "Reserva cancelada sin multa." });
      setConfirmar(null); onCambio();
    } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
    finally { setBusy(false); }
  };
  const resolverGarantia = async (id, estado) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", `/reservas-espacio/${id}/garantia`, { estado });
      setMsg({ ok: true, t: `Garantía marcada como ${estado}.` });
      setGarantiaId(null); onCambio();
    } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
    finally { setBusy(false); }
  };
  const resolverReserva = async (id, decision) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", `/reservas-espacio/${id}/resolver`, { decision });
      setMsg({ ok: true, t: decision === "aprobada" ? "Reserva aprobada." : "Reserva rechazada." });
      onCambio();
    } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
    finally { setBusy(false); }
  };
  const penalizar = async (e) => {
    e.preventDefault(); if (busy || !penalId) return;
    const m = Number(penalForm.monto);
    if (!Number.isFinite(m) || m <= 0 || m > 999_999_999 || !penalForm.motivo.trim()) {
      setMsg({ ok: false, t: "Indica un monto válido y el motivo de la penalización." });
      return;
    }
    setBusy(true); setMsg(null);
    try {
      const res = await api.operar("POST", `/reservas-espacio/${penalId}/penalizar`, {
        monto: m,
        motivo: penalForm.motivo.trim(),
      });
      setMsg({ ok: true, t: `Penalización cargada ($${Number(res.penalizacion).toLocaleString("es-CL")}).` });
      setPenalId(null); setPenalForm({ monto: "", motivo: "" }); onCambio();
    } catch (ex) { setMsg({ ok: false, t: mensajeError(ex) }); }
    finally { setBusy(false); }
  };
  return (
    <section aria-labelledby="lr-titulo" className="lista-reservas">
      <h3 id="lr-titulo">Reservas de espacios</h3>
      {reservas.length === 0 ? <p className="vacio">No hay reservas de espacios comunes.</p> : (
        <table className="tabla">
          <thead><tr><th>Espacio</th><th>Depto</th><th>Desde</th><th>Hasta</th><th>Estado</th><th><span className="solo-lector">Acciones</span></th></tr></thead>
          <tbody>{reservas.map((r) => (
            <tr key={r.id} className={["cancelada", "rechazada"].includes(r.estado) ? "atenuada" : ""}>
              <td>{r.espacio}</td><td className="n">{r.unidad}</td><td>{fmt(r.desde)}</td><td>{fmt(r.hasta)}</td>
              <td>{ESTADOS_RESERVA[r.estado] || r.estado}</td>
              <td>{r.estado === "pendiente" && api.operar && (
                <>
                  <button type="button" className="mini" disabled={busy} onClick={() => resolverReserva(r.id, "aprobada")}>Aprobar</button>{" "}
                  <button type="button" className="mini" disabled={busy} onClick={() => resolverReserva(r.id, "rechazada")}>Rechazar</button>
                </>
              )}
              {["confirmada", "aprobada"].includes(r.estado) && (
                <>
                  {String(r.hasta).slice(0, 16) > santiagoISO(new Date()) && (
                    confirmar === r.id
                      ? <span className="confirma">¿Cancelar? <button type="button" className="mini" disabled={busy} onClick={() => cancelar(r.id)}>Sí, cancelar</button> <button type="button" className="mini neutro" disabled={busy} onClick={() => setConfirmar(null)}>No</button></span>
                      : <button type="button" className="mini" disabled={busy} onClick={() => { setConfirmar(r.id); setGarantiaId(null); setPenalId(null); }} aria-label={`Cancelar reserva de ${r.espacio} del departamento ${r.unidad}`}>Cancelar</button>
                  )}
                  {api.operar && (
                    <>{" "}
                      <button type="button" className="mini" disabled={busy} aria-expanded={garantiaId === r.id} onClick={() => { setGarantiaId(garantiaId === r.id ? null : r.id); setPenalId(null); setConfirmar(null); }}>Garantía</button>{" "}
                      <button type="button" className="mini" disabled={busy} aria-expanded={penalId === r.id} onClick={() => { setPenalId(penalId === r.id ? null : r.id); setGarantiaId(null); setConfirmar(null); }}>Penalizar</button>
                    </>
                  )}
                </>
              )}</td>
            </tr>))}</tbody>
        </table>
      )}
      {garantiaId && (
        <div className="fila-form" style={{ marginTop: "0.5rem" }} role="region" aria-label={`Gestión de garantía reserva ${garantiaId}`} onKeyDown={(e) => { if (e.key === "Escape") setGarantiaId(null); }}>
          <span>Garantía reserva #{garantiaId}:</span>
          <button type="button" className="mini" disabled={busy} onClick={() => resolverGarantia(garantiaId, "retenida")}>Retener</button>
          <button type="button" className="mini" disabled={busy} onClick={() => resolverGarantia(garantiaId, "devuelta")}>Devolver</button>
          <button type="button" className="mini" disabled={busy} onClick={() => resolverGarantia(garantiaId, "ejecutada")}>Ejecutar</button>
          <button type="button" className="mini neutro" onClick={() => setGarantiaId(null)}>Cerrar</button>
        </div>
      )}
      {penalId && (
        <form className="fila-form" style={{ marginTop: "0.5rem" }} onSubmit={penalizar} onKeyDown={(e) => { if (e.key === "Escape") setPenalId(null); }}>
          <label>Monto penalización (CLP)<input type="number" min="1" step="1" value={penalForm.monto} onChange={(e) => setPenalForm({ ...penalForm, monto: e.target.value })} required /></label>
          <label className="ancho">Motivo penalización<input value={penalForm.motivo} onChange={(e) => setPenalForm({ ...penalForm, motivo: e.target.value })} maxLength={180} required /></label>
          <button className="btn" disabled={busy}>Aplicar penalización</button>
          <button type="button" className="btn sec" onClick={() => setPenalId(null)}>Cancelar</button>
        </form>
      )}
      <Aviso msg={msg} />
    </section>
  );
}

export default function Reservas({ api, data, onChange }) {
  const [espacios, setEspacios] = useState([]);
  const [reservas, setReservas] = useState([]);
  const [errCarga, setErrCarga] = useState("");
  const cargar = async () => {
    try { setReservas(await api.reservasEspacio()); setErrCarga(""); } catch (e) { setErrCarga(mensajeError(e)); }
  };
  useEffect(() => { api.espacios().then(setEspacios).catch((e) => { setEspacios([]); setErrCarga(mensajeError(e)); }); cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="reservas-vista">
      <header className="vista-cab">
        <h2>Reservas</h2>
        <p>Visitas con QR y espacios comunes. Cada reserva respeta los cupos y las reglas del edificio.</p>
      </header>
      {errCarga && <p role="alert" className="aviso err">{errCarga}</p>}
      <div className="dos-columnas">
        <ReservarVisita api={api} data={data} onChange={onChange} />
        <ReservarEspacio api={api} data={data} espacios={espacios} onGuardado={() => { cargar(); onChange(); }} />
      </div>
      <ListaReservas reservas={reservas} api={api} onCambio={() => { cargar(); onChange(); }} />
    </div>
  );
}
