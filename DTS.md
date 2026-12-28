# DTS · Documento Técnico de la Solución · iso8583-simulator

> **Única DTS del simulador.** Reúne la v0.9 y la v1.0 y las sustituye. Describe lo que el código **es** hoy, no lo que debería ser. El diseño previo (`00-definicion.md` a `03-casos-de-uso.md`, `02a-arquitectura.md`, `specs/` y `reviews/`) vive en el repositorio de proceso, y aquí se cita por nombre de archivo. Las rutas que empiezan por `src/`, `tests/` o `scripts/` son de este repositorio. Para usar el simulador, ver `MANUAL.md`.

## 0. Control del documento

| Campo | Valor |
|---|---|
| Proyecto / Tier | iso8583-simulator / Tier 2 (`00-definicion.md`) |
| Versión de la DTS | 1.2 |
| Fecha | 2026-12-28 |
| Estado | `aprobada` |
| Código documentado | `master` = `60005b5` (specs 001 a 032 integradas; CI en Python 3.14) |
| Línea base de arquitectura | `02a-arquitectura.md` v11 |
| Sustituye a | v0.9 (2026-10-31, aprobada, specs 001 a 012) y v1.0 (2026-12-26, borrador) |
| Auditada por / fecha | Arquitecto, 2026-12-28: `reviews/dts-auditoria-v1.1.md`. Es también quien la redactó, así que no es una auditoría independiente |
| Aprobada por / fecha | Propietario del proyecto, 2026-12-28 |

**Cómo se comprobó.** El contenido de la v0.9 se contrastó con el código actual; lo que cambió está marcado en la sección 3 o corregido en su sitio. Sobre `60005b5`, en Linux con Python 3.14.6 y las versiones del lock: `scripts/verificar.py` termina en `OK` (1920 pruebas pasan y 1 se omite por correr como root). Además se ejecutó la CLI y se midieron dos lotes de 20 000 transacciones (semillas 7 y 42); los resultados están en la sección 8. La auditoría del 2026-12-28 repitió la suite y las mediciones sobre el mismo commit. Los dos lotes salen con los mismos bytes en Python 3.13.18 y 3.14.6, en Linux. En Windows 11 con Python 3.14.11, la CLI, la biblioteca y la API funcionan y 10 archivos salen idénticos a los de Linux, pero **la suite no pasa** (sección 11).

**Etiquetas.** `[diseño]`: consolidado de los documentos de diseño. `[as-built]`: leído en el código. `[medido]`: ejecutado para este documento. `[por confirmar]`: sin fuente suficiente.

## 1. Resumen y alcance `[diseño]`

El simulador genera datos sintéticos de pago con forma ISO 8583 para entrenar y evaluar modelos de **detección de fraude**. El resultado son archivos JSON Lines reproducibles: con la misma versión, la misma semilla y los mismos parámetros, salen idénticos byte a byte.

**Hace:**
- codificar y decodificar mensajes ISO 8583:1987 en un perfil neutro, con campos ASCII y bitmap binario;
- generar lotes de 1 a 100 000 transacciones 0200/0210;
- decidir las respuestas por sorteo o con un autorizador por reglas con saldo y límites;
- generar reversos 0400/0410 por cancelación y por timeout, y repeticiones 0401/0411;
- inyectar fraude etiquetado con dos patrones: monto atípico y ráfaga;
- exportar todo a JSONL por la línea de comandos.

**No hace:** conectarse a redes de pago, abrir sockets TCP, usar datos reales de tarjetas, operar por API (solo existe `GET /health`), autorizaciones 0100/0110, conciliación, gestión de red, reversos parciales ni conversión de moneda.

## 2. Contexto y actores `[diseño]`

```mermaid
flowchart LR
  Op[Operador] -->|iso8583sim lote| Sim[iso8583-simulator]
  Dev[Desarrollador Python] -->|importa el paquete| Sim
  Sim --> L[(Lote JSONL<br/>esquema 1)]
  Sim --> R[(Reversos JSONL<br/>esquema 3)]
  L --> P[Pipeline de IA/ML]
  R --> P
  O[pyiso8583<br/>solo en pruebas] -.contrasta.-> Sim
```

Fuentes: `01-descripcion.md`; `src/iso8583sim/app/cli.py`; `pyproject.toml`.

El operador ejecuta el simulador en su máquina. El pipeline es externo y solo lee los archivos. `pyiso8583` es un oráculo de pruebas y no forma parte del producto.

## 3. Acuerdos y decisiones de diseño `[diseño]`

Registro completo, D-01 a D-92, en orden de número. Ninguna fila se borra: la que deja de valer se marca.

- **Acordada:** **P**, decidió el propietario; **S**, la propuso el Arquitecto y la aprobó el propietario al firmar la spec; **E**, la tomó el Ejecutor al construir y la aceptó la revisión.
- **Alternativa «—»:** la fuente no enumera ninguna.
- **Estado:** contrastado con `60005b5`. «Hipótesis» es un valor de modelado sin dato real que lo respalde.

### 3.1 Base técnica y códec (D-01 a D-14)

| ID | Decisión | Alternativa descartada y motivo | Acordada | Fuente | Estado |
|---|---|---|---|---|---|
| D-01 | Python 3.13, con `>=3.13,<3.14` | 3.10, sin soporte; 3.11, soporte por terminar; 3.14, `pyiso8583` no lo declaraba; 3.15, recién publicado | P 2026-10-17 | `02-stack.md` D1 | **Reemplazada por D-91** |
| D-02 | Códec propio; `pyiso8583==4.0.1` solo contrasta en pruebas | Usar solo la librería: ocultaba el estándar, que es parte del objetivo, y acoplaba el dominio | P 2026-10-17 | `02-stack.md` D2; spec 003 | Vigente |
| D-03 | FastAPI como adaptador de entrada, solo local | Flask, sin esquema automático; no tener API en el primer ciclo | P 2026-10-17 | `02-stack.md` D3 | Vigente; hoy solo existe `/health` |
| D-04 | Generación con la biblioteca estándar y semilla fija | Faker y NumPy: ningún requisito los pide | P 2026-10-17 | `02-stack.md` D4 | Vigente |
| D-05 | Salida en archivos JSONL, sin base de datos | SQLite o PostgreSQL: no hay consultas ni concurrencia; Parquet: el pipeline no lo pide | P 2026-10-17 | `02-stack.md` D5 | Vigente; implementada en 009 |
| D-06 | Pruebas con pytest e hypothesis | Solo ejemplos fijos | P 2026-10-17 | `02-stack.md` D6 | Vigente |
| D-07 | `import-linter` impone la independencia entre features y el sentido de las dependencias, con tres contratos | Revisión manual o pruebas propias con AST | P 2026-10-17 | `02-stack.md` D7 | Vigente, **ampliada**: hoy son ocho contratos (D-79, D-81) |
| D-08 | Gestor de dependencias sin elegir; metadatos en `pyproject.toml` | Elegirlo antes de necesitarlo | P 2026-10-17 | `02-stack.md` D8 | Diferida; se instala con `pip` y el lock |
| D-09 | El códec es sintáctico: valida MTI, campos, tipos, longitudes, caracteres y bitmap | Validar también Luhn, fechas, monedas o importes | P 2026-10-18 | spec 003 | Vigente |
| D-10 | El códec no rellena ni normaliza: un campo fijo llega con su longitud exacta | Rellenar automáticamente | P 2026-10-18 | spec 003 | Vigente |
| D-11 | En el 0210, DE 38 aparece si y solo si DE 39 es `00` | Permitir respuestas incoherentes | P 2026-10-18 | spec 003 | Vigente |
| D-12 | Perfil neutro ISO 8583:1987: 0200/0210/0400/0410, campos ASCII y bitmap binario; DE 90 obligatorio en reversos; DE 48 opcional en 0200/0210 | Dialecto NIBSS (bitmap hexadecimal, cabecera de 2 bytes, reversos 0420/0421/0430, DE 14, 28 y 43): los dialectos entran después, como perfiles | P 2026-10-18 | spec 003 | Vigente, **ampliada** por D-73 |
| D-13 | Sin cabecera de red ni prefijo externo de longitud; bitmap secundario solo si hace falta | Meter el transporte en el códec | P 2026-10-18 | spec 003 | Vigente |
| D-14 | Las monedas del lote son 840 y 484 y las limita la generación; el códec solo exige tres dígitos en DE 49 | Validar la lista en el códec; admitir cualquier moneda al generar | P 2026-10-18 | spec 003 | Vigente |

### 3.2 Datos sintéticos (D-15 a D-30)

