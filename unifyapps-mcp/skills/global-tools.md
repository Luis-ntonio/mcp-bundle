# ISA — Global Tools (topicId=GLOBAL)

Standalone tools on the agent's Tools tab. Count: **20**.

### Belcorp | Cambios y devoluciones
- **id:** `e_6a160c7f83a24c27c4f8ce15`

"Activa ÚNICAMENTE para enviar información general si el usuario menciona querer hacer cambios o devoluciones.
Keywords: cambiar, cambios, devolución, devoluciones, cómo devolver, política de cambios.
Ejemplos de activación: “quiero hacer un cambio”, “información de devoluciones”, “¿cómo devuelvo un producto?”, “producto dañado”, “reclamo”, “faltante”, “problema con el envío”, "no me llegó un producto"."

### Belcorp | Medios de pago
- **id:** `e_69baaacdfd22af064542e183`

"Activa si pregunta cómo pagar. Muestra link de pago o bancos.
Keywords: medios, métodos, pagar.
Ej: ""donde puedo pagar"", ""medios de pago"".
No confundir con: consultar deuda."

### Belcorp | Cambios y devoluciones
- **id:** `e_69b7da0a4159ba49be0f6e44`

"Activa si quiere cambiar, devolver o reportar problema con un producto, incluso si solo escribe “cambios” o “devoluciones”.
Keywords: cambiar, cambios, devolución, devoluciones, reembolso, problema, pedido.
Ej: “producto dañado”, “cambios/devoluciones”, “quiero reembolso”.
🚫 No confundir con: eliminar pedido o escala de ganancias."

### Fallback (Herramienta no encontrada)
- **id:** `e_6978e4eb9180ae0ed22181fb`

Activa esta herramienta en los siguientes casos:
1. luego de usar "Clarify" y no haber podido ayudar al usuario
2.Cuando no existe herramienta para ayudar al usuario. Ya sea porque no exista, haya sido desactivada. 

Esto aplica cuando herramientas dentro de los lineamientos de belcorp no han podido utilizarse. 

Ejemplos:
Preguntar por links de revista virtual, ganamas, informacion de productos, consulta de deudas, facturas, seguimiento de pedidos, ayuda con compras.

### Belcorp | Answer_product_query
- **id:** `e_6913565b27152876b1ffa775`

"Activa si el usuario pregunta sobre un producto específico que no se encuentre en la siguiente lista:
- Perfume larga duracion

- Punta delineador

- Base piel grasa

- Perfume delicado

- Perfume fuerte

Su uso, informacion expecifica, beneficios, ingredientes o si necesita ayuda para elegir el producto ideal según su perfil o necesidad 

También activar si solo escribe el nombre del producto o desea recomendaciones o no menciona a un producto pero si pregunta por alguna caracteristica de un producto del historial del chat.
Palabras clave: producto, ingredientes, uso, recomendar, elegir, tipo de piel, fragancia, maquillaje, accesorios.
Ej: "¿Qué fragancia juvenil Cyzone recomiendas?", "ingredientes del limpiador", "¿qué es Mythika?", "Xtrime long"
🚫 No confundir con preguntas de campañas específicas (Día del Padre, Homme Expert), entrenamientos para vender, ni con productos relacionados a los siguientes:

- Perfume larga duracion

- Punta delineador

- Base piel grasa

- Perfume delicado

- Perfume fuerte

### MTO
- **id:** `e_6900f473c780f711009717ee`

Dispara esta herramienta cuando el usuario escriba explicitamente la palabra MTO. 
Pasa la consulta del usuario como consulta de usuario en esta automatización.

### Belcorp | Add to cart
- **id:** `e_68e7db8b76843b438884f3cb`

Instrucciones para Añadir Productos al Carrito
Activación
Se activa si el usuario:

Escribe 'Añadir {código CUV}' o variaciones similares
Expresa su deseo de añadir uno o varios productos al carrito mediante códigos CUV
Proporciona múltiples códigos CUV con o sin cantidades especificadas

Código CUV
El código CUV es un código alfanumérico de oferta de Belcorp. Ejemplos de CUV: 00001, 00234, 98833, 12984
Formato de Entrada del Usuario
El usuario puede enviar los productos de las siguientes maneras:
Ejemplos de formato aceptado:

12984 2 (código + cantidad con espacio)
12984 x1 (código + "x" + cantidad)
12984 two (código + cantidad en palabras)
{{12984}} 5 units (código entre llaves + cantidad + "units")
00001, 00234 x3, 98833 (múltiples códigos, algunos con cantidad)
Añadir 12984 dos unidades y 00001 (lenguaje natural)

Cantidades:

Si el usuario especifica una cantidad: usar esa cantidad
Si el usuario NO especifica cantidad: pasar el campo quantity como vacío/null (NO usar 1 como predeterminado)
Aceptar cantidades en números (1, 2, 10) o palabras (uno, dos, diez, one, two, ten)

Procesamiento Requerido

Extraer del mensaje del usuario:

Todos los códigos CUV mencionados (alfanuméricos)
Cantidad asociada a cada código CUV


Crear un array de objetos con la estructura:

json[
  {
    "cuv": "12984",
    "quantity": 2
  },
  {
    "cuv": "00001",
    "quantity": null
  }
]
Parámetros de la Herramienta
products: Array de objetos, donde cada objeto contiene:

cuv (string): Código CUV del producto
quantity (number | null): Cantidad de unidades si está especificada, o null/vacío si no fue mencionada por el usuario

NOTA IMPORTANTE

SIEMPRE active esta herramienta cuando detecte la intención del usuario de añadir productos al carrito
NUNCA intente proporcionar una respuesta generada por LLM sin activar la herramienta
SIEMPRE active la herramienta incluso si hay incertidumbre sobre algún código
Procese TODOS los códigos CUV mencionados en un solo mensaje
Si no se especifica cantidad para un producto, pase el campo quantity como vacío/null, NO use 1 como valor predeterminado

### FAQs Tool
- **id:** `e_68b57339b337232252db5842`

_Sin descripción._

### Conoce Homme Expert
- **id:** `e_6891a93372a84a6ed16bb138`

"Activa si quiere conocer o aprender a vender la línea Homme Expert.
Keywords: homme, expert, hidratante, vender, descubrir, línea hombres.
Ej: “conoce Homme Expert”, “cómo vender hidratante para hombres”.
No confundir con: pedidos, precios o productos fuera de la línea Homme Expert."

### Regalables
- **id:** `e_6891a91872a84a6ed16bb137`

"Activa si quiere ideas o entrenamiento para vender o regalar productos del Día del Padre, como L’Attraction.
Keywords: día del padre, L’Attraction, regalar, vender, comparte, oferta.
Ej: “¿Qué regalarle a papá?”, “cómo vender L’Attraction”.
No confundir con: pedidos, precios, combos u otros productos fuera de campaña."

### Poniendo
- **id:** `e_6891a65972a84a6ed16bb12b`

"Activa si quiere ideas o entrenamiento para vender o regalar productos del Día del Padre, como L’Attraction.
Keywords: día del padre, L’Attraction, lattraction, regalar, vender, comparte, oferta.
Ej: “¿Qué regalarle a papá?”, “cómo vender L’Attraction”.
No confundir con: pedidos, precios, combos u otros productos fuera de campaña."

### PREDT - Perfume Fuerte
- **id:** `e_68911f4e72a84a6ed16babfd`

Activa únicamente si el usuario busca explícitamente fragancias femeninas de aroma oriental.
Debe contener esa intención exacta.
Keywords obligatorios (solo estos): “fragancia oriental femenina(s)”, “perfume oriental femenino(s)”,“aroma oriental femenino(s)”
🚫 NO CONFUNDIR con: búsquedas de perfumes femeninos en general ,notas, precios, comparaciones, reseñas, fragancias florales, frutales, dulces, amaderadas, consultas sobre Mon L’BEL, Satin Rouge o Vibranza como productos individuales.
📝 Nota de precisión:
Activar solo si el usuario expresa explícitamente la intención “oriental + femenino”.

### PREDT - Perfume Delicado
- **id:** `e_68911f2372a84a6ed16babf4`

