# Ticket 02 — Formato DESIGN.md (awesome-design-md) frente a docs/DESIGN_BRIEF.md

Investigado el 2026-11-09. Fuentes primarias: repo de la spec `google-labs-code/design.md` (vía `gh api`), post de Google, repo `VoltAgent/awesome-design-md` (vía `gh api`), docs de Claude Code y archivos locales del repo. No se ejecutó nada de terceros (ni `npx @google/design.md`).

## Veredicto (una línea)

DESIGN.md es una spec alpha de Google Labs (Apache-2.0). La colección de VoltAgent son clones de marcas ajenas y no aporta nada a una marca propia. Nuestro brief ya cubre en prosa 6 de las 8 secciones de la spec. **No convertir el brief ni copiar archivos de la colección.** Como mucho, llevar al bake-off un candidato "DESIGN.md fino" (tokens YAML sacados de `app.css` y un puntero al brief). Lo más probable es que gane el control.

## 1. Origen y dueño del formato

- **Lo define Google Labs, que lo sacó de Stitch.** El post de Google (Cassia Xu, Software Engineer, 21 abr 2026) dice: "Today, we're open-sourcing the draft specification for DESIGN.md". Describe su uso en Stitch así: "DESIGN.md in Stitch lets you export or import your design rules from project to project". Enlaza github.com/google-labs-code/design.md. — https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-design-md/
- **El repo canónico de la spec** es `google-labs-code/design.md`: "A format specification for describing a visual identity to coding agents". Licencia **Apache-2.0**, creado el 2026-04-10, último push el 2026-11-06, ~28,8k estrellas. Su homepage apunta a `https://stitch.withgoogle.com/docs/design-md/specification`. — `gh api repos/google-labs-code/design.md`
- **Es alpha y va a cambiar:** "The DESIGN.md format is at version `alpha`. … Expect changes to the format as it matures." — https://github.com/google-labs-code/design.md/blob/main/README.md (sección Status)
- **Actividad de la spec:** release 0.4.1 el 2026-11-06 ("release: 0.4.1 (#186)"). El 2026-10-16 se aceptaron bloques YAML intercalados ("docs(spec): allow interleaved YAML code blocks"). El contribuidor principal es davideast (19 commits). — `gh api repos/google-labs-code/design.md/commits`
- **VoltAgent no es el dueño, solo lo recoge.** Su README dice: "DESIGN.md is a new concept introduced by Google Stitch" y "Every file follows the Stitch DESIGN.md format with extended sections". — https://github.com/VoltAgent/awesome-design-md (README, "What is DESIGN.md?" y "What's Inside Each DESIGN.md")
- La página de la spec en stitch.withgoogle.com se renderiza por JS: WebFetch solo devolvió el título "Stitch - Design with AI". Por eso uso como fuente el repo de GitHub, que es la homepage que el propio repo declara.

## 2. Estructura y secciones