| ID | Decisión | Alternativa descartada y motivo | Acordada | Fuente | Estado |
|---|---|---|---|---|---|
| D-15 | PAN de 16 dígitos: `999999` + emisor (2) + secuencia (7) + Luhn | — | P 2026-10-19 | `02-stack.md` D4; spec 005 | Vigente |
| D-16 | Catálogo fijo de cuatro emisores, con país, producto y esquema | Un único BIN: no da variación | S 2026-10-19 | spec 005 | Vigente |
| D-17 | El espacio de PAN es seguro **por construcción** y **no** está reservado por norma para pruebas | Un rango reservado: la spec documenta que no existe | S 2026-10-19 | spec 005 | Vigente; premisa sin verificar en la norma (sección 11) |
| D-18 | Pool de 3 500 tarjetas que se reutilizan: unas 5,7 transacciones por tarjeta en un lote de 20 000 | — | P 2026-10-19 | spec 006 | Vigente |
| D-19 | Actividad sesgada: Pareto de forma 1,5, entre 1 y 100 | — | S 2026-10-19 | spec 006 | Vigente; hipótesis |
| D-20 | Cuotas por emisor exactas: 35/25/25/15, con reparto por mayor resto | Cuotas aleatorias | S 2026-10-19 | spec 006 | Vigente |
| D-21 | Catálogo fijo de 58 aceptadores: 48 POS, 6 ATM y 4 ECOM | — | S 2026-10-19 | spec 006 | Vigente |
| D-22 | `Card` y `Acceptor` son inmutables y propios de `generation`; `app` los compone con `Message` | Un puerto en `shared` | S 2026-10-19 | spec 006 | Vigente en los tipos; **la composición la reemplaza D-81** |
| D-23 | Generador determinista: un solo flujo de azar por lote y sorteos en orden fijo; se ordena por hora y después se numera | Azar global o reloj del sistema: prohibidos por la spec | S 2026-10-19 | spec 007 | Vigente |
| D-24 | Ventana explícita: inicio a medianoche, sin zona, de 1 a 31 días y 7 por defecto | — | S 2026-10-19 | spec 007 | Vigente; hipótesis |
| D-25 | Perfil horario de 24 pesos, sin efecto del día de la semana | — | S 2026-10-19 | spec 007 | Vigente; hipótesis |
| D-26 | Importes: lognormal por canal en POS y ECOM, denominaciones fijas en ATM; todo entre 500 y 1 000 000 unidades menores | — | S 2026-10-19 | spec 007 | Vigente, **reemplazada en parte**: el tope va por moneda (D-87) y las sigmas incluyen el perfil de gasto (D-85) |
| D-27 | 940 de cada 1 000 aprobadas; el resto, códigos de rechazo comunes, sin relación con importe ni canal | — | S 2026-10-19 | spec 007 | Vigente sin `--autorizar`; con él decide D-78. Hipótesis |
| D-28 | La moneda sale del país del emisor | — | S 2026-10-19 | spec 007 | Vigente |
| D-29 | Códigos de DE 3, 22 y 25 por canal como convención propia | — | S 2026-10-19 | spec 007 | Vigente; sin contrastar con un esquema real |
| D-30 | Una `Transaction` es una autorización con su respuesta; sin reversos ni fraude | — | S 2026-10-19 | spec 007 | Vigente la definición; **el alcance lo amplían D-49 y siguientes, y D-86 a D-89** |

### 3.3 Lote y exportación (D-31 a D-48)

| ID | Decisión | Alternativa descartada y motivo | Acordada | Fuente | Estado |
|---|---|---|---|---|---|
| D-31 | Cada transacción produce un 0200 y un 0210; no hay parámetro de mezcla de MTI | La «mezcla de MTI» de UC-03: no existía otro MTI hasta los reversos | S 2026-10-21 | spec 808 | Vigente |
| D-32 | Una sola semilla gobierna el lote; pool y transacciones usan cada uno su propio generador | Un flujo compartido | S 2026-10-21 | spec 808 | Vigente; hoy son siete generadores (sección 7.2). La spec los llama «independientes», pero los dos parten de la misma semilla y producen la misma secuencia: son separados, no independientes en sentido estadístico |
| D-33 | El 0210 repite la hora y los campos de la petición, sin latencia | Simular latencia: fuera de alcance | S 2026-10-21 | spec 808 | Vigente |
| D-34 | DE 7, 12 y 13 salen de `timestamp`; el año no se modela en el mensaje | — | S 2026-10-21 | spec 808 | Vigente |
| D-35 | Cada mensaje hace la ida y vuelta por el códec; se procesan todos y, si uno falla, no se entrega el lote | Abortar al primer fallo: ocultaba cuántos fallaron | S 2026-10-21 | spec 808 | Vigente, **ampliada** por D-90 |
| D-36 | La composición es de `app`; las features no se importan entre sí | Un puerto en `shared` | S 2026-10-21 | spec 808 | **Reemplazada por D-79 y D-81**; sigue la independencia entre features |
| D-37 | `seed` se valida primero; el resto lo valida `generate_transactions` y gana el primer inválido | — | S 2026-10-21 | spec 808 | Vigente |
| D-38 | Un `CodecError` cuenta como registro fallido y no se propaga | Propagarlo | E 2026-10-21 | review 808 O2; enmienda 1 | Vigente |
| D-39 | DE 38 exige respuesta `00` **y** que exista `auth_code` | Exigir solo la respuesta `00` | E 2026-10-21 | review 808 O1; enmienda 1 | Vigente |
| D-40 | Fechas formateadas campo a campo | `strftime`: depende de la configuración regional | E 2026-10-21 | spec 808 | Vigente |
| D-41 | Para la spec 008 se adoptó la variante N2 (808) | La variante N0: producto equivalente con menos pruebas (61 frente a 81) | P 2026-10-21 | `reviews/808-vs-008-comparacion.md` | Vigente |
| D-42 | Una línea JSONL por transacción, con petición y respuesta | Una línea por mensaje | S 2026-10-23 | spec 009 | Vigente |
| D-43 | Los bytes del mensaje van en hexadecimal minúsculo, sin prefijo | — | P 2026-10-23 | spec 009 | Vigente |
| D-44 | El año va en el `timestamp` de la línea, no en DE 13 | — | P 2026-10-23 | spec 009 | Vigente |
| D-45 | Esquema 1, con `label` reservado como nulo | — | S 2026-10-23 | spec 009 | Vigente el esquema; **`label` lo reemplaza D-86** |
| D-46 | Escritura atómica: `.part` y renombrado; no sobrescribe por defecto | — | S 2026-10-23 | spec 009 | Vigente |
| D-47 | `features/export` solo conoce `dict`; la conversión es de `app` | Que la feature conociera el registro o el códec | S 2026-10-23 | spec 009 | Vigente en la feature; **la conversión pasó a `usecases` (D-79)** |
| D-48 | La exportación valida en un orden fijo y todo fallo es `ExportError` | — | S 2026-10-23 | spec 009 | Vigente; orden actual en la sección 6.3 |

### 3.4 Reversos y su exportación (D-49 a D-72)

| ID | Decisión | Alternativa descartada y motivo | Acordada | Fuente | Estado |
|---|---|---|---|---|---|
| D-49 | Solo se cancelan transacciones aprobadas | Cancelar también declinadas: UC-05 las excluye | S 2026-10-23 | spec 010 | Vigente |
| D-50 | Reverso total: mismo importe, tarjeta, aceptador y moneda | — | S 2026-10-23 | spec 010 | Vigente |
| D-51 | El reverso siempre se acepta: DE 39 `00` | — | S 2026-10-23 | spec 010 | Vigente; hipótesis |
| D-52 | Cantidad por mil con división entera y tolerancia cero | — | S 2026-10-23 | spec 010 | Vigente |
| D-53 | Un solo flujo de azar elige originales distintas; salen en orden de lote | Barajar y cortar; muestrear por probabilidad, que no da cantidad exacta | S 2026-10-23 | spec 010 | Vigente |
| D-54 | La cancelación sale 60 s después de la original | — | S 2026-10-23 | spec 010 | Vigente (`VOID_DELAY`); hipótesis |
| D-55 | El reverso no repite DE 18, 22, 25 ni 38; sus valores salen de la petición, no de los bytes | — | S 2026-10-23 | spec 010 | Vigente |
| D-56 | `cause` es un metadato y no viaja en el mensaje | Llevarla en el mensaje: el perfil no tiene campo para ella | S 2026-10-23 | spec 010 | Vigente; hoy vale `void`, `timeout` o `retry` |
| D-57 | DE 37 y DE 90 vinculan el reverso con su original; la institución reenviadora va en ceros | Modelar la institución reenviadora | S 2026-10-23 | spec 010 | Vigente |
| D-58 | Un `KeyError` solo sale de registros elegidos; una ida y vuelta distinta cuenta como fallo del reverso | Validar todos los registros por adelantado | Arquitecto 2026-10-23 | review 010 O2 | Vigente |
| D-59 | El timeout alcanza a aprobadas y declinadas: el adquirente no conoce el resultado | Limitarlo a aprobadas | S 2026-10-28 | spec 011 | Vigente; UC-05 lo recoge |
| D-60 | Primero se eligen las cancelaciones y después los timeouts entre el resto; nadie se reversa dos veces | — | S 2026-10-28 | spec 011 | Vigente |
| D-61 | Cantidad de timeouts: `candidatas × tasa // 1000` | — | S 2026-10-28 | spec 011 | Vigente |
| D-62 | El reverso por timeout sale 30 s después de la original | — | S 2026-10-28 | spec 011 | Vigente; hipótesis |
| D-63 | Cancelación y timeout tienen los mismos campos; solo cambian `cause` y la hora | — | S 2026-10-28 | spec 011 | Vigente si hay respuesta; sin ella, D-74 |
| D-64 | `timeout_per_mille` es opcional y vale 0 por defecto | — | S 2026-10-28 | spec 011 | Vigente |
| D-65 | El contrato fija propiedades (cantidades, causas, orden, determinismo), no qué índices salen | — | S 2026-10-28 | spec 011 | Vigente |
| D-66 | `first_index` del error es la posición en la salida de reversos, no en el lote | — | S 2026-10-28 | spec 011 | Vigente |
| D-67 | Se conservan los alias `REVERSAL_CAUSE` y `REVERSAL_DELAY` hasta la próxima spec del módulo | Quitarlos en la 011 | E 2026-10-28 | review 011 O3 | **Retirada**: la spec 013 los eliminó |
| D-68 | Los reversos van en un archivo aparte y se cruzan por `original_index` | Mezclarlos con las transacciones | P 2026-10-28 | spec 012 | Vigente |
| D-69 | Esquema 2: `index` desde 0, hora sin zona, `label` nulo y tupla vacía válida | — | S 2026-10-28 | spec 012 | Vigente en la biblioteca; **la CLI usa el esquema 3 (D-75, D-76)** |
| D-70 | La exportación de reversos reutiliza `write_jsonl` y arma las líneas de forma perezosa | Reescribir la escritura; construir antes la lista, que adelantaría errores | E 2026-10-28 | review 012 | Vigente; D-75 añade la validación del esquema |
| D-71 | `timestamp` sin convertir a UTC | Normalizar a UTC | E 2026-10-28 | review 012 O2 | Vigente |
| D-72 | `wire_hex` son los bytes del registro, sin recodificar; los campos van en orden numérico | Recodificar, que ocultaría bytes distintos; ordenar las claves como texto | E 2026-10-28 | review 012 | Vigente |

