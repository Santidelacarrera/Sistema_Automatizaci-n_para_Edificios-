export default function manifest() {
  return {
    name: "Fachada — Administración de Edificios",
    short_name: "Fachada",
    description: "Panel de administración de edificios, accesos, visitas, reservas y finanzas.",
    start_url: "/",
    display: "standalone",
    background_color: "#f8fafc",
    theme_color: "#0f172a",
    lang: "es-CL",
    icons: [
      {
        src: "/icon.svg",
        sizes: "any",
        type: "image/svg+xml",
      },
    ],
  };
}