- **Dos capas:** "A DESIGN.md file contains two parts: human-readable markdown prose and machine-readable YAML design tokens. … The tokens are the normative values; the prose provides context". — google-labs-code/design.md `docs/spec.md:8`
- **Tokens:** van en front matter YAML o en bloques ```yaml``` intercalados, y se fusionan. "Each top-level schema key may be defined at most once". — `docs/spec.md:17-22`
- **Esquema:** `version`, `name`, `description`, `omitted`, `colors`, `typography`, `rounded`, `spacing`, `components`. Las referencias usan la sintaxis `{colors.primary}`. — `docs/spec.md:83-99`, `docs/spec.md:138`
- **Orden de secciones (H2), opcionales pero ordenadas:** "1. Overview (also: "Brand & Style") 2. Colors 3. Typography 4. Layout 5. Elevation & Depth 6. Shapes 7. Components 8. Do's and Don'ts". — `docs/spec.md:142-153`
- **Las secciones desconocidas se toleran:** "Unknown section heading | Preserve; do not error". — `docs/spec.md:412`
- **Dimension solo admite px/em/rem:** "Valid units are: px, em, rem." — `docs/spec.md:125`. Lo mismo en `packages/cli/src/linter/spec-config.yaml:26-29`.
- **Propiedades de componente permitidas:** "backgroundColor, textColor, typography, rounded, padding, size, height, width". Para lo demás: "Unknown component property | Accept with warning | `borderColor`". — `docs/spec.md:374-381`, `docs/spec.md:416`
- **El spec da más peso a la prosa que a los tokens:** "The prose is the most vital part of the specification." y "The token values serve as context and are not rendering instructions." — `PHILOSOPHY.md:21`, `PHILOSOPHY.md:42`
- **Prefiere referencias concretas a adjetivos:** "A specific reference carries more than a list of adjectives … Adjectives describe a region. A specific reference describes a point." — `PHILOSOPHY.md:48-52`
- **Herramienta opcional:** CLI `@google/design.md` (Node/npm) con `lint` (11 reglas, entre ellas `contrast-ratio` WCAG AA y `broken-ref`), `diff`, `export` (Tailwind v3/v4 y DTCG) y `spec`. — README del repo, secciones "CLI Reference" y "Linting Rules"
- **La variante de VoltAgent añade secciones propias** ("Responsive Behavior" y "Agent Prompt Guide"). — README de VoltAgent, tabla de 9 secciones. Pero el archivo real de Notion usa otras: `## Responsive Behavior`, `## Iteration Guide` y `## Known Gaps`, sin "Agent Prompt Guide" (`design-md/notion/DESIGN.md:776,806,816`). El README y los archivos no coinciden del todo.
- **Contenido real de un archivo de la colección:** el de Notion tiene unas 445 líneas de front matter YAML antes de `## Overview` (`design-md/notion/DESIGN.md:446`) y describe la web de Notion, por ejemplo "The homepage opens with **"Meet the night shift."**" (`:448`). Son extracciones de sitios ajenos: "extracted from public websites … We do not claim ownership of any site's visual identity." — README de VoltAgent, sección License

## 3. Cómo lo consumen los agentes

- **La spec no define carga automática.** Solo describe el formato. Su único mecanismo de inyección explícito es el CLI: "`spec` — Output the DESIGN.md format specification (useful for injecting spec context into agent prompts)". — README de google-labs-code/design.md, sección `spec`
- **Según VoltAgent, se copia y se le pide al agente que lo use:** "1. Copy a site's `DESIGN.md` into your project root 2. Tell your AI agent to use it." — README de VoltAgent, "How to Use". Su afirmación de que "any AI coding agent … instantly understands" no se apoya en ningún mecanismo de carga.
- **Claude Code no lo carga solo.** Carga CLAUDE.md o AGENTS.md: "Claude can also read a repository's AGENTS.md files in place of CLAUDE.md". Otro archivo entra solo por import: "CLAUDE.md files can import additional files using `@path/to/import` syntax." — https://code.claude.com/docs/en/memory
- **Hay una alternativa más barata en contexto:** reglas con alcance por ruta. "These conditional rules only apply when Claude is working with files matching the specified patterns." — https://code.claude.com/docs/en/memory (Path-specific rules)
- **Estado local:** el CLAUDE.md del repo no menciona `DESIGN_BRIEF.md`. Solo lo enlaza `README.md:20`: "**Identidad visual:** ver [`docs/DESIGN_BRIEF.md`]". No existe `DESIGN.md` ni `.claude/rules/` (comprobado con `ls`).

## 4. Licencia y actividad de la colección (VoltAgent/awesome-design-md)

