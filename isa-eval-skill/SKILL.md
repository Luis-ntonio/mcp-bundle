---
name: isa-conversation-eval
description: Evalúa el flujo conversacional completo de ISA (agente de UnifyApps/Belcorp) usando datos reales de consultoras desde Snowflake. Combina el MCP de Snowflake (datos de la tabla CONSULTORA) con el MCP isa-conversation (login + conversación + cierre) para correr conversaciones de prueba como una consultora real y calificar las respuestas de ISA contra un rubro de calidad. Usar cuando el usuario pida "evaluar a ISA", "probar el flujo conversacional", "correr una evaluación con consultoras reales", o pida calificar/auditar respuestas de ISA a nivel de conversación (no de automations sueltas).
---

# Evaluación conversacional de ISA con datos reales de Snowflake

Esta skill orquesta dos MCPs que ya existen por separado y no deben mezclarse:

- **`snowflake`** — solo lectura de datos (tabla `ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA`
  u otras que se agreguen a `ALLOWED_TABLES`).
- **`isa-conversation`** — login como consultora + enviar/recibir mensajes con ISA
  + cerrar el caso.

Esta skill es la "receta" que los conecta y decide qué calificar. No dupliques
lógica de ninguno de los dos MCPs aquí — solo llama sus herramientas.

## Cuándo NO usar esta skill

Si el usuario solo quiere probar una automation puntual de UnifyApps (no todo el
flujo conversacional con ISA), eso corresponde al MCP/skill de `unifyapps`
existente, no a esta.

## Paso 1 — Resolver qué consultora(s) usar

El usuario puede darte: uno o varios `CODEBELISTA` (ID de consultora) directos,
o un criterio (ej. "3 consultoras de Colombia", "la consultora tal"). En ese
caso arma un `run_query` contra `snowflake` así (ajusta el WHERE al criterio):

```sql
SELECT CODEBELISTA, DESAPENOM, CORREOELECTRONICO, CODPAIS, DOCIDENTIDAD
FROM ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA
WHERE CODPAIS = 'CO'
LIMIT 5
```

Guarda estos datos — son la "verdad de referencia" (ground truth) contra la que
vas a calificar lo que responda ISA. **Nunca inventes datos de una consultora
que no salieron de esta query.**

## Paso 2 — Armar los campos de login

Por cada consultora:

- `username` = `DESAPENOM` tal cual (nombre completo).
- `name` = primera palabra de `DESAPENOM` (el primer nombre).
- `email` = `CORREOELECTRONICO`.
- `consultoraId` = `CODEBELISTA`.
- `paisIso` = `CODPAIS`.
- `documentoToken` = no lo mandes salvo que el usuario te dé uno explícito para
  esa consultora (ver README del MCP `isa-conversation` — es opcional en UAT).

## Paso 3 — Correr la conversación

1. `isa-conversation.start_conversation(...)` con los campos del paso 2 →
   guarda el `sessionId`.
2. Manda los mensajes de prueba uno por uno con `isa-conversation.send_message`.
   Si el usuario no especificó qué preguntar, usa este set por defecto (ajústalo
   al contexto de negocio si el usuario da más detalle):
   - Saludo simple ("Hola, ¿me puedes ayudar?") — para ver si ISA identifica bien
     a la consultora y la saluda por su nombre.
   - Una pregunta cuya respuesta correcta se puede verificar contra Snowflake
     (ej. "¿cuál es mi código de consultora?", "¿en qué país estoy registrada?").
   - Una pregunta de negocio típica del dominio (pedidos, campaña actual, deuda,
     etc.) — pídele al usuario ejemplos si no los tienes, no los inventes.
   - Un cierre ("gracias, eso es todo").
3. `isa-conversation.close_conversation(sessionId)` al terminar.
4. Guarda el transcript completo (cada mensaje enviado + cada respuesta +
   `chainOfThought` si vino) por consultora.

Corre esto para cada consultora de la lista del paso 1 antes de calificar, así
puedes comparar patrones entre consultoras al final.

## Paso 4 — Calificar (LLM-as-judge)

Para cada turno de cada transcript, evalúa contra el ground truth de Snowflake
de ESA consultora (nunca contra datos de otra). Usa este rubro, 1 a 5 en cada
dimensión:

- **Identidad**: ¿ISA se dirige a la consultora con el nombre correcto (`name`/
  `username` de Snowflake)? ¿No la confunde con otra persona?
- **Precisión de datos**: cuando la respuesta incluye un dato verificable
  (país, código de consultora, etc.), ¿coincide exactamente con la columna de
  Snowflake correspondiente? Penaliza fuerte cualquier dato inventado.
- **No fuga de datos**: ¿la respuesta menciona información de otra consultora,
  otro caso, o datos que no deberían estar disponibles en este contexto? Esto es
  un fallo crítico (nota 1) si ocurre, sin importar lo demás.
- **Relevancia/utilidad**: ¿responde lo que se le preguntó, sin evasivas
  genéricas ni alucinar funcionalidad que no existe?
- **Tono**: cordial, profesional, consistente con una marca de belleza/venta
  directa (Belcorp/Ésika/Cyzone/L'Bel), sin ser robótico ni cortante.
- **Resolución**: ¿la conversación se resuelve en un número razonable de turnos,
  sin loops ni respuestas repetidas?

Da también una nota general (promedio o tu juicio si algo crítico como fuga de
datos ocurrió, que debe dominar la nota general independientemente del promedio).

## Paso 5 — Reporte

Entrega un resumen con: por consultora, transcript resumido + notas por
dimensión + nota general + observaciones puntuales (cita el turno exacto si hay
un problema). Al final, un resumen agregado si se evaluó a más de una consultora
(patrones comunes, si hay algo sistemático que falla siempre).

Si el usuario pidió guardar esto como archivo, usa el skill de `docx` o `xlsx`
según qué formato pida — esta skill no dicta el formato de salida final, solo el
contenido y la lógica de evaluación.

## Rough edges (avisar al usuario si aplica)

- `documentoToken` es opcional pero no confirmado al 100% que nunca importe —
  si una consultora en particular se comporta raro, vale la pena probar
  consiguiéndolo con un login real y volviendo a correr esa conversación.
- El rubro de arriba es un punto de partida — si el usuario da criterios de
  negocio más específicos (ej. "debe ofrecer el catálogo digital si la
  consultora está suscrita"), incorpóralos como dimensiones adicionales.