### 3.5 Desde la spec 013 (D-73 a D-92)

Registradas por primera vez en la v1.0 de esta DTS. La fecha es la de aprobación de la spec. Todas están vigentes.

| ID | Decisión | Alternativa descartada y motivo | Acordada | Fuente |
|---|---|---|---|---|
| D-73 | El códec admite 0401 y 0411, con los campos del 0400 y el 0410 | — | 2026-10-31 | spec 014 |
| D-74 | Solo se reintentan los timeouts: de 1 a 3 repeticiones cada 30 s, con el mismo STAN y DE 90. Solo la última recibe respuesta | Reintentar también cancelaciones | 2026-10-31 | spec 015 |
| D-75 | Esquema 3 de reversos: añade `retry_of` y admite `response` nulo | Deducir el esquema del contenido | 2026-12-07 | spec 016 |
| D-76 | CLI en español con el subcomando `lote`; reversos siempre en esquema 3 | Opciones en inglés; dejar elegir el esquema | 2026-12-07 | spec 017 |
| D-77 | Un error de uso (2) gana sobre uno de destino (3); los dos destinos se comprueban antes de escribir | Comprobar los destinos antes de generar | 2026-12-07 | spec 017 |
| D-78 | Autorizador por reglas con estado en memoria; el orden de las reglas es fijo y la igualdad aprueba | Servidor TCP (en esa spec) | 2026-12-09 | spec 018 |
| D-79 | Capa `usecases` y raíz común de errores `Iso8583SimError` | Features con puertos; dejar todo en `app` | 2026-12-11 | spec 019 |
| D-80 | Códigos 5 (error propio no previsto) y 1 (bug, con traza en un archivo) | Mostrar la traza en pantalla | 2026-12-11 | spec 020 |
| D-81 | Capa `domain` sin E/S para las reglas que combinan features | Reglas dentro de `usecases` | 2026-12-15 | spec 023; `02a` §2.2b |
| D-82 | Saldo de cada cuenta calibrado al gasto esperado de su tarjeta | Saldo fijo: los rechazos dependían del tamaño del lote | 2026-12-12 | spec 022 |
| D-83 | Un solo comando de verificación con ruff, mypy, contratos y pruebas | Comandos sueltos | 2026-12-15 | spec 024 |
| D-84 | `--autorizar`: los reversos salen del lote ya autorizado, y los errores del autorizador dan 5 | Mapearlos a 2: culparía a un parámetro que no los causa | 2026-12-16 | spec 025 |
| D-85 | Perfil de gasto por tarjeta (`spend_factor`), que gobierna los montos de POS y ECOM | Mediana observada en el lote; un perfil por canal | 2026-12-18 | spec 027 |
| D-86 | `label` nulo significa «no se sabe»; con cualquier opción de fraude, todas las líneas llevan etiqueta | Tratar nulo como «no es fraude» | 2026-12-22 | spec 029 |
| D-87 | Monto atípico de 10 a 30 veces lo habitual, solo en POS y ECOM; el tope de monto va por moneda y es igual para compras normales | Un tope distinto, que delataría el fraude | 2026-12-22 | spec 029 |
| D-88 | Ráfaga de 3 a 5 compras en 10 minutos o menos con montos habituales; solo la delata la velocidad | Una tasa única con lista de patrones | 2026-12-22 | spec 030 |
| D-89 | Cantidad de fraude exacta; si no cabe, es un error | Entregar menos sin avisar | 2026-12-22 | specs 029 y 030 |
| D-90 | Una sola comprobación de ida y vuelta para los cuatro pasos; el error dice en cuál falló | Una comprobación por módulo | 2026-12-23 | spec 031 |
| D-91 | Python 3.13 y 3.14 | Pasar solo a 3.14 | 2026-12-26 | spec 032 |
| D-92 | Un permiso denegado al consultar una ruta no se toma por «no existe» | `Path.exists` y similares, que en 3.14 lo esconden | 2026-12-26 | spec 032 |

## 4. Arquitectura `[as-built]`

Capas con features independientes: `app → usecases → domain → features → shared`. Una capa solo importa de las que están debajo. No es arquitectura hexagonal, porque no existen puertos (`02a` §1 y A-01).

```mermaid
flowchart TB
  subgraph app
    cli[cli]
    main[main · GET /health]
  end
  subgraph usecases
    exp[export] ~~~ expr[export_reversals]
    rev[reversals] ~~~ aut[batch_authorization]
    frau[fraud]
    bat[batch]
  end
  subgraph domain
    drev[reversals] ~~~ dacc[accounts] ~~~ dfra[fraud]
    dbat[batch] ~~~ dauth[authorizer]
  end
  subgraph features
    codec[codec] ~~~ gen[generation] ~~~ fexp[export]
  end
  shared[shared · Iso8583SimError]
  cli --> exp & expr & rev & aut & frau & bat
  aut --> frau --> bat
  aut --> bat
  rev --> bat
  exp --> fexp
  expr --> fexp
  bat --> dbat
  rev --> drev
  frau --> dfra
  aut --> dacc
  drev --> dbat
  dfra --> dbat
  dacc --> dauth
  dbat --> codec & gen
  dauth --> codec
  codec --> shared
  gen --> shared
  fexp --> shared
```

Fuente: los `import` de `src/iso8583sim/`. Se omiten algunas dependencias hacia capas inferiores para que se lea.

| Componente | Responsabilidad | Ruta en `src/iso8583sim/` | Specs que lo tocaron |
|---|---|---|---|
| CLI | Argumentos, orden de validación, códigos de salida y log de errores | `app/cli.py` | 017, 019, 020, 024 a 026, 029 a 032 |
| API | Estado del servicio | `app/main.py` | 001 |
| Lote | Genera, codifica y comprueba la ida y vuelta | `usecases/batch.py` | 808, 019, 023, 031 |
| Inyección de fraude | Aplica los dos patrones y etiqueta el lote | `usecases/fraud.py` | 029 a 031 |
| Autorización del lote | Pasa cada 0200 por el autorizador, en orden | `usecases/batch_authorization.py` | 022, 023, 025, 028 a 031 |
| Reversos | Ejecuta la generación de reversos y repeticiones | `usecases/reversals.py` | 010, 011, 013, 015, 019, 023, 024, 028, 031 |
| Exportaciones | Registro → línea JSON | `usecases/export.py`, `usecases/export_reversals.py` | 009, 012, 016, 019, 023, 024, 029 |
| Registro y mapeo | `BatchRecord`, `FraudLabel`, transacción → 0200/0210 | `domain/batch.py` | 023, 029; la regla viene de la 808 |
| Reglas de fraude | Qué registros cambian y cómo | `domain/fraud.py` | 029 a 031 |
| Reglas de reversos | Elección, horas, STAN y DE 90 | `domain/reversals.py` | 023, 028; las reglas vienen de la 010, la 011 y la 015 |
| Autorizador | Decide DE 39 y lleva saldo y límites | `domain/authorizer.py` | 018, 019, 023, 024 |
| Cuentas | Una cuenta sintética por tarjeta | `domain/accounts.py` | 022, 023, 027 |
| Códec | `Message`, `encode`, `decode` | `features/codec/` | 003, 004, 014, 019, 024 |
| Generación | PAN, emisores, tarjetas, aceptadores y transacciones | `features/generation/` | 005 a 007, 019, 020, 024, 027 a 030 |
| Escritura | JSONL atómico y consulta de rutas | `features/export/jsonl.py` | 009, 019, 020, 032 |
| Raíz de errores | `Iso8583SimError` | `shared/errors.py` | 019 |

**Qué hace cumplir la arquitectura.** Ocho contratos de `import-linter` en `pyproject.toml`, cada uno con canarios que comprueban que se rompe cuando debe (`tests/architecture/`). Otra prueba limita los módulos que `domain`, `codec`, `generation` y `usecases` pueden importar, y prohíbe en ellos la E/S, el azar global y el reloj. La excepción son `usecases/export*.py`, que pueden usar `pathlib` y `features.export`. La prueba mira nombres escritos en el código, así que no detecta un rodeo deliberado. **Ninguna prueba detecta** una regla de negocio escrita en `app`; eso lo juzga la revisión de arquitectura (`02a` §3).