- **Licencia MIT** ("Copyright (c) 2026 VoltAgent", `LICENSE:1-3`). Creada el 2026-03-31, último push el 2026-10-28, 126.328 estrellas, 13.980 forks, 305 issues abiertas, no archivada. — `gh api repos/VoltAgent/awesome-design-md`
- **Un solo mantenedor de hecho:** necatiozmen tiene 66 commits; los otros tres contribuidores tienen 1 cada uno. — `gh api .../contributors`
- **Los commits recientes son sobre todo del README y de banners.** "docs: point starter kit banner to getdesign.md/website-starter-kit (#478)" (2026-10-28), "docs: re-add LaunchKit banner" (2026-10-28). El último commit de contenido es "Add new design md's" (2026-10-12). — `gh api .../commits`
- **Tiene un modelo comercial.** "You can request a DESIGN.md for specific website, including private requests delivered exclusively to you." Además, el contenido se está mudando a getdesign.md: "Design system details have been moved to: https://getdesign.md/wired/design-md" (`design-md/wired/README.md`).
- **Tamaño:** 84 archivos `DESIGN.md` en el árbol, de 4.350 a 44.083 bytes, con mediana de 28.368. El README promete `preview.html` y `preview-dark.html` por sitio, pero en el árbol solo hay `DESIGN.md` y `README.md` (84 y 83). — `gh api .../git/trees/main?recursive=1`

## 5. Análisis de brechas: spec frente a docs/DESIGN_BRIEF.md

| Sección de la spec | ¿Lo cubre el brief? | Evidencia |
|---|---|---|
| 1 Overview / Brand & Style | **Sí, y con más detalle que la spec** | `docs/DESIGN_BRIEF.md:10-50` ("We are not a "tool". We are a publication…"), referencias concretas `:207-217`, que es justo lo que pide `PHILOSOPHY.md:48-52` |
| 2 Colors | **Sí en prosa y tablas, sin YAML.** Hay deriva | `:54-82`. `app.css:24` `--paper-tint: #faf7f0` y `app.css:28` `--paper-accent-soft: #e6bc85` no figuran en el brief |
| 3 Typography | **Parcial.** Hay familias y escala; faltan peso, interlineado y tracking por nivel | `:84-104`. La escala usa `clamp()` (`:101-104`, `app.css:38-41`), que no es un Dimension válido (`docs/spec.md:125`: solo px/em/rem) |
| 4 Layout | **Parcial.** Hay IA y escala resumida; faltan max-width, sidebar y padding del shell. Hay deriva en el breakpoint | `:106-109`, `:157-188`. El brief dice "On mobile (<768px)" (`:172`) y el CSS usa `@media (max-width: 880px)` (`app.css:1198`). `--content-max: 1080px`, `--sidebar-w: 240px` y `--shell-pad` (`app.css:53-55`) no están en el brief |
| 5 Elevation & Depth | **No hay sección.** Solo aparece implícito en "Hairlines" | `:281-282`. El CSS sí tiene sombra en la preview card: `0 18px 50px rgba(0, 0, 0, 0.45)` (`app.css:406-408`) |
| 6 Shapes | **Sí** | `:111-114` (`--radius-sm` 3px, `--radius-md` 6px) |
| 7 Components | **Sí en prosa; sin tokens ni estados** (hover/focus/disabled por componente) | `:133-155`. Además, el lenguaje de hairlines (`--rule`, `app.css:56`) necesitaría `borderColor`, que la spec solo acepta "with warning" (`docs/spec.md:416`) |
| 8 Do's and Don'ts | **Sí** | `:190-205` (Anti-patterns), `:273-291` |
| (VoltAgent) Responsive Behavior | Parcial | `:172-173` |
| (VoltAgent) Agent Prompt / Iteration Guide | No | — |

**Lo que tiene el brief y la spec no:** superficies y rutas (`:118-131`), datos de mockup reales (`:219-238`), restricciones funcionales como los `name=`, los hooks JS y las rutas (`:240-256`) y los taglines (`:258-271`). La spec los toleraría como secciones desconocidas (`docs/spec.md:412`), pero no los modela.

**Email:** ni `docs/spec.md` ni `PHILOSOPHY.md` mencionan "email" (`grep -c -i email` = 0 en ambos). El formato no resuelve las restricciones del HTML de email. El brief al menos define los tokens paper para el email (`:72-82`).

