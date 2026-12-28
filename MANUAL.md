# Manual de uso · iso8583-simulator

Genera lotes de transacciones de pago sintéticas en formato ISO 8583 y los guarda en archivos JSON Lines, con reversos y fraude etiquetado si los pides. Todo ocurre en tu máquina y con datos inventados.

Describe `master` = `60005b5` (2026-12-26). Los comandos se ejecutaron tal como aparecen en Linux y en Windows 11 (PowerShell 5.1), con Python 3.14. El diseño interno está en `DTS.md`.

## 1. Instalación

Necesitas Python 3.13 o 3.14 y una copia del repositorio. Trabaja siempre desde su carpeta raíz.

**Windows (PowerShell)**

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.lock.txt
.\.venv\Scripts\python -m pip install --no-deps -e .
.\.venv\Scripts\iso8583sim --help
```

**Linux**

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.lock.txt
.venv/bin/python -m pip install --no-deps -e .
.venv/bin/iso8583sim --help
```

Si tienes Python 3.13, cambia `3.14` por `3.13`. Para no escribir la ruta cada vez, activa el entorno: `.\.venv\Scripts\Activate.ps1` en Windows o `source .venv/bin/activate` en Linux. **El resto del manual supone el entorno activado.**

Si PowerShell responde que la ejecución de scripts está deshabilitada, autorízala solo para esa ventana y vuelve a activar: `Set-ExecutionPolicy -Scope Process RemoteSigned`. Pide confirmación: responde `S`, porque con solo Enter se cancela. También puedes no activar nada y escribir `.\.venv\Scripts\iso8583sim` en lugar de `iso8583sim`.

**Para actualizar** una copia que ya tenías: `git pull` y repite los dos `pip install`.

## 2. Tu primer lote

```sh
iso8583sim lote --semilla 42 --cantidad 100 --inicio 2026-01-01 --salida lote.jsonl
```

Respuesta:

```text
lote: 100 -> lote.jsonl
```

Tienes 100 transacciones repartidas en 7 días desde el 1 de enero de 2026, una por línea. Repite el comando con otro nombre de archivo y obtendrás un archivo idéntico: **la semilla decide todo el contenido**. Para tener datos distintos, cambia la semilla. Usa números positivos: 5 y −5 dan las mismas tarjetas y horas.

## 3. Recetas

**Lote típico para el pipeline.** 20 000 transacciones con respuestas coherentes, fraude y reversos:

```sh
iso8583sim lote --semilla 7 --cantidad 20000 --inicio 2026-01-01 --salida lote-7.jsonl --autorizar --fraude-por-mil 10 --rafaga-por-mil 10 --reversos-salida reversos-7.jsonl --reversos-por-mil 50 --timeout-por-mil 10 --reintento-por-mil 500
```

```text
lote: 20000 -> lote-7.jsonl
reversos: 1326 -> reversos-7.jsonl
```

Son 200 fraudes por monto y 200 en ráfaga. Tarda entre 5 y 15 segundos, según la máquina; el lote ocupa 24 MB y los reversos, 1,8 MB.

**Solo fraude por monto, sin autorizador:**

```sh
iso8583sim lote --semilla 1 --cantidad 5000 --inicio 2026-01-01 --salida monto.jsonl --fraude-por-mil 20
```

**Lote sin fraude, pero etiquetado como tal** (sirve de control):

```sh
iso8583sim lote --semilla 1 --cantidad 5000 --inicio 2026-01-01 --salida control.jsonl --fraude-por-mil 0
```

**Solo reversos por timeout.** `--reversos-por-mil` es obligatorio con `--reversos-salida`, así que va en 0:

```sh
iso8583sim lote --semilla 1 --cantidad 5000 --inicio 2026-01-01 --salida base.jsonl --reversos-salida timeouts.jsonl --reversos-por-mil 0 --timeout-por-mil 20
```

**Volver a generar sobre el mismo archivo:** añade `--sobrescribir`.

## 4. Opciones de `iso8583sim lote`