### 4.1 Pruebas

| Carpeta | Qué cubre |
|---|---|
| `tests/features/codec/` | Vectores, propiedades, contraste con `pyiso8583`, entradas corruptas y 0401/0411 |
| `tests/features/generation/` | PAN, tarjetas, aceptadores, transacciones, perfil de gasto y límites |
| `tests/features/export/` | Escritura atómica, errores de destino y consulta de rutas |
| `tests/domain/` | Autorizador, cuentas, mapeo, reglas de fraude y numeración de reversos |
| `tests/usecases/` | Lote, autorización, fraude, reversos, ida y vuelta y exportaciones |
| `tests/app/` | CLI: opciones, orden de validación, destinos, errores y códigos de salida |
| `tests/architecture/` | Contratos con canarios, módulos sin E/S, jerarquía de errores, calidad y rutas |

Las pruebas del lote sustituyen `encode` y `decode` donde los importa `usecases/batch.py`, para provocar fallos de ida y vuelta.

## 5. Flujos principales `[as-built]`

### 5.1 Generar y exportar un lote (UC-03, UC-04 y UC-06)

```mermaid
sequenceDiagram
  actor Op as Operador
  participant C as app.cli
  participant U as usecases
  participant D as domain
  participant F as features
  Op->>C: iso8583sim lote …
  C->>C: coherencia de opciones (2)
  C->>U: generar el lote
  U->>F: pool de tarjetas y transacciones
  U->>D: transacción → 0200/0210
  U->>F: codificar y decodificar cada mensaje
  opt --fraude-por-mil o --rafaga-por-mil
    U->>D: elegir ráfagas y luego montos atípicos
    U->>F: ida y vuelta de lo cambiado
  end
  opt --autorizar
    U->>D: decidir cada 0200, en orden y con saldo
    U->>F: ida y vuelta de cada 0210
  end
  opt --reversos-salida
    U->>D: elegir originales y armar reversos
    U->>F: ida y vuelta de cada reverso
  end
  C->>C: comprobar los dos destinos (3)
  C->>U: exportar
  U->>F: escribir .part y renombrar
  C-->>Op: lote: N -> ruta
```

Fuentes: `_run_lote` y `_generate` en `app/cli.py`; `usecases/*.py`.

El orden importa en tres puntos:
- El fraude va **antes** de la autorización: el autorizador ve los montos y tarjetas ya cambiados.
- Los reversos van **después**: solo se cancelan transacciones aprobadas en el lote final.
- Los destinos se comprueban tras generar. Un destino malo se descubre al final, pero antes de escribir nada.

### 5.2 Timeout con repeticiones (UC-05)

```mermaid
sequenceDiagram
  participant A as Adquirente
  participant E as Emisor
  A->>E: 0200 (hora t)
  E-->>A: 0210
  Note over A: la respuesta se da por perdida
  A->>E: 0400 (t + 30 s)
  Note over E: sin respuesta
  A->>E: 0401 (t + 60 s), mismo STAN y DE 90
  E-->>A: 0411 con DE 39 = 00
```

Fuente: `domain/reversals.py` y `usecases/reversals.py`. El ejemplo tiene una repetición; puede haber hasta tres, cada 30 s. Una cancelación sale 60 s después de la original y siempre recibe su 0410.

### 5.3 Decisión del autorizador

Las reglas se aplican en este orden y gana la primera que se cumple (`Authorizer._decide`):

| Orden | Condición | DE 39 |
|---|---|---|
| 1 | El PAN no tiene cuenta | `14` |
| 2 | Tarjeta perdida / robada / bloqueada | `41` / `43` / `62` |
| 3 | La operación no es compra (`00`) ni retiro (`01`) | `12` |
| 4 | Monto cero | `13` |
| 5 | La moneda no es la de la cuenta | `57` |
| 6 | Comercio electrónico no habilitado en la cuenta | `57` |
| 7 | El retiro supera el límite diario de cajero | `61` |
| 8 | El monto supera el disponible | `51` |
| 9 | Ninguna de las anteriores | `00` |

Solo una aprobación cambia el estado: descuenta el disponible, suma al uso diario de cajero y avanza el contador de DE 38. **Los reversos no devuelven saldo**, porque se generan después de autorizar. En lotes generados por la CLI no pueden aparecer `14`, `12`, `13` ni el `57` por moneda [inferencia: las cuentas salen del mismo pool, y el generador solo produce operaciones `00` y `01`, montos positivos y la moneda del emisor].

La cuenta de cada tarjeta parte de un disponible de `max(50 000, gasto esperado) × holgura`. El gasto esperado depende de la actividad de la tarjeta, del tamaño del lote y de su perfil de gasto; la holgura es lognormal de mediana 2,5 y sigma 0,5. En pesos, el mínimo se multiplica por 18. Fuente: `domain/accounts.py`.

### 5.4 Códigos de salida de la CLI

| Código | Significado | Origen |
|---|---|---|
| 0 | Éxito | — |
| 1 | Bug: una línea en stderr y la traza en `error-*.log` | Cualquier excepción que no sea propia |
| 2 | Uso o parámetros | argparse, coherencia de opciones, `InvalidParameterError` |
| 3 | Destino o escritura | `_destination_error`, `ExportError` |
| 4 | Un mensaje no hizo la ida y vuelta por el códec | `BatchError`, con el paso que falló |
| 5 | Error propio no previsto | Otra subclase de `Iso8583SimError` |

La CLI valida en este orden y se queda con el primer fallo: sintaxis de argumentos (2), coherencia de opciones (2), destinos distintos (2), parámetros y generación (2 o 4), destinos utilizables (3) y escritura (3).

### 5.5 Codificar y decodificar (UC-01 y UC-02)

```mermaid
sequenceDiagram
  participant L as Llamador
  participant C as encode / decode
  participant P as PROFILE
  L->>C: Message o bytes
  C->>P: MTI, campos permitidos, tipo y longitud
  alt cumple el perfil
    C-->>L: bytes o Message
  else no cumple
    C-->>L: CodecError, con el DE si aplica
  end
```

Fuente: `features/codec/codec.py`. `decode` rechaza además mensajes truncados, bytes sobrantes, prefijos de longitud no numéricos o en cero, y un bit 1 activo sin campos secundarios. Nunca devuelve un resultado parcial.

### 5.6 Generar tarjetas y transacciones (UC-03)

1. **Pool** (`build_card_pool`): reparte las cuotas por emisor, sortea secuencias distintas dentro de cada uno, mezcla las parejas y crea cada tarjeta con su PAN, su actividad y su perfil de gasto.
2. **Sorteos por transacción**, en este orden: día, hora, minuto, segundo, tarjeta (según actividad), canal, aceptador, modo de entrada (solo POS), importe, respuesta y código de autorización (solo si la respuesta es `00`).
3. **Numeración:** se ordena por hora, de forma estable, y después se asignan STAN y RRN.

Cambiar el orden de los sorteos cambia todos los lotes de una misma semilla. Fuentes: `features/generation/cards.py` y `transactions.py`.

### 5.7 Escritura atómica (UC-04)

```mermaid
sequenceDiagram
  participant L as Llamador
  participant W as write_jsonl
  participant D as Disco
  L->>W: ruta, registros y overwrite
  alt ruta o destino no válidos
    W-->>L: ExportError, sin crear nada
  else válidos
    W->>D: escribir destino.part, flush y fsync
    alt todo bien
      W->>D: os.replace de .part a destino
      W-->>L: líneas escritas
    else cualquier fallo
      W->>D: borrar .part
      W-->>L: excepción, y el destino queda como estaba
    end
  end
```

Fuente: `features/export/jsonl.py`. El borrado del `.part` es de mejor esfuerzo: si también falla, el `.part` puede quedar.

## 6. Inventario de APIs `[as-built]`

**Exposición:** local; el README la levanta en `127.0.0.1`. La dirección la fija quien arranca `uvicorn`, no el código. **Autenticación:** ninguna. **Versionado:** ninguno.

| Método | Ruta | Propósito | Entrada | Salida | Fuente | Probada |
|---|---|---|---|---|---|---|
| GET | `/health` | Saber si el servicio responde | — | `{"status":"ok"}` | `app/main.py` | Sí (`tests/test_health.py` y [medido]) |

FastAPI publica además `/docs`, `/redoc` y `/openapi.json` por defecto; las tres responden 200 [medido].

**Diseñadas y no implementadas:** codificar (UC-01), decodificar (UC-02) y generar lotes por API. No tienen rutas definidas. Están aplazadas (A-01 de `02a`).

### 6.1 Línea de comandos

`iso8583sim lote`, equivalente a `python -m iso8583sim.app.cli lote`. Las opciones están en `MANUAL.md`, sección 4.

### 6.2 Biblioteca Python

