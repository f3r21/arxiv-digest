# Ticket 03: msitarzewski/agency-agents (agentes de frontend y diseño)

**Veredicto:** casi nada nuevo. Solo **UI Finish-Gate Reviewer** cubre algo que el baseline no tiene: una revisión estética "anti-genérica" con veredicto PASS/HOLD antes de publicar. Merece como mucho una entrada en la comparación. Los demás agentes de diseño duplican lo instalado, son plantillas genéricas de SaaS (Inter, azul `#3b82f6`, tarjetas con hover) que chocan con docs/DESIGN_BRIEF.md, o quedan fuera de alcance. Ningún agente del repo trata el diseño de emails HTML.

Pregunta: ¿aportan los agentes de frontend y diseño de agency-agents algo que no cubran ya los skills y subagentes instalados? La respuesta alimenta la lista corta de 1 a 3 recursos de diseño para la comparación contra el control (DESIGN_BRIEF.md más lo instalado).

Fuentes: los archivos del repo se leyeron con `gh api` en `main` el 2026-11-09. Las rutas `design/...`, `engineering/...` y `testing/...` son de https://github.com/msitarzewski/agency-agents/blob/main/<ruta>.

---

## 1. Metadatos: licencia, actividad e instalación

| Dato | Valor | Fuente |
|---|---|---|
| Licencia | MIT, "Copyright (c) 2025 AgentLand Contributors" | `LICENSE:1-3`; `gh api repos/msitarzewski/agency-agents` → `license.spdx_id = "MIT"` |
| Popularidad | 167 513 estrellas, 27 159 forks, 233 issues abiertas | `gh api repos/msitarzewski/agency-agents` (2026-11-09) |
| Actividad | último push 2026-11-09T00:27Z; ≥100 commits desde 2026-10-09 (la consulta tiene un tope de 100 por página); ≥100 contributors (mismo tope) | `gh api .../commits?since=2026-10-09`, `gh api .../contributors` |
| Actividad en `design/` | arreglos recientes en los ejemplos de código, p. ej. "fix(ui-designer): define the color tokens the components use" (2026-10-18) y "Honor reduced-motion preferences in Whimsy CSS examples" (2026-10-03); UI Finish-Gate Reviewer se añadió el 2026-07-23 (#742) | `gh api .../commits?path=design` |
| Tamaño | 330 archivos `.md` en el árbol; el README dice "230+ Specialized Agents" | árbol `git/trees/main?recursive=1`; `README.md:730` |
| Herramientas destino | **Las dos opciones.** Formato nativo de Claude Code ("The Agency was originally designed for Claude Code. Agents work natively without conversion"), más conversores para Copilot, Gemini CLI, Cursor, Codex, OpenCode, Windsurf, Aider, Kimi, Qwen y otros | `integrations/README.md` (sección Claude Code); `README.md:740-744` |
| Instalación en Claude Code | `./scripts/install.sh --tool claude-code`, que copia a `~/.claude/agents/`, o bien `cp engineering/*.md ~/.claude/agents/`. Se puede filtrar con `--division` o `--agent`. También hay una app de escritorio ("brew install --cask msitarzewski/agency-agents/agency-agents") | `README.md:34-56,95-111`; `scripts/install.sh:15` ("claude-code -- Copy agents to ~/.claude/agents/"), `:862-863` |
| Forma de uso | Invocación por nombre: "Hey Claude, activate Frontend Developer mode and help me build a React component" | `README.md:55-56`; `integrations/claude-code/README.md` |

**Frontmatter:** ninguno de los agentes revisados declara `tools:`, `model:` ni `skills:`. Solo tienen `name`, `description`, `color`, `emoji` y `vibe` (`design/*.md:1-7`; `grep '^tools:'` → 0 coincidencias). Según la documentación de Claude Code, si se omite `tools` el subagente "Inherits every tool available to subagents if omitted", y si se omite `model` usa el del hilo principal. Además, "Claude Code ignores a field it doesn't recognize" (https://code.claude.com/docs/en/sub-agents). En resumen: los agentes no tienen sandbox de herramientas, y los campos `emoji` y `vibe` no tienen efecto. Algunos valores de `color` (`amber`, `indigo`, `"#4DB6AC"`) no están en la lista que acepta la documentación (`red, blue, green, yellow, purple, orange, pink, cyan`), así que, según esa misma regla, Claude Code probablemente los ignora.

## 2. Qué agentes tocan frontend, UI, UX, diseño visual o marca, y qué instruyen

La tabla de la División de Diseño (`README.md:195-210`) lista 10 agentes. Fuera de `design/` hay cuatro relevantes: `engineering-frontend-developer`, `testing-accessibility-auditor`, `testing-evidence-collector` y, como posible candidato de email, `marketing-email-strategist`.

### Agentes con relación directa

- **UI Designer** (`design/design-ui-designer.md`, 13,4 KB)
  - Es un sistema de diseño genérico para SaaS. Sus tokens por defecto incluyen `--color-primary-500: #3b82f6;` y `--font-family-primary: 'Inter', system-ui, sans-serif;` (`:62,78`).
  - Propone tarjetas que se elevan al pasar el ratón: `.card ... &:hover { box-shadow: var(--shadow-md); transform: translateY(-2px); }` (`:173-184`).
  - Usa utilidades al estilo Tailwind: `.md\:grid-cols-3` (`:208`).
  - Los requisitos son genéricos: "**Default requirement**: Include accessibility compliance (WCAG AA minimum) in all designs" (`:26`).
  - Termina remitiendo a "Your detailed design methodology is in your core training" (`:386`). Es decir, no aporta método propio más allá de la plantilla.

- **UX Architect** (`design/design-ux-architect.md`, 16,3 KB)
  - Su fundamento CSS lleva variables con placeholders (`--bg-primary: [spec-light-bg];`, `:69`).
  - Exige "**Default requirement**: Include light/dark/system theme toggle on all new sites" (`:26`) e incluye ~65 líneas de `ThemeManager` en JS (`:214-281`).
  - Supone una infraestructura propia: `cat ai/memory-bank/site-setup.md` (`:315`), "Ready for LuxuryDeveloper implementation" (`:425`) y "Your detailed technical methodology is in `ai/agents/architect.md`" (`:482`). Ninguna de esas rutas existe en el repo (búsqueda en el árbol: 0 coincidencias).

- **Brand Guardian** (`design/design-brand-guardian.md`, 11,6 KB)
  - Cubre estrategia de marca: "Develop brand strategy including purpose, vision, mission, values" (`:22`).
  - Pide como requisito por defecto "**Default requirement**: Include brand protection and monitoring strategies" (`:26`), lo que incluye estrategia de marcas registradas ("Trademark Strategy", `:253`).
  - Su plantilla CSS está vacía (`--brand-primary: [hex-value];`, `:91`). Termina de nuevo con "refer to ... your core training" (`:322`).

- **UI Finish-Gate Reviewer** (`design/design-ui-finish-gate-reviewer.md`, 9,0 KB)
  - Se define así: "You do not redesign for taste. You find where an implementation has become generic, prove it with product-specific evidence, and set a pass/fail gate" (`:15-18`).
  - Pide un "Design Contract" con los campos "First-read object", "Density decision", "Forbidden defaults" y "Finish evidence" (`:110-123`).
  - Revisa "at desktop and mobile sizes" (`:52`) y prohíbe explícitamente "gradients, glass effects, giant rounded cards, or animation just to make an interface feel designed" (`:76-77`).
  - Devuelve "**HOLD** when critical findings remain; do not soften a hold into a vague list of 'nice-to-haves'" (`:56-57`).
  - Menciona el catálogo opcional UIZZE (`:7-10,44-45`).
  - Sus ejemplos se centran en dashboards, onboarding SaaS y pantallas de operaciones (`:169-200`), no en páginas editoriales.

- **Whimsy Injector** (`design/design-whimsy-injector.md`, 16,4 KB)
  - Propone "Develop Easter eggs and hidden features", "Design gamification systems" (`:24-25`) y un estilo `.progress-celebration` (`:175-176`).
  - Su microcopy de ejemplo: "Your email looks a bit shy – mind adding the @ symbol?" (`:221`).

- **Persona Walkthrough Specialist** (`design/design-persona-walkthrough.md`, 16,8 KB)
  - Simula a un usuario recorriendo la página, pliegue a pliegue, con capturas de 390x844 ("Capture the first stable screenshot after full render (390x844 viewport)", `:166-167`).
  - Evalúa con LIFT, Cialdini ("Social Proof, Authority, Scarcity", `:30`) y Fogg, con orientación a CRO (`:3`).
  - Avisa de sus límites: "This produces qualitative simulation, not statistical evidence" (`:51`).

- **UX Researcher** (`design/design-ux-researcher.md`, 13,0 KB): plantillas de estudios con usuarios reales ("Usability Testing Session Guide", "Session Structure (60 minutes)", `:123-132`).

- **Frontend Developer** (`engineering/engineering-frontend-developer.md`, 11,0 KB)
  - Centrado en SPA: "Build responsive, performant web applications using React, Vue, Angular, or Svelte" (`:30`). Su ejemplo es un componente React/TSX con `@tanstack/react-virtual` (`:66-70`), y su plantilla dice "**Styling**: [Tailwind/CSS Modules/Styled Components approach]" (`:188`).
  - Incluye una sección sin relación con el resto, "Editor Integration Engineering" ("Build editor extensions with navigation commands (openAt, reveal, peek)", `:21-27`).

- **Accessibility Auditor** (`testing/testing-accessibility-auditor.md`, 16,2 KB)
  - Exige WCAG 2.2 AA y "**Default requirement**: Every audit must include both automated scanning AND manual assistive technology testing" (`:22,26`).
  - Pide "Verify screen reader compatibility (VoiceOver, NVDA, JAWS)" y "Test with real assistive technology, not just markup validation" (`:29,53`).
  - Sostiene que "A green Lighthouse score does not mean accessible" (`:57`).

- **Evidence Collector** (`testing/testing-evidence-collector.md`, 8,9 KB)
  - Su primer paso "ALWAYS RUN FIRST" es `./qa-playwright-capture.sh http://localhost:8000 public/qa-screenshots` (`:41-44`), un script que no existe en el repo (0 coincidencias en el árbol).
  - Hace un grep de "luxury\|premium\|glass\|morphism" (`:50`), lo que sugiere que se escribió para otro proyecto.

### Fuera de alcance (no son de diseño de interfaz)

- **Image Prompt Engineer**: prompts para Midjourney, DALL-E y Stable Diffusion (`README.md:207`).
- **Inclusive Visuals Specialist**: imágenes y vídeo generados por IA (`README.md:208`).
- **Visual Storyteller**: narrativa multimedia (`design/design-visual-storyteller.md:3`).

### Email

- Ningún agente trata la maquetación o el renderizado de emails HTML.
- Los 10 archivos de `design/` solo mencionan "email" una vez, en el microcopy de Whimsy citado arriba (`grep -i "email|outlook|mso"` sobre `design/*.md`).
- **Email Intelligence Engineer** trata otra cosa: "extracting structured, reasoning-ready data from raw email threads" (`engineering/engineering-email-intelligence-engineer.md:3`).
- **Email Marketing Strategist** cubre segmentación, ciclo de vida y entregabilidad. Sobre renderizado solo dice "Send test emails across clients (Gmail, Outlook, Apple Mail)" (`marketing/marketing-email-strategist.md:3,149`).

## 3. Tabla de solapamiento

Baseline consultado:
- `~/.claude/agents/a11y-auditor.md`, `pilot-runner.md`, `matt-reviewer.md` y `matt-implementer.md`.
- `prototype/UI.md` (`~/.claude/plugins/cache/mattpocock/mattpocock-skills/1.3.1/skills/engineering/prototype/UI.md`).
- `brainstorming/visual-companion.md` (`~/.claude/plugins/cache/superpowers-marketplace/superpowers/6.2.0/skills/brainstorming/visual-companion.md`).
- `canvas-design/SKILL.md` (`~/.claude/skills/synced/.../canvas-design/SKILL.md`).
- `artifact-design` y `artifact-diagramming` vienen empaquetados en Claude Code y no están en disco. Solo hay constancia de ellos en `~/.claude/cache/changelog.md:2914` ("the bundled artifact-design skill now asks Claude for plain, direct prose"). Su contenido no está verificado.

| Agente de agency-agents | Lo más parecido instalado | Marca | Detalle |
|---|---|---|---|
| UI Finish-Gate Reviewer | matt-reviewer (revisa código en dos ejes, Standards y Spec: "Review one pull request or diff ... on both axes, Standards and Spec", `matt-reviewer.md:3`); pilot-runner (usabilidad a ciegas) | **aporta**: revisión de especificidad visual antes de publicar, con "Design Contract", "Forbidden defaults" y PASS/HOLD revisado en escritorio y móvil | Ningún subagente instalado juzga si la UI "could belong to any SaaS" (`:213`). Parte de su lista de prohibiciones ya está en `docs/DESIGN_BRIEF.md:190-205` (anti-patterns). Lo nuevo es el formato de *gate* y la exigencia de evidencia por estado y viewport. |
| UI Designer | prototype (UI.md: "several radically different UI variations", `:3`); DESIGN_BRIEF.md (tokens propios: paleta "Charcoal Ember", serif Georgia) | **duplica**, y además choca con el brief | Sus tokens por defecto (Inter, azul, tarjetas con hover) contradicen "❌ Sans-serif everywhere" y "❌ Big CTAs in saturated red/green/blue" (`docs/DESIGN_BRIEF.md:192,203`). |
| UX Architect | codebase-design, DESIGN_BRIEF.md | **duplica**; además depende de archivos `ai/memory-bank/*` que no existen | Su toggle de tema obligatorio en "all new sites" (`:26`) es una decisión de producto que el brief no pide. |
| Brand Guardian | DESIGN_BRIEF.md (la marca ya está definida: "The brand is editorial", `:5`); superpowers:brainstorming | **duplica** | Se orienta a crear una marca desde cero, incluida la parte legal de marcas registradas. Aquí la marca ya existe. |
| Frontend Developer | matt-implementer, core-coding-standards | **duplica**, con un stack equivocado | Supone React/Vue/Angular y Tailwind; este repo usa Jinja2 y CSS plano. |
| Accessibility Auditor | a11y-auditor ("Runs the repo's own axe or Storybook a11y checks", `a11y-auditor.md:3`) | **aporta en parte**: checklist manual (teclado, zoom al 200/400 %, reduced-motion, forced-colors) sin depender de tooling del repo | En este repo no hay axe, Storybook ni Playwright (`grep` del repo: solo aparece `tools/build_og_image.py:4`, que dice "No depende de Playwright"), así que el paso 2 de a11y-auditor no tiene nada que ejecutar. El ítem de lectores de pantalla reales (VoiceOver/NVDA/JAWS, `:29`) no lo puede hacer un agente de texto. |
| Persona Walkthrough | pilot-runner ("Rehearse a usability pilot blind ... in a headless browser", `pilot-runner.md:3`) | **duplica en parte**; añade lentes de CRO (LIFT, Cialdini) | Las palancas de Cialdini (Social Proof, Scarcity) empujan hacia lo que el brief prohíbe ("❌ 'Trusted by 10,000+ companies' social proof rows", `docs/DESIGN_BRIEF.md:199`). |
| Evidence Collector | pilot-runner (Playwright MCP con capturas) | **duplica** | Depende de `qa-playwright-capture.sh`, que no existe. |
| UX Researcher | ninguno equivalente (pilot-runner simula; este agente prepara estudios con personas reales) | aporta plantillas, pero fuera del objetivo | No sube la calidad del output visual. |
| Whimsy Injector | ninguno | aporta, pero **en contra del brief** | Celebraciones y gamificación frente a "❌ Confetti / celebration animations on confirm" (`docs/DESIGN_BRIEF.md:205`). |
| Visual Storyteller, Image Prompt, Inclusive Visuals | canvas-design (arte estático .png/.pdf) | fuera de alcance | Sirven para imágenes y vídeo, no para maquetar HTML o CSS. |
| Email Marketing Strategist, Email Intelligence | ninguno | fuera de alcance | Estrategia de CRM y parseo de MIME. No tratan plantillas HTML de email. |

## 4. ¿Subirían la calidad en una página editorial Jinja + CSS o en un email HTML?

- **Página editorial:** solo es plausible con UI Finish-Gate Reviewer, y como **revisor después de implementar**, no como diseñador. Su contrato de diseño y sus prohibiciones encajan con el problema que el brief intenta evitar ("generic AI startup", `docs/DESIGN_BRIEF.md:192`). Hay dos dudas:
  - Sus ejemplos y su vocabulario están pensados para producto/SaaS (dashboards, tablas) y no para lectura larga en serif.
  - Necesita capturas reales en escritorio y móvil. Sin `tools:` hereda todas las herramientas, pero el repo no tiene Playwright. Habría que dárselo, por ejemplo con el MCP que ya usa pilot-runner.
- **Los agentes de diseño "generadores"** (UI Designer, UX Architect, Brand Guardian, Frontend Developer) probablemente **empeorarían** el resultado frente al control. Sus defaults (Inter, azul, tarjetas con hover, React/Tailwind, toggle de tema obligatorio) contradicen DESIGN_BRIEF.md. Esto es una inferencia a partir del texto de los archivos; no se ha probado.
- **Email HTML:** ninguno aporta. No hay instrucciones sobre maquetación con tablas, CSS en línea, Outlook o modo oscuro en clientes de correo (ver sección 2, "Email").

## 5. Coste de contexto

Estimación: bytes / 4 ≈ tokens. Es una aproximación, sin tokenizer.

- **Siempre cargado en el hilo principal:** la `description` de cada subagente instalado. La documentación dice "Those descriptions take up context, so keep them short" y avisa al arrancar si el total supera 15 000 tokens (https://code.claude.com/docs/en/sub-agents).
  - Cada descripción de estos agentes ocupa unos 35-75 tokens. Los 4 o 5 relevantes suman unos 250 tokens.
  - Si se instalara todo con `install.sh --tool claude-code` (más de 230 agentes, `README.md:730`), la cuenta sería de miles de tokens en cada sesión de cada proyecto, porque `~/.claude/agents/` aplica a "All your projects".
- **Al invocarlo:** el cuerpo completo pasa a ser el system prompt del subagente ("The body becomes the system prompt ... not the Claude Code system prompt", misma fuente). Este coste no recae en el hilo principal.
  - UI Finish-Gate Reviewer: ~2,2 k tokens.
  - UI Designer: ~3,4 k.
  - UX Architect: ~4,1 k.
  - Brand Guardian: ~2,9 k.
  - Frontend Developer: ~2,8 k.
  - Accessibility Auditor: ~4,1 k.
  - Persona Walkthrough: ~4,2 k.
  - Whimsy Injector: ~4,1 k.
  - Como comparación, los subagentes instalados ocupan 1,6-2,4 KB cada uno (≈400-600 tokens): `wc -c ~/.claude/agents/{a11y-auditor,pilot-runner,matt-reviewer,matt-implementer}.md`.

## 6. Qué no se ha verificado

- El contenido de **artifact-design** y **artifact-diagramming**: vienen empaquetados en el binario de Claude Code, sin archivo en disco. La comparación con ellos se basa solo en su nombre y en la línea del changelog.
- La calidad real de los resultados: no se ha ejecutado ningún agente (prohibido por las reglas de esta tarea). Todo lo que se dice sobre "subiría o bajaría la calidad" es inferencia a partir del texto de las instrucciones.
- El contenido del catálogo UIZZE (https://uizze.com) y si sirve para páginas editoriales.
- Si Claude Code acepta sin problemas nombres con espacios (`name: UI Designer`). La documentación solo limita la longitud a 256 caracteres y prohíbe `:`, sin más restricciones explícitas.
- Si `install.sh` modifica algo más que copiar archivos (por ejemplo, la configuración de otras herramientas): solo se leyeron las líneas de destino de claude-code (`scripts/install.sh:15,862-863`).
- Los cuerpos completos de UX Researcher, Visual Storyteller, Image Prompt e Inclusive Visuals: solo se leyeron sus títulos y frontmatter.

## 7. Preguntas abiertas

1. ¿Merece UI Finish-Gate Reviewer una entrada en la comparación como *revisor* (después de implementar con el control), y no como generador? Si sí, haría falta un adaptador local: añadir `tools:` y el MCP de Playwright, y fijar `model:`.
2. ¿Sería mejor copiar solo la plantilla "Design Contract" y la regla "Forbidden defaults" a DESIGN_BRIEF.md o a un skill propio? Saldría más barato que instalar el agente. La licencia MIT lo permite con atribución.
3. Para auditar accesibilidad sin axe en el repo: ¿conviene ampliar a11y-auditor con la checklist manual de Accessibility Auditor (zoom, forced-colors, reduced-motion) en lugar de instalar el agente de terceros?