| Opción | Valor | Qué hace |
|---|---|---|
| `--semilla` | entero, **obligatoria** | Decide el contenido. Misma semilla y mismas opciones, mismo archivo |
| `--cantidad` | 1 a 100 000, **obligatoria** | Número de transacciones |
| `--inicio` | `AAAA-MM-DD`, **obligatoria** | Primer día del lote, desde las 00:00:00 |
| `--salida` | ruta, **obligatoria** | Archivo del lote. La carpeta debe existir |
| `--dias` | 1 a 31; por defecto 7 | Duración del lote |
| `--sobrescribir` | sin valor | Permite reemplazar los archivos de salida |
| `--autorizar` | sin valor | Un autorizador con saldos y límites decide cada respuesta. Sin ella, se sortea |
| `--fraude-por-mil` | 0 a 100 | Compras convertidas en fraude por monto atípico |
| `--rafaga-por-mil` | 0 a 100 | Compras convertidas en fraude por ráfaga |
| `--reversos-salida` | ruta | Archivo de reversos. Va junto con `--reversos-por-mil` |
| `--reversos-por-mil` | 0 a 1000 | Cancelaciones, sobre las transacciones aprobadas |
| `--timeout-por-mil` | 0 a 1000; por defecto 0 | Reversos por timeout, sobre las que no se cancelaron |
| `--reintento-por-mil` | 0 a 1000; por defecto 0 | Timeouts cuyo reverso se repite de 1 a 3 veces |

**Las tasas son por mil, no por ciento:** 50 es el 5 %. Las dos de fraude juntas no pueden pasar de 100.

**Las cantidades se truncan.** Con 100 transacciones, `--fraude-por-mil 5` da 0 fraudes, porque 100 × 5 / 1000 no llega a 1. El comando termina bien y no avisa. Cancelaciones, timeouts y repeticiones funcionan igual. Si no sale ningún reverso, su archivo se crea vacío.

## 5. El fraude

| Patrón | `pattern` | En qué consiste |
|---|---|---|
| Monto atípico | `atypical_amount` | Una compra de 10 a 30 veces lo habitual de esa tarjeta, con un tope por moneda |
| Ráfaga | `burst` | De 3 a 5 compras con la misma tarjeta en 10 minutos o menos, con montos normales |

Los dos afectan solo a compras en punto de venta y en línea, nunca a cajeros.

La ráfaga necesita un lote denso. Si no cabe lo pedido, el comando falla y dice cuántas transacciones logró armar. Prueba con más transacciones, menos días o una tasa menor.

**Cómo leer `label`:**
- `null`: no pediste fraude, así que no se sabe. **No es lo mismo que «no es fraude».**
- `{"fraud": false, "pattern": null}`: seguro que no es fraude.
- `{"fraud": true, "pattern": "burst"}`: es fraude, con ese patrón.

**Si entrenas un modelo:**
- El código de respuesta (DE 39) da pistas sobre el fraude cuando usas `--autorizar`. Quítalo si el modelo debe decidir antes de autorizar.
- También hay compras normales muy grandes o muy seguidas. Es intencional.
- Son datos inventados: un buen resultado aquí no garantiza nada con fraude real.

## 6. Los archivos

### Lote

Una línea por transacción, en orden de hora. Así se ve una, con el hexadecimal recortado:

```json
{
  "schema_version": 1,
  "index": 0,
  "timestamp": "2026-01-01T08:16:11",
  "request":  {"mti": "0200", "wire_hex": "3032303072384481…", "fields": {"2": "9999990011979354", "4": "000000000589", "49": "840", "…": "…"}},
  "response": {"mti": "0210", "wire_hex": "3032313072380001…", "fields": {"38": "328914", "39": "00", "…": "…"}},
  "label": null
}
```

- `fields` usa el número de campo ISO como clave, y todos los valores son texto.
- `wire_hex` son los bytes exactos del mensaje.
- `timestamp` es la única fecha con año. No tiene zona horaria.

Los campos que más se usan:

| Campo | Contenido |
|---|---|
| 2 | Número de tarjeta; siempre empieza por `999999` |
| 3 | Operación: `000000` compra, `010000` retiro en cajero |
| 4 | Monto en centavos: `000000000589` son 5,89 |
| 18 | Tipo de comercio (MCC) |
| 25 | `59` si es comercio electrónico |
| 37 | Referencia (RRN), igual en la transacción y en su reverso |
| 39 | Respuesta: `00` es aprobada |
| 42 | Comercio |
| 49 | Moneda: `840` dólar, `484` peso mexicano |