| Función | Módulo (`iso8583sim.…`) | Devuelve |
|---|---|---|
| `encode(message)` / `decode(data)` | `features.codec` | `bytes` / `Message` |
| `build_card_pool(seed, size=3500)` | `features.generation` | tupla de `Card` |
| `generate_transactions(pool, seed, count, start, days=7)` | `features.generation` | tupla de `Transaction` |
| `generate_batch(seed, count, start, days=7, pool=None)` | `usecases.batch` | tupla de `BatchRecord` |
| `inject_fraud(records, seed, rates)` | `usecases.fraud` | tupla de `BatchRecord` etiquetados |
| `generate_authorized_batch(seed, count, start, days=7, fraud=None)` | `usecases.batch_authorization` | tupla de `BatchRecord` |
| `authorize_batch(records, accounts)` | `usecases.batch_authorization` | tupla de `BatchRecord` |
| `generate_reversals(records, seed, per_mille, timeout_per_mille=0, retry_per_mille=0)` | `usecases.reversals` | tupla de `ReversalRecord` |
| `export_batch_jsonl(path, records, overwrite=False)` | `usecases.export` | líneas escritas |
| `export_reversals_jsonl(path, reversals, overwrite=False, *, schema_version=2)` | `usecases.export_reversals` | líneas escritas |
| `Authorizer(accounts).authorize(request)` | `domain.authorizer` | `Message` 0210 |

Ojo: la biblioteca exporta reversos en esquema **2** por defecto y la CLI siempre en el **3**. El esquema 2 rechaza reversos sin respuesta.

Otras piezas públicas:

| Pieza | Módulo | Qué es |
|---|---|---|
| `generate_pan(issuer, sequence)` | `features.generation` | PAN de 16 dígitos |
| `luhn_check_digit(body)` | `features.generation` | Dígito de control |
| `is_luhn_valid(pan)` | `features.generation` | Solo Luhn; `False` ante entradas inválidas, no lanza |
| `is_synthetic_pan(pan)` | `features.generation` | Longitud, prefijo, emisor del catálogo y Luhn; no lanza |
| `usual_amount`, `draw_amount`, `max_amount` | `features.generation` | Monto habitual, sorteo y tope por moneda |
| `build_accounts(pool, seed, count)` | `domain.accounts` | Una cuenta por tarjeta |
| `Authorizer.available(pan)`, `.atm_used(pan, fecha)` | `domain.authorizer` | Estado actual; `KeyError` si no hay cuenta |
| `transaction_to_messages(tx)` | `domain.batch` | El par 0200/0210 sin codificar |
| `round_trip(message)` | `usecases.batch` | Si la ida y vuelta coincide, y los bytes |
| `record_to_dict`, `reversal_to_dict` | `usecases.export`, `usecases.export_reversals` | Diccionario de una línea |
| `write_jsonl(path, records, overwrite=False)` | `features.export` | Escribe cualquier iterable de `dict` |
| `path_mode(path)` | `features.export` | Tipo de ruta, o `None` si no existe |

### 6.3 Validación y excepciones

Gana el primer parámetro inválido, en este orden. Los enteros deben ser `int` exactos: no se acepta `bool` ni `float`.

| Función | Orden | Límites |
|---|---|---|
| `build_card_pool` | `seed`, `size` | `size` de 1 a 100 000 |
| `generate_transactions` | `pool`, `seed`, `count`, `start`, `days` | `count` de 1 a 100 000; `start` a medianoche y sin zona; `days` de 1 a 31; la ventana termina como tarde el 9999-12-30 |
| `generate_batch` | `seed`, y después el orden anterior | Los mismos |
| `inject_fraud` | `records` (sin etiquetar), `seed`, `rates` | Cada tasa de 0 a 100 por mil, y la suma no pasa de 100 |
| `build_accounts` | `pool`, `seed`, `count` | `count` de 1 a 100 000 |
| `authorize_batch` | `records` (tupla no vacía), y después las cuentas, que valida `Authorizer` | Un fallo de las cuentas es `InvalidAccountError` |
| `generate_authorized_batch` | `seed`, el resto de `generate_batch`, y después `fraud` como `rates` | Las tasas se validan con el lote ya generado |
| `generate_reversals` | `records`, `seed`, `per_mille`, `timeout_per_mille`, `retry_per_mille` | Cada tasa de 0 a 1 000 |
| `export_batch_jsonl` | `records` (tupla no vacía), y después `write_jsonl` | — |
| `export_reversals_jsonl` | `reversals` (tupla; puede ser vacía), `schema_version`, coherencia con el esquema, y después `write_jsonl` | Esquema 2 o 3; un reintento va justo detrás de un registro de su mismo original |
| `write_jsonl` | Tipo de `path`, `overwrite`, carácter NUL, carpeta padre y destino | Un iterable vacío escribe un archivo vacío |

| Excepción | Cuándo | Datos |
|---|---|---|
| `CodecError` | El mensaje no cumple el perfil | `field` |
| `InvalidParameterError` | Parámetro inválido | `parameter` |
| `BatchError` | Algún mensaje no hizo la ida y vuelta | `failed`, `total`, `first_index`, `stage` |
| `ExportError` | Destino, contenido no serializable o error de disco (`parameter` nulo en el último caso) | `parameter` |
| `InvalidAccountError` | Cuenta mal formada o PAN repetido | `index`, `field` |
| `InvalidRequestError` | El autorizador recibe algo que no es un 0200 válido | — |

Todas heredan de `Iso8583SimError`. `BatchError` se lanza después de procesar todos los registros. En `generate_reversals`, un registro **elegido** al que le falte un campo que se copia propaga `KeyError`. En `write_jsonl`, un `OSError` del propio iterable también se convierte en `ExportError`; cualquier otra excepción se propaga tal cual.

## 7. Modelos de datos y formatos de mensaje `[as-built]`

### 7.1 Formato del mensaje

MTI (4 dígitos ASCII) + bitmap primario (8 bytes binarios) + bitmap secundario (8 bytes, solo si hay campos por encima del 64) + campos en orden numérico, en ASCII. Los campos variables llevan delante su longitud en 2 dígitos (LL) o 3 (LLL). No hay cabecera de red.

| DE | Contenido | Formato | 0200 | 0210 | 0400 / 0401 | 0410 / 0411 |
|---|---|---|---|---|---|---|
| 2 | PAN | n..19 LL | O | O | O | O |
| 3 | Código de proceso | n6 | O | O | O | O |
| 4 | Monto, en unidades menores | n12 | O | O | O | O |
| 7 | Fecha y hora de transmisión (MMDDhhmmss) | n10 | O | O | O | O |
| 11 | STAN | n6 | O | O | O | O |
| 12 | Hora local (hhmmss) | n6 | O | O | O | O |
| 13 | Fecha local (MMDD) | n4 | O | O | O | O |
| 18 | MCC del comercio | n4 | O | P | P | P |
| 22 | Modo de entrada | n3 | O | P | P | P |
| 25 | Condición del punto de venta | n2 | O | P | P | P |
| 32 | Institución adquirente | n..11 LL | O | O | O | O |
| 37 | RRN | an12 | O | O | O | O |
| 38 | Código de autorización | an6 | — | C | — | — |
| 39 | Código de respuesta | an2 | — | O | — | O |
| 41 | Terminal | ans8 | O | O | O | O |
| 42 | Comercio | ans15 | O | O | O | O |
| 48 | Datos adicionales | ans..999 LLL | P | P | — | — |
| 49 | Moneda | n3 | O | O | O | O |
| 90 | Datos del mensaje original | n42 | — | — | O | O |

O: obligatorio. P: permitido; el simulador no lo genera. C: solo si DE 39 es `00`. —: no permitido. Fuente: `PROFILE` en `features/codec/codec.py`.

`n` son dígitos; `an`, letras sin acento, dígitos y espacio; `ans`, cualquier carácter ASCII imprimible. `Message` es inmutable y guarda `mti` y `fields` (DE → texto, sin el prefijo de longitud).

### 7.2 Datos sintéticos

| Dato | Regla | Constante |
|---|---|---|
| PAN | `999999` + emisor (2) + secuencia (7) + Luhn | `SYNTHETIC_PREFIX` |
| Emisores | `00` débito US, `01` crédito US, `02` débito MX, `03` crédito MX; cuotas 35/25/25/15 % | `ISSUERS`, `ISSUER_WEIGHTS` |
| Tarjetas | 3 500; actividad Pareto 1,5 con tope 100 | `DEFAULT_POOL_SIZE`, `ACTIVITY_CAP` |
| Perfil de gasto | Lognormal de mediana 1 y sigma 0,6, entre 0,1 y 10 | `SPEND_SIGMA`, `SPEND_CAP` |
| Aceptadores | 58 fijos: 48 terminales POS, 6 cajeros y 4 comercios en línea | `ACCEPTORS` |
| Canal | POS 70 %, ATM 10 %, ECOM 20 % | `CHANNEL_WEIGHTS` |
| Hora | 24 pesos, con mínimo de madrugada y máximo a mediodía | `HOUR_WEIGHTS` |
| Monto POS / ECOM | Lognormal; medianas 3 000 / 4 500 centavos, × 18 en pesos, × perfil | `POS_MEDIAN`, `ECOM_MEDIAN`, `AMOUNT_SCALE` |
| Límites del monto POS / ECOM | Mínimo 500; máximo 1 000 000 en dólares y 18 000 000 en pesos | `MIN_AMOUNT`, `max_amount` |
| Monto ATM | Denominaciones fijas por moneda | `ATM_AMOUNTS` |
| Respuesta sin autorizador | `00` 94 %, `51` 3 %, `05` 1,2 %, `91` 0,8 %, `55` 0,5 %, `96` 0,3 %, `61` 0,2 % | `RESPONSE_WEIGHTS` |
| Cuentas | Activas 97 %, bloqueadas 1,5 %, perdidas 1 %, robadas 0,5 %; ECOM habilitado en 90 % | `domain/accounts.py` |
| Límite diario de cajero | 50 000 débito y 30 000 crédito, × 18 en pesos | `ATM_DAILY_LIMITS` |

