# Ticket 05 — ¿Qué fuente de diseño da el mejor output para este stack?

Fecha: 2026-11-09. Pregunta: elegir entre (a) code-first guiado por `docs/DESIGN_BRIEF.md`, (b) Claude Design → handoff → código, (c) Figma → Figma MCP → código, para las páginas web (Jinja2 + CSS plano), las páginas de cuenta y el email (`digest/templates/digest.html`). Esto alimenta la decisión de qué recursos de diseño de IA adoptar (de 1 a 3, o ninguno), y el criterio es la calidad del output.

## Veredicto (una línea)

Para la web, conviene usar code-first por defecto y reservar Claude Design para exploraciones de dirección visual o superficies nuevas, sin tratar su handoff como código para mergear. El email debe ser solo code-first. Figma no se adopta mientras no haya un archivo Figma ni un diseñador que trabaje en él.

---

## Hallazgos

### 1. Experiencia del repo con (b) Claude Design

**La web actual ya salió de un handoff de Claude Design, y la identidad visual resultante es fuerte.**
- `git show 5c1c006` (2026-05-20), `feat(ui): integrar handoff de Claude Design - layout asimetrico Stratechery`: "Handoff de Claude Design via 'The Daily Abstract.zip' … Bundle incluye 7 HTMLs standalone + screenshots + README de 30KB con instrucciones explicitas de integracion. README es la autoridad — lo segui paso a paso."
- `docs/FRONTEND_REVIEW.md:15`: "**Visual identity is genuinely strong** — editorial direction is consistent, type rhythm is intentional, the cream-on-charcoal preview card is the visual hero the brief asks for".
- `docs/DESIGN_BRIEF.md:255-256`: "optimize for **layout, type scale, color use, hierarchy, spacing, mood** — don't optimize for HTML/CSS purity. We'll refactor." El brief da por hecho que el output de Claude Design es una referencia que después se reescribe, y que no se mergea tal cual.

**La integración fue una reescritura total y dejó bugs. Ninguno era de diseño: todos venían de los artefactos del handoff.**
- `git show --stat 5c1c006`: "12 files changed, 2956 insertions(+), 1326 deletions(-)", con `app.css` reescrito por completo ("~1620 lineas") y `app.js` también reescrito.
- `docs/FRONTEND_REVIEW.md:9`: "`app.js` declares `const form` twice (L201, L208) — this is a hard `SyntaxError` at parse time. The entire script never executes". Se corrigió en `1535db0`: "presets/search/chips/cap-sync/sidebar-nav … estaban TODOS rotos en produccion".
- `docs/FRONTEND_REVIEW.md:10`: "`href="Landing Page.html"` (the design-handoff filename) instead of `/`".
- `docs/FRONTEND_REVIEW.md:11`: "the entire `.tweaks-panel` design-time scaffolding (~180 lines, ~5 KB) is still in `app.css`". Se eliminó en `73b98c5`: "-182 lineas en app.css".
- `docs/FRONTEND_REVIEW.md:14`: "`_digest_preview.html` has diverged from the new design system".
- Los datos mock del diseño siguen hoy en producción: `subscriptions/static/app.js:221` `const SAMPLE_EDITIONS = [`. Así lo describía `5c1c006`: "SAMPLE_EDITIONS mock data (Fase 2: conectar a backend real)".

**Slides: visual excelente en el primer intento, datos inventados y tres rondas de iteración.**
- `docs/SLIDES_FEEDBACK.md:12-15`: "Las slides están **visualmente excelentes** — la composición, el tipo, el restraint editorial, la grilla, todo bien. **Los datos están inventados** en varios lugares porque no tuviste acceso al ARCHITECTURE.md / Dockerfiles reales."
- `docs/SLIDES_FEEDBACK_INLINE.md:9-10`: "Acá va todo el contenido inline ya que no tenés acceso al repo." Claude Design no podía leer el repo, a pesar de que el prompt pedía "leé estos archivos primero" (`docs/CLAUDE_DESIGN_SLIDES_PROMPT.md:19-29`).
- `docs/SLIDES_V3_FEEDBACK.md:11-22`: las correcciones de datos de la v2 "quedaron perfectas". El problema que quedaba era de diseño: slide 6 con "Wireframes con rect dummy + buttons placeholder se ven 'demo deck de 2014'" (`:33-35`) y "Sin jerarquía" (`:37`).
- `git show 721dd7f`: la v1 se integró parcheando el output con un script ("Transformaciones aplicadas via tools/build_slides.py … services renamed a los reales").
- `git show --stat 4f5dab8`: el mismo commit del feedback v2 borró las slides integradas ("subscriptions/static/slides/index.html | 1556 ------"). En el historial no hay ningún commit posterior que integre la v2 o la v3. La ruta quedó colgando: `subscriptions/main.py:151-163` todavía redirige `/slides` a `/static/slides/index.html`, que ya no existe. No verifiqué el 404 en runtime.