Respuestas que puedes encontrar:

| DE 39 | Significado | Aparece |
|---|---|---|
| `00` | Aprobada | Siempre |
| `51` | Fondos insuficientes | Siempre |
| `61` | Supera el límite de retiro | Siempre |
| `41`, `43`, `62` | Tarjeta perdida, robada o bloqueada | Con `--autorizar` |
| `57` | Comercio electrónico no habilitado | Con `--autorizar` |
| `05`, `55`, `91`, `96` | Rechazo general, PIN incorrecto, emisor no disponible, falla del sistema | Sin `--autorizar` |

### Reversos

Una línea por intento, en el orden de las transacciones originales y con las repeticiones detrás de su primer intento. **No van en orden de hora**: si lo necesitas, ordena por `timestamp`. Además de `request` y `response`, cada una lleva:

| Clave | Contenido |
|---|---|
| `original_index` | El `index` de la transacción original en el archivo del lote |
| `cause` | `void` (cancelación), `timeout` o `retry` (repetición de un timeout) |
| `retry_of` | En una repetición, el `index` del intento anterior dentro de este archivo |
| `response` | `null` si ese intento no tuvo respuesta |
| `label` | Siempre `null`; consulta la etiqueta en el lote |

Usa cada archivo de reversos solo con el lote que salió del mismo comando.

### Leerlos en Python

```python
import json

with open("lote-7.jsonl", encoding="utf-8") as archivo:
    lote = [json.loads(linea) for linea in archivo]
with open("reversos-7.jsonl", encoding="utf-8") as archivo:
    reversos = [json.loads(linea) for linea in archivo]

fraudes = [r for r in lote if r["label"] and r["label"]["fraud"]]
print(len(lote), len(fraudes))

original = lote[reversos[0]["original_index"]]
print(original["request"]["fields"]["37"] == reversos[0]["request"]["fields"]["37"])
```

```text
20000 400
True
```

## 7. Cuando algo falla

El comando termina con un código y, si hay error, escribe el motivo. Para ver el código: `$LASTEXITCODE` en PowerShell o `echo $?` en Linux.

| Código | Qué pasó | Qué hacer |
|---|---|---|
| 0 | Todo bien | — |
| 2 | Una opción falta, sobra o tiene un valor no válido | Corregir el comando |
| 3 | No se puede escribir en la ruta | Revisar la carpeta, los permisos o usar `--sobrescribir` |
| 4 | Un mensaje no sobrevivió a codificarlo y decodificarlo | Es un defecto del simulador: reportarlo con el comando exacto |
| 5 | Error interno conocido | Igual que el 4 |
| 1 | Error interno no previsto | Reportarlo con el comando y el archivo de log que indica el mensaje |

Con los códigos 2 y 4 no se escribe nada. Con el 3 puede quedar el lote ya escrito, si lo que falló fue escribir los reversos.

Algunos mensajes usan el nombre interno del parámetro:

| El mensaje dice | Se refiere a |
|---|---|
| `count` | `--cantidad` |
| `days` | `--dias` |
| `per_mille` | `--reversos-por-mil` |
| `timeout_per_mille` | `--timeout-por-mil` |
| `retry_per_mille` | `--reintento-por-mil` |
| `fraud_per_mille` | `--fraude-por-mil` |
| `burst_per_mille` | `--rafaga-por-mil` |

**Mensajes frecuentes**

| Mensaje | Causa y solución |
|---|---|
| `el destino ya existe y no se puede sobrescribir` | Usa otro nombre o `--sobrescribir`. Si ya lo usaste, la ruta es una carpeta |
| `el directorio padre no existe` | Crea la carpeta antes; el simulador no crea carpetas |
| `--reversos-salida y --reversos-por-mil van juntas` | Añade la que falta |
| `fecha no válida (se espera AAAA-MM-DD)` | Escribe `2026-01-05`, no `2026-1-5` |
| `una ráfaga necesita al menos 3 transacciones` | La tasa da 1 o 2: sube la tasa o la cantidad |
| `no hay compras bastante juntas` | El lote es poco denso para esa ráfaga (sección 5) |
| `unrecognized arguments: --autorizar` | Tu copia es antigua: actualízala (sección 1) |