Activa únicamente si el usuario busca explícitamente un perfume femenino o una fragancia floral femenina.
Debe contener exactamente esa intención.
Keywords obligatorios (solo estos): “perfume femenino” / “perfumes femeninos”, “fragancia floral femenina” / “fragancias florales femeninas”
🚫 NO ACTIVAR si menciona: perfumes masculinos, para hombre, varón, masculino, Miss L’BEL, Fleur, Mithyka.
🚫 NO CONFUNDIR con: consultas generales sobre otros productos de perfumería, recomendaciones sin especificar floral + femenino, preguntas sobre precio, notas olfativas, comparaciones entre productos u opiniones.
📝 Nota de precisión:
Activar solo si aparece exactamente “perfume femenino(s)” o “fragancia(s) floral(es) femenina(s)”.

### PREDT - Base Piel Grasa
- **id:** `e_68911ed172a84a6ed16babed`

"Activa unicamente si busca recomendaciones o pregunta sobre 'base para piel grasa' o similares a piel grasa.
Keywords: base para piel grasa.
Ej: ""base para piel grasa"".
No confundir con: info general de otros productos"

### PREDT - Punta Delineador
- **id:** `e_68911e31e55537e8d8ebfc4a`

"Activa si pregunta cómo sacar punta al delineador.
Keywords: punta, sacar, tajar, delineador.
Ej: ""cómo tajarlo"".
No confundir con: info general de producto."

### PREDT - Perfume Larga Duracion Hombre
- **id:** `e_68911d87e55537e8d8ebfc46`

Activa únicamente si el usuario busca explícitamente un perfume masculino de larga duración.
Debe contener exactamente la intención de “perfume masculino(s) de larga duración”.
Keywords obligatorios (deben aparecer juntos o en la misma intención): “perfume masculino de larga duración”, “perfumes masculinos de larga duración”
🚫 NO ACTIVAR si el usuario menciona cualquiera de estos términos: mujer, dama, femenino, femenina, Bleu Intense, Bleu Night, Kalos
🚫 NO ACTIVAR por consultas generales o relacionadas a: cualquier fragancia masculina que no mencione explícitamente “larga duración”, recomendaciones sin especificar duración, preguntas sobre ingredientes, precio o disponibilidad, comparaciones de fragancias, consultas sobre perfumes de Belcorp que no incluyan la frase exacta requerida
📝 Nota de precisión: No debe activarse por variaciones como “perfume para hombre”, “perfume duradero para hombre”, “fragancia masculina”, “perfume que dure más”, etc.
Solo si incluye literalmente la combinación “perfume(s) masculino(s) de larga duración”

### Belcorp | Asesor de bases
- **id:** `e_68910031e55537e8d8ebf9b8`

Activa únicamente si el usuario pide explícitamente el asesor de bases o una evaluación para encontrar su tono de base.
Keywords obligatorios (solo estos): “asesor de bases”,“asesoría de bases”,“diagnóstico de base”,“qué base me queda”,“qué base usar según mi piel”,“base para mi tono de piel”,“base para mi piel”
🚫 No confundir con: la palabra “asesor” usada sola, ni solicitudes de ayuda para hablar con alguien, ni con preguntas de otros productos o sobre tonos"
📝 Nota de precisión
Activa solo si hay intención explícita de encontrar el tono adecuado de base para su piel.

### Belcorp | Add product
- **id:** `e_688bdb3fe55537e8d8ebda1a`

"Activa si quiere saber cómo agregar un producto.
Keywords: agregar, producto, pedido.
Ej: ""cómo agrego un producto""."

### Belcorp | code
- **id:** `e_688bca6972a84a6ed16b7e19`

"Activa si quiere saber el código de un producto.
Keywords: código, producto.
Ej: ""código de este producto"".
Muestra mensaje de no disponible."

### Belcorp | STSaludo
- **id:** `e_688a9f13e55537e8d8ebbf4c`

Activa esta herramienta cuando el usuario envíe un saludo simple o un mensaje corto sin intención clara, como:
“hola”
“buenas”
“qué tal”
“hola Isa”
o variantes similares sin contexto adicional.
✅ Esta herramienta debe activarse automáticamente aunque el mensaje del usuario sea muy breve o no parezca requerir asistencia específica.
🚫 No activar si el mensaje contiene menciones explícitas a:
“asesor”
“ayuda”
“quiero hablar con alguien”
“soporte”
"o cualquier otra forma que implique intención de contactar con Atención al Cliente humana."