Los códigos de campo por canal son una convención del simulador: POS `000000`, entrada `051`/`071`/`021` y condición `00`; ATM `010000`, `051` y `00`; ECOM `000000`, `010` y `59`.

**Emisores**

| Código | País | Producto | Esquema | Prefijo del PAN | Cuota en 3 500 tarjetas |
|---|---|---|---|---|---|
| `00` | `840` | débito | `alpha` | `99999900` | 1 225 |
| `01` | `840` | crédito | `beta` | `99999901` | 875 |
| `02` | `484` | débito | `alpha` | `99999902` | 875 |
| `03` | `484` | crédito | `beta` | `99999903` | 525 |

**Luhn.** De derecha a izquierda, se duplica una cifra de cada dos empezando por la última; si el doble pasa de 9, se le resta 9; el dígito es `(10 − suma % 10) % 10`. Ejemplos sintéticos: `9999990000000006` (emisor `00`, secuencia 0) y `9999990112345679` (emisor `01`, secuencia 1234567) [medido].

**Aceptadores.** `m` va de 1 a 24, con dos terminales `j` cada uno; `a`, de 1 a 6; `e`, de 1 a 4.

| Canal | Comercio (DE 42) | Terminal (DE 41) | Adquirente (DE 32) | MCC (DE 18) |
|---|---|---|---|---|
| POS | `MER` + `m` en 12 dígitos | `T` + `2(m−1)+j` en 7 dígitos | `(m−1) % 3` de la lista | `5411`, `5812`, `5541`, `5311`, `5912`, `5999`; cuatro comercios cada uno |
| ATM | `ATM` + `a` en 12 dígitos | `A` + `a` en 7 dígitos | `(a−1) % 3` | `6011` |
| ECOM | `WEB` + `e` en 12 dígitos | `W` + `e` en 7 dígitos | `(e−1) % 3` | `5964`, `5732`, `4899`, `5818`, uno por comercio |

Adquirentes: `40000000001`, `40000000002` y `40000000003`.

**Valores de los sorteos**

| Constante | Valor |
|---|---|
| `HOUR_WEIGHTS`, horas 0 a 23 | 1, 1, 1, 1, 1, 2, 4, 8, 12, 14, 15, 16, 18, 16, 14, 14, 15, 16, 16, 14, 10, 6, 3, 2 (suma 220) |
| `POS_SIGMA` / `ECOM_SIGMA` | 1,0 / 1,2: dispersión total del canal, incluido el perfil de gasto |
| `ATM_AMOUNTS` en dólares | 2 000, 4 000, 6 000, 10 000 y 20 000 |
| `ATM_AMOUNTS` en pesos | 20 000, 50 000, 100 000, 200 000 y 300 000 |
| `ATM_AMOUNT_WEIGHTS` | 20, 25, 15, 30 y 10 |
| `POS_ENTRY_MODES` | `051` 70 %, `071` 25 %, `021` 5 % |

Cada monto de POS y ECOM se sortea con `sqrt(sigma² − 0,6²)` alrededor de la mediana del canal por el perfil de la tarjeta. Con la semilla 42, el 10 % de tarjetas más activas reúne el 43 % de la actividad [medido].

**Campos de `Transaction`**

| Campo | Regla |
|---|---|
| `timestamp` | Dentro de la ventana; sin zona |
| `card`, `acceptor` | Tarjeta según su actividad; aceptador uniforme dentro del canal |
| `amount`, `currency` | Unidades menores; moneda del país del emisor |
| `processing_code`, `pos_entry_mode`, `pos_condition_code` | Convención por canal |
| `stan` | Posición en el lote ordenado más uno, en 6 dígitos |
| `rrn` | Último dígito del año + día del año (3) + hora (2) + STAN (6); único en el lote |
| `response_code`, `auth_code` | `auth_code` solo existe si la respuesta es `00` |

**Azar.** Hay siete generadores, todos derivados de la semilla. Pool, transacciones y reversos crean cada uno el suyo con `seed`; el perfil de gasto, las cuentas, el monto atípico y la ráfaga usan `spend:seed`, `accounts:seed`, `fraud:seed` y `burst:seed`. Así, pedir fraude o autorización no cambia las tarjetas, los comercios ni las horas del lote base. La ráfaga sí reasigna la tarjeta en los registros que elige.

**Semillas negativas.** Se aceptan, pero `random.Random` ignora el signo de un entero. Las semillas 5 y −5 dan las mismas tarjetas, comercios y horas, y solo cambian los perfiles de gasto, las cuentas y el fraude, que usan la semilla como texto. En un lote de 1 000, las 1 000 tarjetas y horas coincidieron [medido]. Para lotes distintos hay que usar semillas de distinto valor absoluto.

### 7.3 De la transacción al 0200/0210

| DE | Origen | 0200 | 0210 |
|---|---|---|---|
| 2 | `card.pan` | sí | sí |
| 3 | `processing_code` | sí | sí |
| 4 | `amount`, con ceros hasta 12 dígitos | sí | sí |
| 7, 12, 13 | `timestamp` como `MMDDhhmmss`, `hhmmss` y `MMDD` | sí | sí |
| 11, 37 | `stan`, `rrn` | sí | sí |
| 18, 22, 25 | `acceptor.mcc`, `pos_entry_mode`, `pos_condition_code` | sí | no |
| 32, 41, 42 | Adquirente, terminal y comercio del aceptador | sí | sí |
| 38 | `auth_code`, solo si la respuesta es `00` | no | condicionado |
| 39 | `response_code` | no | sí |
| 49 | `currency` | sí | sí |

DE 7 y DE 12/13 llevan la misma hora: el simulador no modela zona horaria ni convierte a UTC. Un consumidor que espere DE 7 en UTC y DE 12/13 en hora local no verá diferencia entre ambos.

Fuente: `transaction_to_messages` en `domain/batch.py`. Con `--autorizar`, el 0210 lo arma el autorizador con estos mismos campos, y DE 38 es un contador de aprobaciones de 6 dígitos.

### 7.4 De la petición original al reverso

| DE | 0400 y 0401 | 0410 y 0411 |
|---|---|---|
| 2, 3, 4, 32, 37, 41, 42, 49 | Iguales a los de la petición original | Iguales |
| 7, 12, 13 | Hora del intento, sin año | Iguales |
| 11 | `(n + p) % 999 999 + 1`, con `n` = tamaño del lote y `p` = posición del original entre los elegidos, desde 0 | Igual |
| 39 | — | `00` |
| 90 | Vínculo con la original | Igual |

Las repeticiones de una cadena conservan el STAN y el DE 90 y solo cambian la hora. **DE 90, 42 dígitos:**

| Posición | Contenido | Ejemplo sintético |
|---|---|---|
| 1–4 | MTI original | `0200` |
| 5–10 | DE 11 original | `000123` |
| 11–20 | DE 7 original | `0302101530` |
| 21–31 | DE 32 original, con ceros a la izquierda | `00000012345` |
| 32–42 | Institución reenviadora, no modelada | `00000000000` |

Fuente: `domain/reversals.py`.

### 7.5 Archivo del lote, esquema 1

Una línea por transacción, en orden cronológico:

| Clave | Contenido |
|---|---|
| `schema_version` | `1` |
| `index` | Posición desde 0 |
| `timestamp` | `AAAA-MM-DDThh:mm:ss`, sin zona |
| `request` / `response` | `mti`, `wire_hex` (bytes en hexadecimal) y `fields` (DE → texto) |
| `label` | `null`, o `{"fraud": bool, "pattern": "atypical_amount" \| "burst" \| null}` |

### 7.6 Archivo de reversos, esquema 3

Una línea por intento, en el orden de `original_index`, con las repeticiones justo detrás de su 0400. **No está en orden cronológico**: con todas las opciones, un lote de 20 000 tuvo entre 21 y 24 saltos hacia atrás en `timestamp` [medido]. Quien necesite una línea de tiempo debe ordenar por `timestamp`. Si no sale ningún reverso, el archivo queda vacío.

| Clave | Contenido |
|---|---|
| `schema_version` | `3` |
| `record_type` | `"reversal"` |
| `index` | Posición desde 0 en este archivo |
| `original_index` | `index` de la transacción original en el lote |
| `timestamp` | Hora del intento |
| `cause` | `"void"`, `"timeout"` o `"retry"` |
| `retry_of` | `index` del intento anterior si es una repetición; si no, `null` |
| `request` / `response` | Como en el lote; `response` es `null` si nadie respondió |
| `label` | Siempre `null`: la etiqueta se obtiene del lote |

**Esquema 2.** Es el valor por defecto de la biblioteca: igual que el 3, pero con `schema_version` 2, sin `retry_of` y con `response` siempre presente. La CLI no lo produce.

**Serialización de los dos archivos.** UTF-8 con solo caracteres ASCII (el resto sale como `\uXXXX`), JSON compacto sin espacios, sin `NaN`, y `\n` al final de cada línea, también la última. Las claves van en el orden de estas tablas y los campos, en orden numérico de DE. No hay archivo de manifiesto ni «versión de reglas».

