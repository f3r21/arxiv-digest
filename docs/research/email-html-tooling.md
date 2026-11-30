# Ticket 04: herramientas y guías de HTML email para el pipeline Jinja de digest

Fecha: 2026-11-09. Fuentes primarias: docs oficiales, repos de GitHub (`gh api`), PyPI JSON y el dataset de caniemail (`/api/data.json`, `last_update_date` 2026-09-16). No se instaló ni ejecutó nada de terceros.

## Veredicto

Ninguna herramienta aporta memoria en runtime si se compila en build-time. La mejor relación calidad/riesgo es **no adoptar herramienta: usar caniemail como checklist y Cerberus como esqueleto de referencia**. **MJML en build-time** queda como segundo candidato para el bake-off. Inky v2 es el más prometedor en el papel, pero hoy está en beta.

## Hechos del repo (punto de partida)

- El render ocurre en runtime, por suscriptor y con Jinja: `digest/email_sender.py:32` `_env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)))`; `digest/email_sender.py:85` `html_body = _env.get_template("digest.html").render(**context)`.
- Dependencias: `digest/requirements.txt` solo tiene `jinja2==3.1.4` además de feedparser/requests/schedule/pyyaml/itsdangerous. No hay inliner ni compilador de email.
- La imagen es `python:3.11-slim` y copia `templates` tal cual (`digest/Dockerfile`: `COPY templates ./templates`). Un HTML precompilado y commiteado no cambia nada en el contenedor.
- Límite de memoria de digest en prod: `docker-compose.prod.yml:91` `memory: 100M` (reserva de 50M en `:93`).
- La plantilla actual está hecha a mano con tablas e inline styles. Tiene `{% for %}` entre `<tr>` dentro de `<table>` (`digest/templates/digest.html:69` `{% for p in papers[1:] %}`) y Jinja dentro de un atributo `style` (`digest.html:71` `style="padding:22px 40px 22px 40px;{% if not loop.last %}border-bottom:1px solid #e2dccd;{% endif %}"`). Ambos casos son el punto frágil de cualquier compilador.
- **EMAIL_AUDIT está desactualizado respecto del digest.** Sus 6 issues (`docs/EMAIL_AUDIT.md:40-52`) ya están resueltos en la plantilla: tildes ("números", `digest.html:36`), view-in-browser (`digest.html:10-18`, `:103-107`), `authors_short` (`email_sender.py:40-46`), read time (`digest.html:36`) y weekday (`email_sender.py:71`). El span `me-issue-wrap` ya no existe (grep vacío). `listener/templates/reply.html` ya existe aunque el audit lo marque CRITICAL (`EMAIL_AUDIT.md:13`). Lo que el audit deja abierto es **dark mode**, que puso fuera de alcance: `EMAIL_AUDIT.md:80-81` "Dark mode @media query — usuarios con Apple Mail dark mode ven cream forced. Trade-off conciente".
- Restricción de diseño: `EMAIL_AUDIT.md:4-5` "compatibilidad first (Gmail/Outlook/Apple Mail). Inline styles, tables, cream light, no CSS moderno."

## Datos de caniemail aplicados a la plantilla actual

Fuente: https://www.caniemail.com/api/data.json (repo MIT: https://github.com/hteumeuleu/caniemail/blob/master/LICENSE, `README.md:76` "MIT Licence"; último push 2026-09-16).

