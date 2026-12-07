import { useEffect, useRef, useState } from "react";
import Placa from "./Placa";

const hm = (iso) => new Date(iso).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit", hour12: false });
const ETQ = { reservada: "Esperando", llego: "Adentro", no_show: "No llegó, cupo liberado", cancelada: "Cancelada" };

export default function Visitas({ visitas, data, api }) {
  const ed = data.edificio;
  const [abierto, setAbierto] = useState(null); // { id, url } del QR que se está mostrando
  const [error, setError] = useState("");
  const [qrCargando, setQrCargando] = useState(null);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);
  useEffect(() => () => { mountedRef.current = false; }, []);
  useEffect(() => () => { if (abierto?.url?.startsWith("blob:")) URL.revokeObjectURL(abierto.url); }, [abierto]);
  const verQr = async (v) => {
    if (qrCargando === v.id) return;
    const seq = ++seqRef.current;
    if (abierto?.id === v.id) { setAbierto(null); return; }
    setError("");
    setQrCargando(v.id);
    try {
      const url = await api.qrVisita(v.id);
      if (!mountedRef.current || seq !== seqRef.current) {
        if (url?.startsWith("blob:")) URL.revokeObjectURL(url);
        return;
      }
      setAbierto({ id: v.id, url });
    } catch {
      if (mountedRef.current && seq === seqRef.current) setError("No se pudo cargar el QR. Intente de nuevo.");
    } finally {
      if (mountedRef.current) setQrCargando(null);
    }
  };
  return (
    <div className="visitas-vista">
      <header className="vista-cab">
        <h2>Visitas</h2>
        <p>{Math.max(0, ed.cupos_visitas - ed.cupos_ocupados)} de {ed.cupos_visitas} cupos de visita libres ahora. Una reserva se libera sola si la visita no llega dentro de la tolerancia.</p>
      </header>
      {visitas.length === 0 && <p className="vacio">No hay visitas reservadas para hoy.</p>}
      {error && <p role="alert" className="aviso err">{error}</p>}
      <ul className="visitas">
        {visitas.map((v) => (
          <li key={v.id} className={`v-${v.estado}`}>
            <span className="v-depto">{v.unidad}</span>
            <div><b>{v.nombre}</b><span>{hm(v.desde)} a {hm(v.hasta)} · {ETQ[v.estado] || v.estado}</span></div>
            {v.usa_estacionamiento ? (v.patente ? <Placa valor={v.patente} pequena /> : <span className="sin-pat">Estaciona, sin patente</span>) : <span className="sin-pat">A pie</span>}
            {api && (v.estado === "reservada" || v.estado === "llego") && (
              <button type="button" className="mini" disabled={qrCargando === v.id} onClick={() => verQr(v)} aria-expanded={abierto?.id === v.id}>{abierto?.id === v.id ? "Ocultar QR" : "Ver QR"}</button>)}
            {abierto?.id === v.id && <img className="qr-en-lista" src={abierto.url} alt={`Código QR de ${v.nombre}`} width={140} height={140} />}
          </li>
        ))}
      </ul>
    </div>
  );
}