Forma de una línea del lote (los valores entre ángulos se sustituyen):

```text
{"schema_version":1,"index":<n>,"timestamp":"AAAA-MM-DDThh:mm:ss","request":{"mti":"0200","wire_hex":"<hex>","fields":{"2":"<PAN>",...}},"response":{"mti":"0210","wire_hex":"<hex>","fields":{...}},"label":null}
```

Forma de una línea de reversos:

```text
{"schema_version":3,"record_type":"reversal","index":<n>,"original_index":<n>,"timestamp":"AAAA-MM-DDThh:mm:ss","cause":"retry","retry_of":<n>,"request":{"mti":"0401",...},"response":null,"label":null}
```

### 7.7 Cantidades exactas

Todas usan división entera, que **trunca**:
- fraude y ráfaga: `cantidad × tasa // 1000`, cada uno;
- cancelaciones: `aprobadas × tasa // 1000`;
- timeouts: `(cantidad − cancelaciones) × tasa // 1000`;
- cadenas con repetición: `timeouts × tasa // 1000`.

## 8. Trazabilidad `[diseño] → [as-built]`

| UC | Specs | Componentes | Estado |
|---|---|---|---|
| UC-01 Codificar | 003, 004, 014 | `features/codec` | Biblioteca hecha; sin API |
| UC-02 Decodificar | 003, 004, 014 | `features/codec` | Biblioteca hecha; sin API |
| UC-03 Generar lote | 005 a 007, 808, 017, 018, 022, 025, 027 | `features/generation`, `usecases/batch`, `usecases/batch_authorization` | Funciona por la CLI |
| UC-04 Exportar | 009, 012, 016, 017 | `usecases/export*`, `features/export` | Funciona por la CLI |
| UC-05 Reversos | 010, 011, 014, 015 | `domain/reversals`, `usecases/reversals` | Funciona por la CLI |
| UC-06 Fraude | 027, 029, 030 | `domain/fraud`, `usecases/fraud` | Cerrado |

### Criterios de UC-01 a UC-05

`03-casos-de-uso.md` los deja sin marcar porque nadie los había revisado uno a uno. Esto es lo que se observó para esta DTS; **marcarlos sigue siendo decisión de quien aprueba**. La review de cada spec `NNN` es `reviews/NNN.md`.

| Criterio | Resultado | Evidencia |
|---|---|---|
| CA-01.1 El bitmap marca los campos presentes | Se cumple en los seis MTI | [medido] 9 000 mensajes al azar, con el bitmap leído aparte |
| CA-01.2 Indicador de longitud correcto | Se cumple | [medido] mismos bytes que pyiso8583 en esos 9 000 |
| CA-01.3 Mismos bytes que pyiso8583 | Se cumple | [medido] y `test_codec.py`, `test_codec_repeat.py` |
| CA-01.4 El error indica el campo | Se cumple al faltar un campo, al llegar vacío o no permitido | [medido] cada campo de cada MTI |
| CA-02.1 Decodificar lo codificado da el original | Se cumple en los seis MTI | [medido] y prueba por propiedades |
| CA-02.2 Mismos campos que pyiso8583 | Se cumple | [medido] los 9 000 |
| CA-02.3 Entrada corrupta: error, sin resultado parcial | Se cumple: da `CodecError`, o un mensaje válido que se recodifica idéntico | [medido] 9 000 corrupciones: cortes, bytes de más y bits cambiados |
| CA-03.1 Mismo resultado byte a byte | Se cumple | [medido] 2 semillas × 20 000 |
| CA-03.2 20 000 en una llamada | Se cumple; el umbral de tiempo sigue sin definir | [medido] de 3 a 4 s; de 5 a 7 s con todas las opciones |
| CA-03.3 PAN del espacio sintético | Se cumple | [medido] `is_synthetic_pan` en todos |
| CA-03.4 Reglas de realismo R1 a R7 | Se cumplen | [medido] R5: mediana menor que la media en las dos monedas. R6: 94 % entre las 6 y las 21 h |
| CA-04.1 Una línea JSON por registro | Se cumple | [medido] |
| CA-04.2 Decodificar los bytes da los campos | Se cumple, también en los reversos | [medido] |
| CA-04.3 Coincide con lo que lee el pipeline | `[por confirmar]` | Depende del pipeline |
| CA-05.1 El 0400 se vincula a su 0200 | Se cumple con DE 37 y DE 90 | [medido] en todos los reversos |
| CA-05.2 Proporción de reversos | Exacta: siempre la que da la fórmula de 7.7 | [medido] tasas 50 y 10 por mil, 20 000: 938 cancelaciones y 190 timeouts con respuestas sorteadas (semillas 7 y 42); 945 y 190 (semilla 7) y 940 y 190 (semilla 42) con `--autorizar` y fraude |

## 9. Restricciones, seguridad y datos

- **Datos:** solo sintéticos. El prefijo `999999` no corresponde a ningún emisor nacional según la premisa de la spec 005, pero **no está reservado para pruebas**. No hay que enviar estos mensajes a una red real.
- **Superficie:** sin red en la CLI. La API no tiene autenticación, así que no debe exponerse fuera de `127.0.0.1`.
- **Archivos:** no sobrescribe sin `--sobrescribir`. Cada archivo es atómico, pero **la pareja no**: si falla la escritura de los reversos, el lote ya escrito se queda.
- **Logs:** la traza de un bug puede contener rutas locales. Los archivos `error-*.log` no se borran solos.
- **Concurrencia:** `Authorizer` guarda su estado en diccionarios sin protección. Sirve para un hilo (A-06 de `02a`).
- **Dependencias de ejecución:** `fastapi` (`>=0.143,<0.144`) y `uvicorn`. La generación y el códec solo usan la biblioteca estándar.
- **Python:** `>=3.13,<3.15`. El CI corre en Linux con 3.14.

**Límites del dataset que afectan a un modelo:**
- El modelo puede aprender el patrón del generador en lugar del fraude real. No sustituye a datos reales.
- DE 39 informa sobre el fraude. Con las semillas 7 y 42, el autorizador aprobó el 83–86 % de los montos atípicos y el 94–95 % de las compras normales [medido]. Un modelo que decide **antes** de autorizar no debe recibir ese campo.
- Sin `--autorizar`, la respuesta es un sorteo independiente del monto, del canal y de la tarjeta.
- No se modelan el día de la semana, la latencia de la respuesta ni la geografía.

### 9.1 Evidencia por spec

Resultado de la suite al aceptar cada spec y de las mutaciones: cambios introducidos a propósito que las pruebas deben detectar. Fuente: `reviews/` y `runs/` del repositorio de proceso. Las cifras son de su fecha y no se repitieron para esta DTS, salvo la última suite.

| Spec | Qué añadió | Integrada | Pruebas que pasan | Mutaciones detectadas |
|---|---|---|---|---|
| 001, 002 | Esqueleto, `/health`, contratos y lock | `0c663b6` | — | — |
| 003, 004 | Códec y refuerzo de sus pruebas | `b03ffd1` | 80 | Las de la review 003, salvo dos redundantes |
| 005 | PAN y emisores | `2ca4caf` | 136 | 10 de 10; de otras 12 de la revisión sobrevivió una, y hoy hay una prueba para ese caso |
| 006 | Tarjetas y aceptadores | `a27265b` | 187 | 13 de 13 |
| 007 | Transacciones | `1304c18` | 249 | 22 de 22 |
| 808 | Lote 0200/0210 | `9f315a3` | 330 | 22 de 22 |
| 009 | Exportación del lote | `6e746a6` | 407 | 29 de 29 |
| 010 | Reversos por cancelación | `2a680e2` | 509 | 44 de 45; la que faltaba la cerró la 011 |
| 011 | Reversos por timeout | `8addf10` | 608 | 67 de 67 |
| 012 | Exportación de reversos | `8f746cd` | 667 | 25 de 26; la que faltaba la cerró un contrato de la 013 |
| 013 | Contratos de imports; retira alias | `625e5e5` | 667 | — |
| 014 | 0401 y 0411 en el códec | `f518dd7` | 692 | 11 de 11 |
| 015 | Repeticiones | `2e2b593` | 801 | 24 de 24 |
| 016 | Esquema 3 | `f54fa9c` | 913 | 31 de 31 |
| 017 | CLI `lote` | `6668621` | 993 | 29 de 29 |
| 018 | Autorizador | `062e1cc` | 1127 | 45 de 45 |
| 019 | Capa `usecases` y raíz de errores | `2fc6df3` | 1151 | 16 de 16 |
| 020 | Errores de la CLI y límite de la ventana | `8e1b783` | 1213 | 33 de 33 |
| 021 | Contratos con canarios | `913c185` | 1225 | 11 de 11 |
| 022 | Autorización del lote | `fe0714a` | 1279 | 39 de 39 |
| 023 | Capa `domain` | `8b796e6` | 1307 | 21 de 21 |
| 024 | Calidad y comando único | `3935561` | 1405 | 33 de 33 |
| 025 | `--autorizar` | `ed26776` | 1459 | 19 de 19 |
| 026 | Reparto interno de la CLI | `a46aa0d` | 1479 | 19 de 19 |
| 027 | Perfil de gasto | `de90f92` | 1505 | 18 de 18 |
| 028 | Correcciones de arquitectura | `c668455` | 1607 | 23 de 23 |
| 029 | Fraude por monto atípico | `2314516` | 1665 | 27 de 27 |
| 030 | Fraude por ráfaga | `22f97ed` | 1777 | 40 de 40 |
| 031 | Una sola ida y vuelta | `ab5d9ff` | 1842 | 31 de 31 |
| 032 | Python 3.13 y 3.14 | `0a28c2b` | 1920 | 16 de 16 |

