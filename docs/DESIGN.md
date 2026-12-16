# Design System: Fachada — Administración Residencial Humana

## 1. Visual Theme & Atmosphere
Una interfaz editorial y arquitectónica pensada para administradores, conserjes y residentes reales. Evita la estética fría genérica azul/pizarra, brillos neón, textos degradados y saturación excesiva; transmite calma, orden documental y materiales cálidos (piedra caliza, lino natural, pino profundo y terracota).

- **Densidad:** Equilibrada (mesa de trabajo clara, aire entre secciones y tablas numéricas tabulares).
- **Profundidad:** Desplazamiento tonal sutil entre lienzo y tarjetas + bordes de baja opacidad y sombras cálidas mínimas en modo claro; anillos finos en modo oscuro.

## 2. Color Palette & Roles (Light & Warm Dark)
- **Lienzo Caliza** (`#F6F4EF` claro / `#141311` oscuro) — Fondo base de trabajo y barra lateral.
- **Superficie Lino** (`#FFFEFA` claro / `#1C1A17` oscuro) — Tarjetas, formularios, cabecera superior y cajón de detalle.
- **Arenisca Suave** (`#EDEAE2` claro / `#26231F` oscuro) — Cabeceras de tabla, chips de estado, áreas secundarias.
- **Tinta Carbón** (`#1C1917` claro / `#F5F2EB` oscuro) — Títulos, cifras clave y cuerpo principal (nunca `#000000` puro).
- **Piedra Cálida** (`#57534E` claro / `#C4BEB2` oscuro) — Etiquetas de apoyo, ayudas y metadatos.
- **Pino Arquitectónico** (`#1B5E4B`, hover `#144839`, suave `#E8F2EE`) — Único acento principal para acciones primarias, sección activa y foco.
- **Semánticos:** Verde musgo (`#15803D`), Ámbar arena (`#B45309` / `#78350F` sobre `#FEF7E6` para avisos y badges *Próximamente · Fase 2*), Terracota (`#A62C2B` para morosidad y alertas).

## 3. Typography Rules
- **Familias:** `Instrument Sans` (pesos `400`, `500`, `600`, `700`) con `tabular-nums` en montos, tablas, patentes y horas. Prohibidos `Inter`, emojis y degradados en encabezados.
- **Jerarquía:** Escala ~1.25 apoyada en peso y tono antes que solo en tamaño; `text-wrap: balance` en títulos y `65ch` máx. en párrafos.

## 4. Motion & Interaction
- Curva `cubic-bezier(0.23, 1, 0.32, 1)` de 140–180 ms solo sobre propiedades GPU (`transform`, `opacity`, `background-color`, `border-color`).
- Retroalimentación táctil discreta (`scale(0.985)` en `:active`) y respeto estricto a `prefers-reduced-motion`.
- Objetivos táctiles mínimos de `40px` (`2.75rem` en botones principales) y contraste WCAG 2.1 AA verificado en ambos temas.