### Opciones

1. **Convertir el brief a DESIGN.md: no.** Perdería, o relegaría a secciones "desconocidas", lo más útil para un agente en este repo: IA, restricciones funcionales y mockups. Además, los `clamp()` no caben en el esquema. La propia spec dice que la prosa es lo vital (`PHILOSOPHY.md:21`), y esa prosa ya la tenemos.
2. **Añadir un DESIGN.md fino al lado: solo como candidato del bake-off.** Serían tokens YAML derivados de `app.css` (colores, radios, spacing y tipografías en rem fijos), las 8 secciones en versión corta y un puntero a `docs/DESIGN_BRIEF.md`. A cambio daría el `lint` de contraste WCAG y de referencias rotas. Su `export` (Tailwind/DTCG) no nos sirve: no hay Tailwind ni build, y no hay `package.json` en el repo (comprobado con `ls`). El coste es un segundo archivo que puede desincronizarse, cuando el brief ya se ha desincronizado de `app.css` (ver tabla).
3. **No hacer nada con el formato:** probablemente sea lo mejor, salvo que el bake-off demuestre lo contrario. Lo que sí sale de este análisis, sea cual sea la decisión, es la **deriva entre brief y CSS** (paper-tint, paper-accent-soft, breakpoint 768 frente a 880, sombra de la preview card y medidas del shell). Corregirla queda fuera de este ticket.
4. **Copiar un archivo de la colección: no.** Son sistemas de marcas ajenas, como Notion, WIRED u Oura. Reemplazarían nuestra identidad en vez de describirla.

## 6. Coste de contexto

Estimación de unos 4 bytes por token; no se midió con un tokenizer.

- `docs/DESIGN_BRIEF.md`: 12.282 bytes y 1.834 palabras, unos 3k tokens (`wc -c`, `wc -w`).
- Un archivo de la colección: mediana de 28.368 bytes (unos 7k tokens) y máximo de 44.083 (unos 11k). Por ejemplo, Notion tiene 3.800 palabras y WIRED 2.916.
- Un DESIGN.md fino propio rondaría, según cálculo propio, 1-2k tokens si se apoya en el brief en vez de duplicarlo.
- Un `@import` en CLAUDE.md lo carga en **cada** sesión: "Imports … don't reduce its context cost, because imported files load together with the CLAUDE.md that imports them" (https://code.claude.com/docs/en/memory). Una regla en `.claude/rules/` con `paths:` sobre `subscriptions/templates/**` y `*/static/**` lo cargaría solo al tocar esos archivos (misma página, "Path-specific rules").

## No verificado

- El contenido de la página de la spec en stitch.withgoogle.com (se renderiza por JS). Usé el repo de GitHub, que el propio repo declara como homepage.
- Si Stitch u otras herramientas cargan DESIGN.md automáticamente. Ninguna fuente primaria revisada lo afirma, y el post de Google solo habla de import/export dentro de Stitch.
- La calidad de salida que aporta el formato frente a la prosa del brief. Eso solo lo dirá el bake-off.
- La salida real del linter sobre un DESIGN.md nuestro. No lo ejecuté, por la regla de no correr código de terceros.
- Si las versiones de getdesign.md difieren de las copias de GitHub.
- Los conteos de tokens, que son estimaciones por bytes.

## Preguntas abiertas para el shortlist

1. ¿Merece entrar en el bake-off el candidato "DESIGN.md fino + lint", o basta con que el control incluya un brief corregido (sin deriva frente a `app.css`)?
2. Si entra, ¿cómo se cablea: regla con `paths:` en `.claude/rules/` o `@import` en CLAUDE.md? La primera es más barata en contexto.
3. ¿Aceptamos una dependencia de Node (`npx @google/design.md`), solo en el portátil, por un lint de contraste que también se puede hacer a mano o con otra herramienta?
4. Para los emails, ¿hace falta otro recurso? Este formato no los cubre.
