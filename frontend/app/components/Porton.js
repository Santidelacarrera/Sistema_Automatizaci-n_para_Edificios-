import Placa from "./Placa";
import { BannerProximamente } from "./ui";

const hora = (iso) => new Date(iso).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
const esPatente = (t, fuente) => fuente === "patente" || /^[A-Z]{2}[A-Z0-9]{2}\d{2}$/.test(t) || /^[A-Z]{4}\d{2}$/.test(t) || /^[A-Z]{2,4}\d{2,3}$/.test(t);
const FUENTE = { sticker: "Sticker", patente: "Patente", qr: "Código QR", tag: "Llavero" };

// Qué pasó con esta lectura, en palabras para el guardia o el técnico.
export function explicar(a) {
  const m = a.motivo || "";
  if (a.permitido) return m;
  if (m.startsWith("Esperando")) return `${m}. Pase de nuevo para completar la lectura.`;
  if (m.startsWith("Lectura duplicada")) return "Repetición de la misma lectura: no se volvió a abrir.";
  return m;
}

export default function Porton({ accesos, data }) {
  const dueno = {};
  data.unidades.forEach((u) => u.vehiculos.forEach((v) => { dueno[v.patente] = u.numero; }));
  const total = data.unidades.reduce((s, u) => s + u.vehiculos.length, 0);
  const sticker = data.unidades.reduce((s, u) => s + u.vehiculos.filter((v) => v.sticker).length, 0);
  return (
    <div className="porton-vista">
      <header className="vista-cab">
        <h2>Portón</h2>
        <p>{total} patentes registradas, {sticker} con sticker. Cada lectura muestra si vino del sticker, de la patente o de un código QR, y por qué abrió o no.</p>
      </header>
      <BannerProximamente
        modulo="Control automático de portón y cámaras LPR"
        detalle="El hardware físico en terreno (portón automático, antenas UHF y lectura LPR) queda en pausa para una etapa posterior. Mientras tanto, la automatización de correos, notificaciones, cobranza, conserjería y visitas QR opera con normalidad."
      />
      {accesos.length === 0 && <p className="vacio">Aún no hay lecturas. Cuando un auto pase frente al lector aparecerá aquí.</p>}
      <ol className="pasadas">
        {accesos.map((a) => {
          const tok = a.token || "";
          const tokUp = tok.toUpperCase();
          return (
          <li key={a.id} className={a.permitido ? "pasa" : "niega"}>
            <time>{hora(a.creado)}</time>
            {esPatente(tokUp, a.fuente) ? <Placa valor={tok} estado={a.permitido ? "" : "roja"} /> : <code className="credencial">{tok.length > 8 ? "…" + tok.slice(-8) : (tok || "—")}</code>}
            <span className="res">{a.permitido ? "Abrió" : "No abrió"}</span>
            <span className="det">
              {a.fuente && <span className={`fuente ${a.fuente}`}>{FUENTE[a.fuente] || a.fuente}</span>}
              {a.permitido && dueno[tokUp] ? `Depto ${dueno[tokUp]}` : explicar(a)}
              {" · "}{a.punto}
            </span>
          </li>
          );
        })}
      </ol>
    </div>
  );
}