- **Dark mode en Gmail no es controlable con CSS.** `@media (prefers-color-scheme)` = `n` en Gmail webmail, iOS y Android, y en Outlook Windows (https://www.caniemail.com/features/css-at-media-prefers-color-scheme/, probado por última vez 2023-03). Sí funciona en Apple Mail macOS/iOS y en Outlook.com/apps con la nota "data-ogsc ... are added when viewing an email in dark mode".
- **Meta `color-scheme`:** Gmail iOS/Android `a`, con la nota "Only the value `light only` is supported"; Apple Mail macOS `y` (https://www.caniemail.com/features/html-meta-color-scheme/, actualizado 2026-09). Implicación: la única palanca para Gmail apps es forzar claro, lo que encaja con el "cream forced" del audit.
- **Badges con `display:inline-block`** (`digest.html:50`, `:77`): Outlook Windows `a`, con la nota "Only supports `display:none` (but not on `<img>`)" (https://www.caniemail.com/features/css-display/).
- **`margin`** en `<h2>`/`<hr>`/`<p>` (`digest.html:45-47`): Outlook Windows `a`, con las notas "Negative values are not supported", "Not supported on `<span>` and `<body>`" y "`auto` value is not supported" (https://www.caniemail.com/features/css-margin/).
- **`max-width`** (`digest.html:23`): Outlook Windows `a`, "Only works on `<table>` elements" (https://www.caniemail.com/features/css-max-width/). La plantilla lo usa sobre `<table>` con `width="600"`, así que es correcto.
- **`<style>`:** Gmail webmail `a`, "Not supported inside the `<body>`" y "The size of the `<style>` tag is limited to 16 KB"; Gmail apps "Not supported with non Google accounts" (https://www.caniemail.com/features/html-style/). Esto justifica el inline actual.
- **`<picture>`** (usado para imágenes dark en Maizzle): Gmail `n`, "`<picture>` and `<source>` tags are replaced by `<u></u>` tags" (https://www.caniemail.com/features/html-picture/).
- **Limitación de la fuente:** muchas entradas tienen fecha de prueba de 2019 a 2023 (por ejemplo `css-display-none` 2019-02 y `css-margin` 2019-10), aunque el dataset se actualizó en 2026-09.

## Hallazgos por candidato

### 1. caniemail como checklist (sin herramienta)
- **Encaje:** es solo datos. No compila nada, así que los placeholders Jinja no corren riesgo. Coste en el VM: 0.
- **Dark mode / Outlook / Gmail:** ver la sección anterior; es la fuente que citan las demás herramientas. Maizzle declara "uses data from caniemail.com" para su feature de checks (https://maizzle.com/docs/compatibility).
- **Licencia y actividad:** MIT, push del 2026-09-16, 950 estrellas y 101 issues abiertos (`gh api repos/hteumeuleu/caniemail`).
- **Linter automatizable:** `shellscape/doiuse-email` ("Lint HTML and CSS for email support against the `Can I email?` database"), MIT. Último push 2024-10-29, 26 estrellas, así que está poco mantenido.
- **Qué reemplaza:** nada; sirve para auditar los puntos de `digest.html` listados arriba.

### 2. Cerberus (patrones HTML; guía, no herramienta)
- **Encaje:** son plantillas HTML puras para copiar y adaptar a mano, sin paso de build, así que Jinja se conserva trivialmente. Coste en el VM: 0. README: "It's just a few responsive email patterns ... compartmentalized so that they may be used, combined, and nested" (https://github.com/emailmonday/Cerberus).
- **Dark mode / Outlook:** `cerberus-fluid.html:9` `<meta name="color-scheme" content="light dark">`, `:181` `@media (prefers-color-scheme: dark)`, `:14-17` `<!--[if gte mso 9]> ... <o:PixelsPerInch>96`, `:250` "MSO tags for Desktop Windows Outlook enforce a 600px width", y preheader oculto en `:234-242`. La variante fluid se recomienda para "transactional and single column emails" (README:17), que es el caso del digest.
- **Licencia y actividad:** MIT (README:23-27). Repo `emailmonday/Cerberus` (antes TedGoas), push 2026-09-14, 5145 estrellas.
- **Qué aporta frente a la plantilla actual:** preheader, meta `color-scheme`, ghost table MSO y `mso-line-height-rule`. Ninguno existe hoy en `digest.html:1-8`.

### 3. MJML (CLI Node en build-time) y ports Python
- **Encaje recomendado:** compilar `.mjml` a `digest.html` en el portátil o en CI y commitear el HTML. Jinja sigue renderizando en runtime. Los placeholders `{{ }}` dentro de "ending tags" pasan intactos: "Their content is passed through unprocessed" (https://documentation.mjml.io/, sección Ending tags; ending tags: `mj-text`, `mj-button`, `mj-raw`, `mj-table`…). Los bloques de control como `{% for %}`/`{% if %}` entre secciones deben ir en `mj-raw`: "You can use `mj-raw` to add a templating language" con el ejemplo `{% if foo < 5 %}` (https://github.com/mjmlio/mjml/blob/master/packages/mjml-raw/README.md).
- **Riesgos para Jinja:** con `minify` puede aparecer "Parsing error, especially when using the `<` character" (mismo README). `mj-html-attributes` rompe tags de plantilla: release v5.4.1 "Note that templating tags break with `mj-html-attributes`" (https://github.com/mjmlio/mjml/releases). Hay opción `templateSyntax`, con default `[{"prefix":"{{","suffix":"}}"},...]`, y `allowMixedSyntax` para sanitizar plantillas en CSS (README de mjmlio/mjml, líneas 103-105 y 145-158). El caso `style="...{% if %}..."` de `digest.html:71` no está cubierto explícitamente.
- **Coste en el VM:** 0 si se compila en build-time. En runtime habría dos opciones. `mjml-python` (mgd020, wrapper de MRML en Rust) tiene wheels de ~610 KB para manylinux x86_64 y aarch64 (PyPI 1.4.2, 2026-09-01) y cita a MRML: "less than 1.7 MB at startup and a bit less that 3 MB under stress test" (https://github.com/mgd020/mjml-python). `mjml` (FelixSchwarz) es Python puro, wheel de 67 KB, con "All standard MJML v5.4 components are implemented" (https://github.com/FelixSchwarz/mjml-python). Cuidado: los dos paquetes se importan como `mjml`. Las cifras de memoria vienen del autor de MRML y no se verificaron.
- **Dark mode:** solo en **v6.0.0-alpha.1** (2026-10-09): "Dark mode via specific `--dark` modifier attributes", y exige "Node.js 22 or later" (https://github.com/mjmlio/mjml/releases/tag/v6.0.0-alpha.1). El PR #3068 se mergeó el 2026-09-03 sobre la rama `feature/html-updates-and-tidy`. El PR #3143 (abierto) añade `gmail-force-light-mode`, que emite `<meta name="color-scheme" content="light only">` y "forces light mode in the Gmail apps". Los ports Python declaran paridad con 5.4, es decir sin dark mode.
- **Outlook / Gmail:** "MJML is responsive by design on most-popular email clients, even Outlook" (docs, mj-group). La matriz https://mjml.io/compatibility es por componente y no lista clientes ni menciona dark mode.
- **Licencia y actividad:** MIT, push 2026-11-06, 18.3k estrellas, v5.4.1 del 2026-09-10. Ports: mgd020 MIT con push 2026-09-01; FelixSchwarz MIT con push 2026-09-20; MRML MIT con push 2026-11-08.
- **Qué simplificaría:** las tablas anidadas y los paddings repetidos (`digest.html:11-23`, `:63-87`) pasarían a `mj-section`/`mj-column`/`mj-text`. También añadiría ghost tables MSO sin escribirlas a mano. A cambio, los `{% for %}` quedan partidos en `mj-raw`.

### 4. Inky v2 (antes Foundation for Emails)
- **Estado:** Foundation for Emails se unifica bajo Inky: "Inky was formerly known as 'Foundation for Emails.' Starting with v2, everything is unified under the Inky brand" (https://github.com/foundation/inky). El roadmap lista "Archive `foundation/foundation-emails` with pointer to `inky`" como TODO y "Publish v2.0.0 ... PyPI" como TODO (`ROADMAP.md`). La última versión es `v2.0.0-beta.10` (2026-07-14).
- **Encaje con Jinja:** es el único que lo documenta de forma explícita. "Without `--data`, Inky preserves all template syntax (`{{ }}`, `{% %}`, etc.) untouched so you can use your own templating environment" (`docs/data-merging.md:13`). README: "Template friendly — auto-preserves ERB, Jinja2, Handlebars". Hay una salvedad crítica para `digest.html:69`: si el bucle produce `<tr>` literales dentro de `<table>`, "the HTML5 parser relocates it out of the table, corrupting the shell. `<raw>` is required" (`docs/data-merging.md:153`). Con `<row>`/`<column>` el bucle es seguro (`data-merging.md:136`).
- **Coste en el VM:** 0 en build-time con el binario CLI (release assets `inky-x86_64-unknown-linux-gnu.tar.gz` y `inky-aarch64-apple-darwin.tar.gz`). En runtime, el wheel `inky-email` 2.0.0b10 pesa **3.6 KB** y solo trae el wrapper ctypes: "You also need the `libinky` shared library" (`docs/bindings.md:249`). Es una dependencia nativa extra; no se midió la memoria.
- **Dark mode / Outlook / Gmail:** "Inky's SCSS framework includes dark mode overrides using `@media (prefers-color-scheme: dark)`" y lista "Gmail (partial — adjusts colors automatically)" (`docs/email-guide.md:333-341`). Outlook: "Bulletproof buttons — VML `<v:roundrect>`" y `--hybrid` "with Outlook MSO ghost table fallbacks" (README). Validador: "Gmail clips large emails | Validator warns about 102KB threshold" (`docs/compatibility.md`). **Hay una discrepancia con caniemail:** Inky dice que Gmail Android no soporta media queries (`compatibility.md`, tabla Mobile), mientras que caniemail marca `a` con "Not supported with non Google accounts" (https://www.caniemail.com/features/css-at-media/).
- **Licencia y actividad:** MIT según README, PyPI y `crates/inky-core/Cargo.toml:6` `license = "MIT"`. No hay LICENSE en la raíz y GitHub no detecta licencia. Push 2026-09-23 y 711 estrellas. El v1 `foundation-emails` es MIT, con push 2026-03-13 (release 2.5.1).
- **Qué simplificaría:** lo mismo que MJML, más el validador (`inky validate`: alt, clipping de Gmail, Outlook) y el texto plano autogenerado. Esto último podría sustituir `digest.txt`, aunque hoy `digest.txt` está hecho a medida con `wrap_abstract`.

### 5. Maizzle
- **Encaje:** "Maizzle is a Vite-powered framework for building HTML emails with Vue and Tailwind CSS" (https://github.com/maizzle/framework). Solo sirve en build-time con Node. Las plantillas son Vue SFC, y Vue usa también `{{ }}`. Para preservar Jinja hay que envolverlo en `<Raw>`: "Emit content verbatim, without letting Vue parse it" (https://maizzle.com/docs/components/raw). Para atributos como `href="{{ url }}"` recomienda `v-bind`, entidades o `v-pre`. La doc no trata `<Raw>` dentro de tablas.
- **Coste en el VM:** 0 en build-time; añade una toolchain Node + Vue + Tailwind en el portátil (`package.json` 6.3.2: `@vitejs/plugin-vue`, `@tailwindcss/vite`, `juice`…).
- **Dark mode / Outlook / Gmail:** "All components have been render-tested in the most popular email clients" y "compatibility with over 95% of email clients used worldwide" (https://maizzle.com/docs/compatibility). Imagen dark vía `<picture>` con "Email client support for this is limited" (https://maizzle.com/docs/components/img); según caniemail, Gmail reemplaza `<picture>` por `<u>`.
- **Licencia y actividad:** MIT, push 2026-11-09, v6.3.2 del 2026-11-03, 1.6k estrellas.
- **Agent skill oficial:** `maizzle/framework/skills/maizzle/SKILL.md` ("Use when building, editing, or debugging HTML email templates with Maizzle 6", `license: MIT`). Tiene referencias `CONVERT-MJML.md` y `PATTERNS.md`, pero está atado a Maizzle 6 y Vue.

### 6. Agent skills / guías para agentes
- **Resend `email-best-practices`** (https://github.com/resend/resend-skills, MIT, push 2026-11-09). Es agnóstico de herramienta y cubre accesibilidad: `references/accessibility.md:7` "Set `lang` and `dir` on `<html>` and on `<body>`'s direct children", `:36` "Any `<table>` used for layout must have `role="presentation"`" y `:146` "Outlook, Apple Mail, and others force dark mode and derive dark colors from your light ones ... Always preview in dark mode". Frente a la plantilla actual: tiene `lang="es"` pero no `dir` (`digest.html:2`) y ya usa `role="presentation"`. El SKILL.md apunta a `source: https://github.com/resend/email-best-practices`, que no se revisó por separado.
- **Maizzle skill:** ver la sección anterior; es de primera parte pero específico de su stack.
- Otras skills de registros comunitarios (`framix-team/email-html-mjml`, `borghei/.../email-template-builder`, `themadorg/bedrud .agents/skills/bedrud-email-cerberus`) aparecieron en búsqueda (`gh api search/code`, WebSearch), pero no son de primera parte y no se evaluaron. Se descartó un `html-email/SKILL.md` encontrado en un repo de "system prompt leaks" porque no es una fuente primaria.

## Ranking

1. **Sin herramienta: caniemail como checklist + Cerberus fluid como esqueleto + checklist de accesibilidad de Resend.** Coste 0 en runtime y en build, Jinja intacto y sin toolchain nueva. Ataca justo los huecos que las fuentes señalan: `inline-block` y `margin` en Outlook Windows, la falta de meta `color-scheme`/preheader/ghost table MSO y `dir`. Para dark mode, la evidencia apoya mantener el claro: en Gmail solo funciona `light only`, y `prefers-color-scheme` solo en Apple Mail y Outlook.com/apps.
2. **MJML 5.x en build-time** (CLI Node en el portátil, o `mjml`/`mjml-python` como dependencia de desarrollo, nunca en `digest/requirements.txt`). Es el más maduro y activo. Costes: bucles en `mj-raw`, riesgo con Jinja en atributos `style`, y dark mode solo en v6 alpha.
3. **Inky v2**, solo como candidato experimental. Su soporte de Jinja y el validador son los mejores documentados, pero es beta, el binding Python no trae `libinky` y la publicación de v2.0.0 sigue en TODO.
- **No recomendado:** Maizzle (Vue choca con `{{ }}` de Jinja, más stack Node/Vue/Tailwind) y Foundation for Emails v1 (sustituido por Inky v2).

Bake-off sugerido: control (actual) vs. A (Cerberus + checklist caniemail, a mano) vs. B (MJML 5 compilado), con Inky como C opcional.

## No verificado

- Que MJML (Node 5.x, MRML o el port de FelixSchwarz) e Inky conserven el `{% if %}` dentro de `style="..."` (`digest.html:71`) y el filtro `|replace(...)|safe` (`digest.html:29`). No se compiló nada (regla de no ejecutar código de terceros).
- Las cifras de memoria de MRML (1.7–3 MB) son autodeclaradas y no se midieron. Tampoco se midió la memoria de `libinky`.
- Las afirmaciones de render ("95% of email clients", "even Outlook", "auto-preserves Jinja2") son del propio proveedor; no hay capturas de Litmus/Email on Acid.
- Que Apple Mail iOS ignore `color-scheme` meta (`n` en caniemail, 12.4) cuando macOS lo soporta. El dato es antiguo y no se contrastó.
- El repo `resend/email-best-practices` (fuente declarada del skill) no se leyó; solo la copia en `resend-skills`.
- La página web de MJML se leyó vía WebFetch en extractos (truncada a 100k caracteres); las citas literales salen del README del repo.

## Preguntas abiertas

- ¿Se mantiene la decisión de "cream forced" (`EMAIL_AUDIT.md:80-81`)? Si sí, el único cambio de dark mode útil es la meta `light only` para Gmail apps, y ninguna herramienta hace falta para eso.
- ¿Es aceptable una toolchain Node solo en el portátil o en CI para compilar? CLAUDE.md prohíbe Node solo en runtime. La alternativa sin Node es el port Python `mjml` como dependencia de dev fuera de la imagen.
- ¿Conviene actualizar `docs/EMAIL_AUDIT.md`? Sus issues del digest ya están resueltos y el reply ya tiene HTML.
- ¿Debe aplicarse el mismo resultado a `subscriptions/templates/email_confirm.html` y `listener/templates/reply.html` por coherencia? Está fuera de este ticket.
