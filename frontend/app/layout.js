import "@fontsource/instrument-sans/latin-400";
import "@fontsource/instrument-sans/latin-500";
import "@fontsource/instrument-sans/latin-600";
import "@fontsource/instrument-sans/latin-700";
import "./globals.css";

export const metadata = {
  title: "Fachada — administración y comunicaciones de edificios",
  description: "Plataforma residencial para comunicaciones automáticas, gastos comunes, conserjería y gestión comunitaria.",
};
export const viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }) {
  return (<html lang="es"><body>{children}</body></html>);
}