Desde la 018 no se cuenta una prueba de permisos que se omite al correr como root.

**Límites de esta evidencia.** Construcción y verificación usaron modelos de la misma familia, que pueden compartir puntos ciegos; la revisión del Arquitecto es la capa independiente. En el códec, una mutación que acepta un espacio en el prefijo de longitud LL sobrevivió a las pruebas aleatorias de la 004 y se aceptó.

## 10. Discrepancias abiertas código ↔ diseño

### 10.1 Abiertas

La última revisión de arquitectura acumulada es `reviews/arq-030.md`; sus correcciones entraron en la spec 031. «Sin respaldo» significa que ninguna decisión escrita explica la diferencia.

| # | Qué difiere | Diseño | Código | Respaldo |
|---|---|---|---|---|
| 1 | El operador debía usar una API; hoy usa la CLI | `00-definicion.md`, `01-descripcion.md` | `app/main.py` solo tiene `/health` | A-01 de `02a` |
| 2 | El perfil del códec debía ser intercambiable | `02-stack.md` D2 | `PROFILE` es una constante | A-04 de `02a` |
| 3 | UC-03 pide una «mezcla de MTI» | `03-casos-de-uso.md` | No existe ese parámetro | D-31 |
| 4 | El README y `02-stack.md` indican Python 3.13 | `README.md`, `02-stack.md` D1 | `pyproject.toml` admite 3.13 y 3.14 | `02a` §7: se corrige al retirar 3.13 |
| 5 | El README dice que el códec maneja 0200, 0210, 0400 y 0410 | `README.md`, «Códec»; también el alcance de `03` | El códec admite además 0401 y 0411 | **Sin respaldo**: falta actualizar el texto (spec 014) |
| 6 | El README de generación dice que convertir a mensajes es de `app` | `features/generation/README.md` | Lo hace `domain/batch.py` | **Sin respaldo**: texto anterior a la spec 023 |
| 7 | S-07 dice que solo se modela `void`, y el contexto dice que no hay código ni repositorio | `01-descripcion.md` | Hay tres causas de reverso, y el repositorio existe | **Sin respaldo**: documento sin actualizar |
| 8 | La spec 007 enumera la validación en dos órdenes distintos, y la 005 atribuye el generador a la spec 006 | `specs/007`, `specs/005` | El código sigue el orden del «Contexto mínimo», y el generador es de la 007 | review 007 O1; sin efecto en el código |
| 9 | El README da Windows por «Verificado (spec 002)» | `README.md` | En Windows, `scripts/verificar.py` termina en `FALLA: pytest` (sección 11) | **Sin respaldo**: siete pruebas o archivos de prueba suponen Linux |
| 10 | Los dos destinos se comprueban antes de escribir | D-77 | En Windows, un nombre demasiado largo pasa la comprobación y falla al escribir. Si es el de los reversos, el lote ya quedó escrito [medido] | **Sin respaldo**: caso límite, sale con el código 3 previsto |

Las filas 5 a 8 se resuelven corrigiendo texto. La 9 exige adaptar pruebas, y la 10 es la única que toca el comportamiento, en un caso límite.

### 10.2 Cerradas

| Qué difería | Cómo se cerró |
|---|---|
| El canario de imports ofuscaba `sys.executable` (review 002 O1) | Corregido en la spec 003 |
| Dos mutaciones de `decode` sobrevivían (review 003 O2) | Pruebas nuevas en la spec 004 |
| El README de generación no advertía que el prefijo no está reservado (review 006 O1, D-17) | Restaurado en la spec 007 |
| Ese README daba un motivo circular para «seguro por construcción» (review 007 O3) | La spec 808 cita ISO/IEC 7812-1 e ISO 3166-1 |
| DE 38 dependía también de `auth_code`, sin estar en el contrato (review 808 O1) | Enmienda 1 de la spec 808; D-39 |
| El contrato no decía qué hacer ante un `CodecError` (review 808 O2) | Enmienda 1 de la spec 808; D-38 |
| Un `OSError` del generador se envolvía en `ExportError`, contra el texto de la spec (review 009 O1) | Enmienda 1 de la spec 009, que adopta lo que hace el código |
| UC-05 y D-49 excluían las declinadas, y el timeout las alcanza | UC-05 recoge la excepción; D-59 |

## 11. Supuestos abiertos y puntos `[por confirmar]`

- **S-01, S-02:** que el pipeline lea este JSONL y estas etiquetas sin transformarlos.
- **S-03:** que el pipeline acepte DE 37 y DE 90 como vínculo entre reverso y original.
- **S-04:** que la API siga siendo solo local.
- **S-05:** que unos 20 000 registros sea el tamaño típico.
- **S-06:** que el pipeline no necesite BIN reales.
- **S-07:** que el pipeline use la causa del reverso. Las tres causas ya están modeladas.
- **Umbral de tiempo** de CA-03.2: sin definir. Los topes de las specs 007 a 012 (de 5 a 30 s) eran provisionales.
- **Año en los mensajes:** DE 7 y DE 13 no lo llevan. Una ventana que cruce el 31 de diciembre solo se distingue por el `timestamp` del archivo.
- **Manifiesto o versión de reglas** junto al JSONL: falta saber si el pipeline lo necesita.
- **Parámetros de realismo** (secciones 5.2, 5.3 y 7.2): son hipótesis de modelado, no datos reales.
- **Códigos de DE 3, 22 y 25 por canal:** no contrastados con un esquema real.
- **Premisa del prefijo 999:** no verificada en el texto de la norma.
- **Windows:** hasta la spec 015 la suite se verificó allí. El 2026-12-28, con Python 3.14.11, ruff, mypy y los contratos pasan y pytest no [medido]:
  - `tests/app/test_cli.py` no carga, porque usa `os.geteuid`, que no existe en Windows. Detiene toda la suite (desde la spec 017).
  - De las 1841 pruebas restantes, ejecutadas aparte, pasan 1828, fallan 6 y se omiten 7.
  - Cuatro de los fallos son nombres de 300 caracteres, que Windows trata como ruta inexistente (fila 10 de 10.1); otro busca un ejecutable sin extensión; el último es el del punto siguiente.
- **macOS:** nunca se verificó. Linux se verifica desde el lock en cada cambio (CI).
- **Mismos bytes entre Windows y Linux:** 10 de 10 archivos iguales, con cuatro semillas y hasta 100 000 transacciones [medido]. **No está garantizado:** con la semilla 42, el pool de tarjetas difiere entre los dos sistemas, solo más allá del dígito 15 del peso de actividad [medido]. Ese peso no se exporta. Mover un último dígito en todas las tarjetas no cambió ninguno de 12 lotes de 5 000 [medido], así que una diferencia en un archivo es posible, pero muy improbable.

## 12. Registro de cambios

| Versión | Fecha | Specs incorporadas | Qué cambió |
|---|---|---|---|
| 0.1 | 2026-10-18 | 001, 002 | Primera versión: esqueleto, `/health`, contratos y lock |
| 0.2 | 2026-10-19 | 003, 004 | Códec del perfil neutro. La 0.2.1 corrigió tres hallazgos de la auditoría |
| 0.3 | 2026-10-19 | 005 | PAN y emisores; D-15 a D-17 |
| 0.4 | 2026-10-19 | 006 | Tarjetas y aceptadores; D-18 a D-22. Aprobada el 2026-10-19 |
| 0.5 | 2026-10-19 | 007 | Transacciones; D-23 a D-30. Aprobada el 2026-10-20 |
| 0.6 | 2026-10-21 | 808 | Lote de mensajes; D-31 a D-41. Aprobada el 2026-10-21 |
| 0.7 | 2026-10-23 | 009 | Exportación del lote; D-42 a D-48. Aprobada el 2026-10-23 |
| 0.8 | 2026-10-28 | 010, 011 | Reversos por cancelación y timeout; D-49 a D-67. Aprobada el 2026-10-28 |
| 0.9 | 2026-10-31 | 012 | Exportación de reversos; D-68 a D-72. Aprobada el 2026-10-31 |
| 1.0 | 2026-12-26 | 013 a 032 | Reescritura sobre `60005b5`; D-73 a D-92; medición de CA-03.1 a CA-05.2. No se aprobó: la sustituye la 1.1 |
| 1.1 | 2026-12-26 | — | Une la v0.9 y la v1.0 en un solo documento: las 92 decisiones con su estado, el detalle de formatos y validación, la evidencia por spec y las discrepancias cerradas |
| 1.2 | 2026-12-28 | — | Correcciones de la auditoría de la 1.1: criterios de UC-01 y UC-02 medidos, orden del archivo de reversos, semillas negativas, hora de DE 7, specs por componente y una fila que quedaba fuera de su tabla. Incluye la prueba en Windows del mismo día. Aprobada el 2026-12-28 |

Las auditorías están en `reviews/dts-auditoria-v*.md` (0.2, 0.4 a 0.9 y 1.1). Ninguna aprobación anterior cubre la 1.2.