**El email fue code-first y no pasó por Claude Design.**
- `git log -- digest/templates/digest.html` → `2724ff5`, `6a61ee6`, `7c11197`, `e8917aa`. Ninguno menciona un handoff.
- `docs/EMAIL_AUDIT.md:4`: "Prioridad: **compatibilidad first** (Gmail/Outlook/Apple Mail). Inline styles, tables, cream light, no CSS moderno."
- `git show e8917aa`: la iteración visual del email ("menos colorido todo") fue un diff de 14+/14− en tres templates. Fue barata porque se hizo directo en el código.
- `digest/templates/digest.html:11,23`: el template usa `<table role="presentation" …>` con estilos inline y no tiene `var(--…)` ni `<style>` (verificado con grep: 0 coincidencias).

### 2. Docs oficiales: Claude Design y el handoff a Claude Code

- Lanzamiento el 2026-04-17, en research preview. Del anuncio: "Claude packages everything into a handoff bundle that you can pass to Claude Code with a single instruction." https://www.anthropic.com/news/claude-design-anthropic-labs
- Estado actual: "Claude Design is available on Free, Pro, Max, Ultra, Team, and Enterprise plans, and it's on by default." Además: "The standalone version at claude.ai/design closes on December 14, 2026." (El zip del flujo que usó el usuario venía de esa versión standalone.) Las exportaciones son "Download as .zip", "Export as standalone HTML", PDF, PPTX, y "Handoff to Claude Code" con las opciones "Send to local coding agent" / "Send to Claude Code Web". https://support.claude.com/en/articles/14604416-get-started-with-claude-design
- El artículo reconoce sus limitaciones: "Claude Design doesn't have version history yet." No dice qué contiene exactamente el bundle de handoff. (misma URL)
- Ida y vuelta desde Claude Code: "Use /design-sync to pull in your design system"; con `/design` se puede "import a design into your codebase" o "turn code into a live prototype". El handoff "continues from your existing work instead of starting over from a screenshot." https://claude.com/blog/claude-design-stays-on-brand-for-daily-work
- `/design-sync` está pensado para sistemas de componentes: "If your design system already exists as React components, run /design-sync in Claude Code. It reads your tokens and components directly, and works best for product design systems in code." No menciona CSS plano ni plantillas de servidor. https://support.claude.com/en/articles/14604397-set-up-your-design-system-in-claude-design
- `/design` desde Claude Code: "Claude drafts the design as artboards on one canvas and publishes the canvas as a Claude Design artifact … You can export each artboard as PNG or PDF." Requiere "Claude Code v2.1.265 or later". El skill de diseño de los artifacts "looks for an existing design system in your project", por ejemplo en "the project's CLAUDE.md or a theme file". https://code.claude.com/docs/en/artifacts
- **Email:** ninguna de las páginas oficiales de Claude Design consultadas menciona el email HTML como output soportado (no encontrado).

### 3. Docs oficiales: Figma MCP

- **Output por defecto:** "By default, the output is React and Tailwind." Se puede configurar por prompt: "Generate my Figma selection in plain HTML and CSS." https://developers.figma.com/docs/figma-mcp-server/tools-and-prompts/
- **Hace falta un archivo:** "You can only use the MCP server with Figma files you already have access to", y el link tiene que apuntar a un archivo Figma Design, FigJam o Make. https://developers.figma.com/docs/figma-mcp-server/rate-limits-access/ Además, con el servidor remoto `get_design_context` exige el link a un frame o capa: "Prompting with your current selection only works with the desktop server." (tools-and-prompts)
- **Planes y asientos:** el servidor remoto `https://mcp.figma.com/mcp` es el "recommended" y está disponible en "All plans". El de escritorio "requires a Dev or Full seat on a Professional, Education, Organization, Government, or Enterprise plan." Escribir en el canvas requiere "a Full seat to write outside your drafts" y "will eventually become a usage-based paid feature". https://help.figma.com/hc/en-us/articles/32132100833559
- **Límites:** con View o Collab seat, "Up to 20 per month". Con Full/Dev seat en Professional, "Up to 200 per day, 10 per minute". (rate-limits-access) Un resultado de búsqueda citaba 6 por mes; la página oficial que leí dice 20.
- **Sin archivo previo:** `generate_figma_design` "Sends the live UI of your web apps and sites to Figma as design layers". En cambio, con `html_to_figma` "the layers don't use your components, libraries, or variables". (tools-and-prompts) Esto permite capturar el sitio actual en Figma, pero no aporta diseño nuevo.
- **Code Connect**, que según Figma mejora la fidelidad, está "Available on a Dev or Full seat" en "the Professional, Organization, and Enterprise plans". No menciona Jinja. https://developers.figma.com/docs/code-connect/

### 4. Restricciones del HTML de email (fuente primaria: datos de caniemail.com, `api/data.json`, last_update 2026-09-16)

