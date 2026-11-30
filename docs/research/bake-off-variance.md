# Ticket 08: diseño del bake-off para que el ganador no salga por azar

Investigado el 2026-11-09. Fuentes primarias citadas por afirmación. Las conclusiones marcadas **[razonamiento]** son mías y no vienen de una fuente.

## Veredicto

Una sola ejecución por brazo no basta: con 4 candidatos iguales al control, el azar elige un "ganador" que no es el control el 80 % de las veces. Hacen falta **3 ejecuciones por brazo** y **comparaciones por pares a ciegas, cada candidato contra el control**. Un candidato gana solo si gana 6 de 6 pares, o 5 de 6 más 4 de 4 en una ronda extra. Cualquier otro resultado es empate, y en empate gana el control (no adoptar nada).

---

## 1. Fuentes de varianza y qué se puede controlar en Claude Code

- **No hay temperatura ni seed en el modelo actual.** La guía de migración de Opus 5.5 dice: "Sampling parameters removed: Omit `temperature`, `top_p`, and `top_k`. [...] If you were using `temperature = 0` for determinism, note that it never guaranteed identical outputs on prior models." https://platform.claude.com/docs/en/models/opus-5-5/migration-guide
- **Ni siquiera con temperatura 0 era determinista.** El glosario de Anthropic dice: "Even with temperature set to 0, the results will not be fully deterministic, and identical inputs might produce different outputs across API calls." https://platform.claude.com/docs/en/about-claude/glossary
- **La referencia de la Messages API no tiene `temperature`, `top_p`, `top_k` ni `seed`.** Lo comprobé con grep sobre el markdown completo, sin ninguna coincidencia. https://platform.claude.com/docs/en/api/messages
- **Claude Code tampoco los expone.** No hay ninguna coincidencia de "temperature" ni de un seed de muestreo en settings, env-vars, cli-reference, model-config ni headless (grep sobre el `.md` de cada página, por ejemplo https://code.claude.com/docs/en/cli-reference.md). La única coincidencia de "seed" es `CLAUDE_CODE_PLUGIN_SEED_DIR`, que no tiene que ver con el muestreo.
- **Lo que sí se puede fijar en Claude Code:**
  - El modelo, con el nombre completo: "Aliases point to the recommended version for your provider and update over time. To pin to a specific version, use the full model name, for example `claude-opus-5-5`" (https://code.claude.com/docs/en/model-config.md).
  - El esfuerzo: "`--effort` Set the effort level for the current session" (https://code.claude.com/docs/en/cli-reference.md).
  - El modo no interactivo: "Add the `-p` (or `--print`) flag to any `claude` command to run it non-interactively" (https://code.claude.com/docs/en/headless.md).
  - Las skills: `--disable-slash-commands` "Disable all skills and commands for this session" (cli-reference).
  - El esfuerzo por defecto cambió de modelo a modelo: "The default effort is `medium`" en Opus 5.5, frente a `high` en Opus 5 (https://platform.claude.com/docs/en/models/opus-5-5/whats-new-opus-5-5). Hay que fijarlo explícitamente.
- **El camino del agente es otra fuente de varianza, y conviene juzgar el resultado, no el camino.** "Because model outputs vary between runs, we run multiple trials to produce more consistent results." Y: "it's often better to grade what the agent produced, not the path it took." https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- **El entorno también mete ruido y puede filtrar información entre ejecuciones.** "Each trial should be 'isolated' by starting from a clean environment. [...] we observed Claude gaining an unfair advantage on some tasks by examining the git history from previous trials." (misma URL). En nuestro caso, las ramas desechables de otros brazos no pueden quedar visibles para la ejecución siguiente **[razonamiento a partir de esa cita]**.
- **Infraestructura y hora del día.** "small score differences on agentic evals carry more uncertainty than the precision of the reported numbers suggests"; "pass rates fluctuate with time of day". https://www.anthropic.com/engineering/infrastructure-noise
- **Fuente de varianza local: el contexto del email.** `digest/email_sender.py:70-82` arma el contexto de `digest.html` con `date.today()` y los papers del día. Si los brazos se renderizan en días distintos con datos reales, el contenido cambia entre brazos. Hace falta un fixture congelado **[razonamiento]**.

## 2. Cómo lo manejan los evals establecidos

- **Error bars, re-muestreo y diferencias pareadas** (Evan Miller, Anthropic, 2024; https://arxiv.org/abs/2411.00640, resumen oficial en https://www.anthropic.com/research/statistical-approach-to-model-evals):
  - "Reducing variance by resampling answers"
  - "When two models are being compared, conducting statistical inference on the question-level paired differences"
  - "Using power analysis to determine whether an eval [...] is capable of testing a hypothesis of interest"
- **Rendimientos decrecientes del re-muestreo.** "Once 𝔼[σi²]/K ≪ Var(x), increasing K further will have little effect on the standard error". En su ejemplo (scores binarios, dificultad uniforme) la varianza se multiplica por (1+2/K)/3. Eso da 1.00 con K=1, 0.56 con K=3, 0.47 con K=5 y 0.40 con K=10, con un piso de 0.33 (cálculo mío con su fórmula). K=3 ya captura dos tercios de la reducción posible. Ojo: es un ejemplo ilustrativo, no una ley para diseño.
- **No tocar la temperatura** (Miller, §3.3): "adjusting the sampling temperature may simply shift the conditional variance [...] into the variance of the conditional means (which cannot), or else reduce conditional variance by injecting bias".
- **Clustering.** Miller recomienda "clustering standard errors on the unit of randomization" (anthropic.com/research/statistical-approach-to-model-evals). En nuestro caso la unidad es la ejecución: form y digest de una misma ejecución no son independientes **[aplicación mía]**.
- **pass@k frente a media de n.**
  - pass@k "measures the likelihood that an agent gets at least one correct solution in k attempts"; pass^k "measures the probability that all k trials succeed". "pass@k for tools where one success matters, pass^k for agents where consistency" matters (demystifying-evals).
  - Chen et al. 2021: "repeated sampling from the model is a surprisingly effective strategy [...] we solve 70.2% of our problems with 100 samples per problem." https://arxiv.org/abs/2107.03374
  - Para adoptar un recurso importa la calidad **típica** de una ejecución (media de n, o sea "¿gana en la mayoría de ejecuciones?"), no la mejor de k. El usuario no va a lanzar k rediseños y elegir uno cada vez **[razonamiento]**.

## 3. Evaluación por pares de UIs con jueces humanos (arenas)

- **Chatbot Arena** (Chiang et al., 2024; https://arxiv.org/abs/2403.04132):
  - "anonymous, randomized battles"; "the models' identities revealed only after voting".
  - Puntúa con Bradley-Terry: "the probability model m beats model m′ is modeled via a logistic relationship".
  - Pasó de Elo a BT "because the BT coefficients are better for the purpose of statistical estimation".
- **WebDev Arena** (blog oficial, 10 mar 2025; https://arena.ai/blog/webdev-arena):
  - "Two LLMs generate competing web apps" y los usuarios "vote on the better one"; "we use the Bradley-Terry (BT) model".
  - Los empates son frecuentes: "Webdev Arena has a 26% tie ratio" y "18% of user votes fall into the 'both bad' category".
  - Escala: "over 80,000 community votes".
- **Design Arena** (https://notes.designarena.ai/methodology/):
  - "Model identities remain hidden throughout evaluation to prevent brand bias"; "Results are shown at the same time to prevent speed-based bias".
  - "The Elo score is approximated through the Bradley-Terry model"; "Margin of error is calculated with an approximate 95% Wilson score confidence interval".
- **Para un solo juez, la elección forzada por pares es el método más preciso y más eficiente.** Mantiuk et al. 2012: "the forced-choice pairwise comparison method results in the smallest measurement variance and thus produces the most accurate results. This method is also the most time-efficient, assuming a moderate number of compared conditions." https://www.cl.cam.ac.uk/~rkm38/pdfs/mantiuk12cfms.pdf
- **Lo que no se traslada** **[razonamiento]**: BT y Elo están pensados para muchos modelos y decenas de miles de votos. Con 3 a 5 brazos y un solo juez, alcanza con un conteo de victorias contra el control y un test de signos.

## 4. Sesgos del juez humano y cómo corregirlos

- **Posición y orden.**
  - En el jurado de Eurovision, "Ratings increased with serial position."
  - "Randomization cannot reduce potential order effects, but it does give candidates an equal chance of being assigned to preferred serial positions."
  - Fuente: Bruine de Bruin 2005, Acta Psychologica 118(3), https://www.research.tue.nl/en/publications/save-the-last-dance-for-me-unwanted-serial-position-effects-in-ju/
- **Sesión, fatiga y calentamiento** (estándar ITU-R BT.500-15, 2023; https://www.itu.int/rec/R-REC-BT.500/en, PDF §2.6):
  - "A session should not last more than half an hour."
  - "about five 'dummy presentations' should be introduced to stabilize the observers' opinion".
  - "A random order should be used for the presentations".
  - "Some of the presentations can be repeated from session to session to check coherence."
- **Un solo juez es, por definición, una prueba "informal"** (BT.500 §2.5.1): "at least 15 observers should be used. [...] fewer than 15 observers may be used. In this case, the study should be identified as 'informal'."
- **Saber qué brazo hizo qué sesga el juicio.** En ensayos clínicos con desenlaces subjetivos, "non-blinded assessors of subjective binary outcomes generated substantially biased effect estimates [...] exaggerating odds ratios by 36%" (Hróbjartsson et al., BMJ 2012;344:e1119, PMID 22371859, https://pubmed.ncbi.nlm.nih.gov/22371859/). Las arenas ocultan la identidad por la misma razón: "to prevent brand bias" (Design Arena).
- **Rúbrica fija.** BT.500 §2.5.3: "quality may be defined as to consist of specific perceptual attributes". La rúbrica del ticket 06 cumple ese papel como guía del voto.

## 5. LLM-as-judge como segunda señal

- **Concuerda con humanos, pero tiene sesgos.** Zheng et al. 2023 (https://arxiv.org/abs/2306.05685):
  - "achieving over 80% agreement, the same level of agreement between humans".
  - Sesgos documentados: "position, verbosity, and self-enhancement biases"; "Only GPT-4 outputs consistent results in more than 60% of cases" al invertir el orden.
- **Corrección conservadora** (mismo paper): "call a judge twice by swapping the order of two answers and only declare a win when an answer is preferred in both orders. If the results are inconsistent after swapping, we can call it a tie."
- **Con capturas, el formato por pares es el que mejor funciona.** "MLLMs demonstrate remarkable human-like discernment in Pair Comparison" pero hay "significant divergence from human preferences in Scoring Evaluation and Batch Ranking", con "biases, hallucinatory responses, and inconsistencies". Chen et al. 2024, https://arxiv.org/abs/2402.04788
- **Anthropic lo condiciona a calibrarlo con humanos:** "LLM-as-judge graders should be closely calibrated with human experts" (demystifying-evals).
- **Conclusión [razonamiento]:** sirve como señal secundaria barata para marcar pares donde el humano y el LLM discrepan, no como árbitro.
  - Todos los brazos los genera Claude, así que el sesgo de auto-preferencia no discrimina entre brazos, pero no está verificado para estilos inducidos por una skill.
  - El juez LLM debe correr sin las skills candidatas cargadas (`--disable-slash-commands`).

## 6. Cuántas ejecuciones hacen falta: ejemplo resuelto

Supuestos **[razonamiento]**:
- Cada ejecución produce 2 salidas (form y digest).
- Con n ejecuciones por brazo, cada candidato tiene N = 2n pares contra el control. La ejecución i del candidato se empareja con la ejecución i del control.
- Bajo la hipótesis nula (candidato igual al control), cada par es una moneda: test de signos o binomial con p = 0.5 (`scipy.stats.binomtest`: "a test of the null hypothesis that the probability of success in a Bernoulli experiment is p", https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binomtest.html).
- Los empates cuentan como "no victoria" del candidato.

Cálculo propio exacto con la binomial (script en el scratchpad, `power.py`). La "potencia" es la probabilidad de declarar ganador a un candidato que gana de verdad el 70, 80 o 90 % de los pares:

| N pares | regla | falso positivo por candidato | falso positivo con 4 candidatos | potencia 0.7 | potencia 0.8 | potencia 0.9 |
|---|---|---|---|---|---|---|
| 2 (1 ejecución) | 2/2 | 0.25 | **0.68** | 0.49 | 0.64 | 0.81 |
| 6 (3 ejecuciones) | 5/6 | 0.11 | 0.37 | 0.42 | 0.66 | 0.89 |
| 6 (3 ejecuciones) | 6/6 | 0.016 | 0.061 | 0.12 | 0.26 | 0.53 |
| 6 + 4 (dos etapas) | 6/6, o 5/6 y luego 4/4 | 0.022 | **0.083** | 0.19 | 0.42 | **0.76** |
| 10 (5 ejecuciones) | 9/10 | 0.011 | 0.042 | 0.15 | 0.38 | 0.74 |

- **Caso de 1 ejecución por brazo.** Si los 5 brazos son iguales y el juez elige "el mejor" a ojo, el ganador no es el control en 4 de cada 5 casos (80 %). Mirado por pares contra el control, la probabilidad de que al menos un candidato gane 2 de 2 por puro azar es 68 %.
- **Para detectar una ventaja moderada (gana el 70 % de los pares) con 80 % de potencia y α = 0.05 harían falta 37 pares**, unas 19 ejecuciones por brazo. Con 80 % de victorias, 18 pares (9 ejecuciones). Con 90 %, 8 pares (4 ejecuciones). A esta escala solo se pueden detectar ventajas **grandes y consistentes**. Es coherente con la regla del mapa: una mejora pequeña no paga el costo de adoptar.
- **Advertencia.** Los pares form y digest de una misma ejecución están correlacionados (Miller: clustering por unidad de aleatorización). La N efectiva está entre n y 2n, así que los p-valores reales son algo peores que los de la tabla. La regla estricta (6/6) compensa en parte **[razonamiento]**.
- **Regla de empate:** todo lo que no cumpla la regla de victoria es empate y gana el control.

---

## 7. Protocolo recomendado para el ticket 07

**Brazos.** Control (DESIGN_BRIEF.md y las skills ya instaladas) más 2 a 4 candidatos. Cada candidato es "control + el recurso", sin cambiar nada más.

**Ejecuciones:** 3 por brazo, cada una en un worktree limpio desde el mismo commit de `main`, sin ramas de otros brazos visibles (demystifying-evals, cita sobre el git history).
- Misma invocación para todos: `claude -p "<encargo idéntico del ticket 06>" --model claude-opus-5-5 --effort <fijo>`, con la misma configuración de usuario y proyecto.
- Intercalar los brazos en el tiempo (ronda 1: C, A, B, D; ronda 2 en otro orden...) para no confundir brazo con hora del día (infrastructure-noise).

**Captura**, hecha por un agente o script, no por el juez **[razonamiento]**:
- **Web:** `form.html` servido por el stack de dev y capturado a página completa con el mismo navegador headless, a 2 anchos fijos (desktop y móvil, por ejemplo 1280 y 390 px).
- **Email:** `digest.html` renderizado con un **fixture congelado**: mismo contexto, misma fecha, mismos papers y mismo `issue`, porque `digest/email_sender.py:70-82` usa `date.today()` y datos vivos. Se envía a MailHog y se captura en **un** cliente fijo al mismo ancho. Opcional: uno solo real, por ejemplo Gmail web.
- Una captura compuesta por superficie, para que cada par sea una imagen lado a lado.

**Cegado y aleatorización:**
1. Un script renombra cada captura a un ID aleatorio y guarda la clave brazo↔ID en un archivo que el juez no abre hasta terminar.
2. El juez no mira las ejecuciones ni los diffs mientras corren.
3. Por cada candidato: 3 pares de form y 3 de digest contra el control (emparejamiento aleatorio de ejecuciones).
4. Lado izquierdo o derecho al azar en cada par. El orden de los pares es aleatorio e intercala candidatos y superficies.
5. Al principio, 3 pares de calentamiento que no cuentan (BT.500: dummy presentations).
6. Repetir 2 pares con los lados invertidos, como control de coherencia del juez (BT.500: "repeated [...] to check coherence"). Si el juez se contradice en los dos, la sesión se toma como ruidosa y se repite otro día.
7. Sesiones de 30 minutos como máximo (BT.500).

**Formato de juicio:** elección forzada por pares (Mantiuk 2012) entre "izquierda", "derecha" o "empate", más una línea con el motivo. La rúbrica del ticket 06 está a la vista como guía, sin puntuación numérica. Antes del pairwise va un **gate de fallos duros** (sí/no): layout roto, email que no renderiza, texto ilegible. Un fallo duro cuenta como derrota del par.

**Regla de decisión:**
- **Etapa 1 (candidato contra control, 6 pares):** 6/6 lo declara "supera al control". 5/6 pasa a la etapa 2. 4/6 o menos es empate o derrota, y gana el control.
- **Etapa 2 (solo para los casos 5/6):** 2 ejecuciones más del candidato y 2 del control, que dan 4 pares nuevos. Necesita 4/4.
- Error total: 2.2 % por candidato y unos 8 % con 4 candidatos (tabla §6).
- **Si pasan varios candidatos:** se comparan entre sí reutilizando las mismas capturas (6 pares por pareja, a ciegas). Gana el de más victorias. Si empatan, desempatan el encaje con el brief, el costo de contexto y el mantenimiento (preferencias del mapa).
- **Si no pasa ninguno:** no adoptar nada.

**Juez LLM (opcional, segunda señal):** el mismo conjunto de pares, a ciegas, evaluado 2 veces con los lados invertidos y sin skills candidatas. Solo cuenta como victoria si es consistente (Zheng). Su uso es señalar al humano los pares en los que discrepan para mirarlos de nuevo. No cambia la regla.

**Costo aproximado** (las estimaciones de minutos son mías y no están verificadas):
- Ejecuciones de agente: 5 brazos × 3 = **15** más, como mucho, 2 + 2 por candidato en zona gris. El peor caso con 4 candidatos es unas 25, y el caso típico unas 17 a 19.
- Juicio humano: 4 × 6 = 24 pares, más 3 de calentamiento y 2 repetidos, unos 29 pares. A unos 45 a 60 s por par son **unos 25 a 30 minutos, en una sesión**, más unos 10 minutos si hay etapa 2 o desempate entre candidatos.

**Dónde deja de pagar el rigor** **[razonamiento apoyado en las fuentes citadas]**:
- Hasta aquí (3 ejecuciones, pares a ciegas, orden y lados al azar, regla estricta) cada paso es barato y elimina un sesgo grande.
- **Pasar de 3 a 5 ejecuciones** por brazo reduce poco la varianza (Miller: 0.56 a 0.47 en su ejemplo). El ruido dominante pasa a ser el de un único juez, que BT.500 califica de "informal" por debajo de 15 observadores.
- **No compensan** BT o Elo, la ronda completa todos contra todos ni los intervalos bootstrap: están pensados para miles de votos (WebDev Arena: más de 80.000).
- Si se quiere más rigor, lo que más rinde es **un segundo juez humano**, no más ejecuciones **[razonamiento]**.

---

## Qué no se verificó

- **Mantiuk 2012** usa distorsiones de imagen (JPEG2K, unsharp masking), no diseños de UI. Que la elección forzada por pares sea igual de superior juzgando UIs completas es una extrapolación.
- **Bruine de Bruin:** solo leí el resumen, no el texto completo.
- **Hróbjartsson:** solo leí el resumen (vía NCBI E-utilities). Su dominio es clínico, así que su aplicación a juicios estéticos es por analogía.
- **Design Arena** no documenta cómo trata los empates ni si aleatoriza la posición izquierda o derecha.
- **Tiempo por par** (45 a 60 s): estimación propia, sin fuente.
- **No se verificó si la auto-preferencia** de un juez Claude favorece el estilo de una skill concreta.
- **Correlación form/digest dentro de una ejecución:** su magnitud no está medida. Si es alta, las 3 ejecuciones valen menos que 6 pares independientes.
- **Ausencia de temperature y seed en Claude Code:** se verificó por ausencia en las páginas de docs (grep), no por una frase explícita de Anthropic que lo niegue para Claude Code. La negación explícita existe para la API de Opus 5.5.

## Preguntas abiertas para el usuario

1. ¿Aceptás la regla estricta (6/6, o 5/6 más 4/4)? Deja pasar solo ventajas grandes. La alternativa laxa (5/6 directo) detecta más, pero con 4 candidatos da un 37 % de falsos ganadores.
2. ¿Cuántos candidatos entran al final (ticket 06)? Con 2 en vez de 4, el falso positivo total con la regla en dos etapas baja a unos 4 %.
3. ¿Qué cliente de email fijo usás para la captura: solo el render en navegador vía MailHog, o también uno real como Gmail web?
4. ¿Hay una segunda persona que pueda juzgar los mismos pares a ciegas? Es la mejora de rigor más rentable.
5. ¿Qué nivel de esfuerzo (`--effort`) se fija para todos los brazos? En Opus 5.5 el valor por defecto es `medium`.