**Dónde están los logs.** Solo se crean con el código 1, en la carpeta temporal del sistema, dentro de `iso8583sim`. Para cambiarla, define la variable `ISO8583SIM_LOG_DIR`. No se borran solos.

## 8. Uso desde Python

**Codificar, decodificar y detectar un mensaje roto:**

```python
from iso8583sim.features.codec import CodecError, Message, decode, encode

mensaje = Message("0200", {
    2: "9999990011979354", 3: "000000", 4: "000000000589", 7: "0101081611",
    11: "000001", 12: "081611", 13: "0101", 18: "5964", 22: "010", 25: "59",
    32: "40000000001", 37: "600108000001", 41: "W0000001",
    42: "WEB000000000001", 49: "840",
})
datos = encode(mensaje)
print(len(datos), decode(datos) == mensaje)

try:
    decode(datos[:-1])
except CodecError as error:
    print(error, "| campo", error.field)
```

```text
134 True
Mensaje truncado | campo 49
```

El códec no rellena valores: un monto debe llegar con sus 12 dígitos. Tampoco comprueba si la fecha o el número de tarjeta tienen sentido.

**Generar un lote sin escribir archivos:**

```python
from datetime import datetime

from iso8583sim.domain.fraud import FraudRates
from iso8583sim.usecases.batch_authorization import generate_authorized_batch

registros = generate_authorized_batch(7, 1000, datetime(2026, 1, 1), 7, FraudRates(atypical=10, burst=10))
print(len(registros), sum(r.label.fraud for r in registros))
```

```text
1000 20
```

**Probar el autorizador con una cuenta tuya:**

```python
from iso8583sim.domain.authorizer import Account, Authorizer
from iso8583sim.features.codec import Message

peticion = Message("0200", {
    2: "9999990011979354", 3: "000000", 4: "000000000589", 7: "0101081611",
    11: "000001", 12: "081611", 13: "0101", 18: "5964", 22: "010", 25: "59",
    32: "40000000001", 37: "600108000001", 41: "W0000001",
    42: "WEB000000000001", 49: "840",
})
cuenta = Account(pan="9999990011979354", status="active", currency="840",
                 available=1000, ecom_enabled=True, atm_daily_limit=50000)
autorizador = Authorizer((cuenta,))
print(autorizador.authorize(peticion).fields[39], autorizador.available(cuenta.pan))
print(autorizador.authorize(peticion).fields[39])
```

```text
00 411
51
```

La segunda compra se rechaza porque el autorizador recuerda el saldo.

## 9. API local

Hoy solo dice si el servicio está vivo. No genera lotes.

```sh
uvicorn iso8583sim.app.main:app --host 127.0.0.1 --port 8000
```

`http://127.0.0.1:8000/health` responde `{"status":"ok"}`. Se detiene con `Ctrl+C`. No tiene autenticación, así que mantenla en `127.0.0.1`.

## 10. Límites que conviene conocer

- Los números de tarjeta son inventados, pero su prefijo no está reservado para pruebas. No envíes estos mensajes a una red de pagos real.
- Un reverso no devuelve saldo a la tarjeta dentro del lote.
- La respuesta lleva la misma hora que la petición; no se simula demora.
- Un archivo puede cambiar entre versiones del simulador con la misma semilla. Entre Windows y Linux, los 10 archivos comparados salieron idénticos, pero no está garantizado para cualquier semilla. Para repetir un experimento, anota el comando completo y el commit (`git rev-parse HEAD`).

## 11. Comprobar que tu copia está sana

```sh
python scripts/verificar.py
```

**En Linux** tarda uno o dos minutos y debe terminar en `OK`. Si termina en `FALLA:` y un nombre, ese es el paso que no pasó.

**En Windows termina hoy en `FALLA: pytest`** aunque la copia esté sana: algunas pruebas suponen Linux. Para comprobar tu copia, genera el lote de la sección 2 y compara su huella:

```powershell
(Get-FileHash lote.jsonl).Hash
```

Debe ser `417D6DF49C0C2AF7E68E7DE2BEBEC9E5332582B7A418D22AF769448F3D847F9F` en el commit `60005b5`.