- `css-variables`: Outlook Windows 2003–2019 = `n`. Gmail desktop webmail = `n #1` (la nota de la página dice "The var() function is supported, but not the variable declaration"). https://www.caniemail.com/features/css-variables/
- `css-display-flex` y `css-display-grid`: Outlook Windows 2007–2019 = `n`. https://www.caniemail.com/features/css-display-grid/
- `html-style` (`<style>`): Gmail desktop webmail = `a` (parcial) y Outlook Windows 2007–2019 = `a`.
- Consecuencia: los tokens `--paper-*` de `DESIGN_BRIEF.md:75-82` no sirven como variables CSS en el email. El output React+Tailwind de Figma MCP y el HTML/CSS de navegador de Claude Design tienen que reescribirse a tablas con estilos inline, que es justamente lo que ya hace `digest.html`.

---

## Recomendación por superficie

### Web pública y páginas de cuenta (Jinja2 + `app.css`)

**Por defecto: (a) code-first**, con `docs/DESIGN_BRIEF.md` y los tokens de `app.css` como sistema.
- Por qué: el sistema visual ya existe en código y la revisión lo calificó como fuerte (`FRONTEND_REVIEW.md:15`). Todos los defectos del ciclo (b) aparecieron al integrar, no al diseñar (`FRONTEND_REVIEW.md:9-14`, `app.js:221`). Trabajar code-first evita reescribir 2956 líneas por cada iteración.
- **Usar (b) Claude Design solo para divergir**, por ejemplo cuando cambia la dirección visual o aparece una superficie sin precedente (`/archive`, un rediseño de `/manage`). Las dos veces que el repo usó (b), el output visual fue bueno al primer intento (`SLIDES_FEEDBACK.md:12`, `FRONTEND_REVIEW.md:15`). El handoff se trata como referencia visual: el brief ya lo dice ("We'll refactor", `DESIGN_BRIEF.md:256`). Antes de integrar, la checklist debería cubrir quitar el scaffolding de herramientas (tweaks, `data-screen-label`), los datos mock y los nombres de archivo usados como `href`, y verificar que los `name=`/IDs de `DESIGN_BRIEF.md:240-253` sigan presentes.
- **Qué cambia la decisión:** (1) si se busca un rediseño completo, (b) pasa a ser el primer paso; (2) si `/design` desde Claude Code demuestra que lee el repo y respeta `app.css`, se corrige el problema de "no tenés acceso al repo" y (b) gana peso. Hoy eso no está verificado para CSS plano, porque `/design-sync` "works best" con componentes React; (3) si aparece un diseñador que trabaja en Figma, ver (c).

### Email (`digest.html`, confirmación, reply)

**Solo (a) code-first.**
- Por qué: ninguna de las dos herramientas documenta soporte para email (no encontrado). Figma da React+Tailwind por defecto, y Claude Design produce HTML de navegador. Los datos de caniemail muestran que variables, flex y grid no funcionan en Outlook Windows. El repo ya iteró el email code-first con diffs chicos (`e8917aa`).
- **Qué cambia la decisión:** solo si se quiere explorar un layout de email muy distinto. En ese caso, Claude Design sirve para un mock estático (PNG/HTML) y la traducción a tablas inline se hace a mano. Nunca se integra el HTML del mock.

### (c) Figma → MCP

**No adoptar por ahora.** El MCP necesita un archivo Figma existente con un link a un frame. Sin ese archivo, el único camino es capturar el sitio actual a Figma y volver a traerlo, un ida y vuelta que no agrega calidad de diseño. El output por defecto (React+Tailwind) no coincide con este stack, Code Connect no menciona Jinja, y con View/Collab seat el límite es de 20 llamadas por mes.
- **Qué cambia la decisión:** que exista un archivo Figma mantenido por una persona con Full/Dev seat en un plan pago. Aun así, para la web habría que pedir "plain HTML and CSS" y mapear a mano a los tokens de `app.css`.

---

## Qué no se verificó

- El contenido real de un bundle de handoff de Claude Design: los zips (`_design_handoff/`, `_design_handoff_slides/`) están en gitignore y no están en el working tree. Las docs oficiales no detallan su contenido.
- Si `/design` o `/design-sync` funcionan bien con un repo de Jinja + CSS plano, sin componentes React. No lo probé.
- Si el usuario tiene algún archivo Figma de este producto, ni qué plan o asiento de Figma tiene. No tuve acceso al MCP de Figma.
- La afirmación "valido en Gmail/Outlook/Apple Mail" de `7c11197`: no encontré en el repo evidencia de cómo se validó (Litmus, envíos reales u otro método).
- Si `/slides` da 404 en producción: lo inferí del código y del historial, no lo probé.
- Los datos de soporte de caniemail para Outlook "new" o Outlook web (solo extraje Outlook Windows y Gmail desktop).

## Preguntas abiertas

1. ¿Las slides v2/v3 se usaron desde la URL de Claude Design en vez del repo? Eso explicaría por qué nunca se integraron.
2. ¿Hay una superficie concreta próxima (archive, manage) que justifique una ronda divergente con (b), o el trabajo pendiente es incremental?
3. ¿Se quiere que `SAMPLE_EDITIONS` (mock en producción) y la ruta `/slides` colgando se traten como deuda del ciclo (b)? Queda fuera del alcance de este ticket.
