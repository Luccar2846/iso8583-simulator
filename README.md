# iso8583-simulator

Simulador local de ISO 8583 con datos sintéticos: genera lotes deterministas de transacciones 0200/0210 y sus reversos (0400/0410), los exporta a JSON Lines con la CLI `iso8583sim lote` y ofrece un autorizador por reglas. La API mínima expone `GET /health` en loopback.

## Windows (PowerShell)

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\lint-imports
.\.venv\Scripts\uvicorn iso8583sim.app.main:app --host 127.0.0.1 --port 8000
```

En otra terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

## Linux/macOS

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m pytest
.venv/bin/lint-imports
.venv/bin/uvicorn iso8583sim.app.main:app --host 127.0.0.1 --port 8000
```

En otra terminal:

```sh
curl http://127.0.0.1:8000/health
```

La respuesta esperada es `{"status":"ok"}`. Para detener Uvicorn, usa `Ctrl+C`.

## Instalación reproducible desde el lock

### Windows (PowerShell)

```powershell
py -3.13 -m venv .venv-readme
.\.venv-readme\Scripts\python -m pip install -r requirements-dev.lock.txt
.\.venv-readme\Scripts\python -m pip install --no-deps -e .
.\.venv-readme\Scripts\python -m pytest
.\.venv-readme\Scripts\lint-imports
```

### Linux/macOS

```sh
python3.13 -m venv .venv-readme
.venv-readme/bin/python -m pip install -r requirements-dev.lock.txt
.venv-readme/bin/python -m pip install --no-deps -e .
.venv-readme/bin/python -m pytest
.venv-readme/bin/lint-imports
```

| Plataforma | Estado de verificación |
|---|---|
| Windows | Verificado (spec 002) |
| Linux | Verificado (CI, `verificar`) |
| macOS | No verificado |

## Verificación

Un solo comando corre, en este orden, `ruff`, `mypy`, `lint-imports` y `pytest`. Se detiene en el primero que falla y sale con 0 solo si pasan los cuatro:

```powershell
.\.venv\Scripts\python scripts\verificar.py
```

```sh
.venv/bin/python scripts/verificar.py
```

La política de calidad está en `pyproject.toml`: umbrales de complejidad de `ruff` (solo fuera de `tests/`), `mypy` sin errores e inventario cerrado de excepciones `# noqa`. La vigila `tests/architecture/test_quality_policy.py`.

## Arquitectura

Las capas, de mayor a menor, son `app > usecases > domain > features > shared`; una capa solo importa de las de su derecha:

- `iso8583sim.app`: puntos de entrada (la CLI `iso8583sim` y la API con `GET /health`).
- `iso8583sim.usecases`: casos de uso: ejecutan el lote, hacen la ida y vuelta por el códec y exportan (lote, reversos, autorización del lote y exportaciones).
- `iso8583sim.domain`: reglas del simulador que combinan features, sin E/S: registro del lote y mapeo 0200/0210, autorizador, reglas de los reversos, cuentas sintéticas, reglas de recargas y compra de paquetes, y sus mensajes ISO 8583.
- `iso8583sim.features`: funcionalidades independientes entre sí (códec, generación y exportación).
- `iso8583sim.shared`: elementos comunes a todas las capas; hoy, la raíz de errores `Iso8583SimError`.

La composición entre features ocurre en `domain` y `usecases`, nunca dentro de `features`.

`lint-imports` hace cumplir ocho contratos:

- `Capas del paquete`: impide que una capa importe de otra superior (por ejemplo, `domain` de `usecases` o `features` de `app`).
- `Features independientes`: impide que el códec, la generación y la exportación se importen entre sí.
- `Casos de uso por capas`: ordena los casos de uso (`export` y `export_reversals` arriba, `reversals` y `batch_authorization` debajo, después `fraud`, y `batch` abajo; los de un mismo nivel no se importan entre sí) e impide los imports hacia arriba.
- `Dominio por capas`: ordena el dominio (`recharge_messages` arriba; `reversals`, `accounts`, `fraud` y `recharges` debajo; después `batch` y `authorizer`; los de un mismo nivel no se importan entre sí).
- `Autorizador solo depende del codec`: impide que el autorizador importe la generación o la exportación.
- `Reversos no dependen de ninguna exportacion`: impide que el caso de uso de reversos importe `iso8583sim.features.export`.
- `Autorizacion del lote no depende de ninguna exportacion`: impide que la autorización del lote importe `iso8583sim.features.export`.
- `Dominio sin E/S`: impide que el dominio, el códec y la generación importen módulos de E/S (`os`, `io`, `sys`, `pathlib`, `tempfile`, `socket`), la API (`fastapi`, `uvicorn`) o la exportación.

Además, `tests/architecture/test_pure_modules.py` recorre el dominio, el códec, la generación y los casos de uso: solo pueden importar una lista corta de módulos de la biblioteca estándar, sin funciones de E/S, azar global ni lectura del reloj. Los casos de uso que exportan pueden además usar rutas (`pathlib`) y `iso8583sim.features.export`, que es quien escribe.

Cada contrato tiene al menos un canario en `tests/architecture/test_contracts_canary.py`: copia el código, agrega un import prohibido y comprueba que `lint-imports` rompe exactamente los contratos esperados (uno solo, salvo que el import alcance por transitividad otro módulo vigilado).

## CLI

```sh
.venv/bin/iso8583sim lote --semilla 42 --cantidad 100 --inicio 2026-01-01 --dias 7 \
  --salida lote.jsonl --reversos-salida reversos.jsonl --reversos-por-mil 50 \
  --timeout-por-mil 10 --reintento-por-mil 10 --sobrescribir
```

Opciones: `--semilla`, `--cantidad`, `--inicio AAAA-MM-DD` y `--salida` son obligatorias; `--dias` (7 por defecto), `--reversos-salida`, `--reversos-por-mil`, `--timeout-por-mil`, `--reintento-por-mil`, `--fraude-por-mil`, `--rafaga-por-mil`, `--sobrescribir` y `--autorizar` son opcionales.

Con `--autorizar`, el autorizador por reglas decide cada 0200 con las cuentas sintéticas del pool de la misma semilla: el 0210 lleva su DE 39 (y el DE 38 si aprueba), y los reversos se eligen entre las transacciones que aprobó. La salida es determinista según la semilla.

Con `--fraude-por-mil N` (de 0 a 100), `cantidad × N // 1000` transacciones de punto de venta o comercio electrónico pasan a ser fraude por monto atípico: su monto es de 10 a 30 veces lo habitual de la tarjeta. Cada línea del lote lleva entonces `label` con `fraud` (`true` o `false`) y `pattern` (`"atypical_amount"`, `"burst"` o `null`). Sin ninguna opción de fraude, `label` es `null`. Los reversos llevan siempre `label` `null`, también los de una compra fraudulenta: se cruzan con el lote por `original_index`. Con `--autorizar`, el autorizador decide sobre los montos ya cambiados. Algunas compras normales también superan 10 veces lo habitual: el monto solo no basta para separar el fraude.

Con `--rafaga-por-mil N` (de 0 a 100), otras `cantidad × N // 1000` transacciones de esos dos canales pasan a ser fraude en ráfaga (`pattern` `"burst"`): grupos de 3 a 5 compras con la misma tarjeta en 10 minutos o menos, con montos habituales en ella. Ninguna transacción cambia de hora, comercio, STAN ni RRN: las compras de la ráfaga toman la tarjeta de la primera. Las dos opciones se pueden combinar si no suman más de 100. Si `cantidad × N // 1000` da 1 o 2, el comando termina con código 2. También si el lote no tiene suficientes compras separadas por 10 minutos o menos; entonces dice cuántas transacciones logró poner en ráfaga. En lotes grandes también hay compras normales con tres o más transacciones en 10 minutos: la velocidad sola no basta para separar el fraude.

Códigos de salida:

- `0`: éxito.
- `1`: error interno; una línea en stderr y la traza completa en un archivo `error-*.log`.
- `2`: error de uso o de parámetros.
- `3`: destino no utilizable o error de escritura.
- `4`: el lote no hace la ida y vuelta por el códec. El mensaje dice cuántos registros fallaron, el índice del primero y el paso: `generación`, `fraude`, `autorización` o `reversos`. En el paso `reversos`, la cantidad y el índice cuentan reversos, no transacciones del lote.
- `5`: error propio no previsto (una sola línea en stderr).

Los logs de error se escriben en el directorio indicado por la variable `ISO8583SIM_LOG_DIR` o, si no existe, en `<temporal>/iso8583sim`.

## Códec

El paquete `iso8583sim.features.codec` ofrece `Message`, `encode(message) -> bytes` y `decode(data: bytes) -> Message`, además de `CodecError` para entradas inválidas. Implementa el perfil neutro ISO 8583:1987 con MTI 0200, 0210, 0400 y 0410, campos ASCII y bitmap binario. Es un códec sintáctico: no incluye cabecera ni framing de red y no valida semántica de negocio (por ejemplo, Luhn, fechas reales ni coherencia de importes).
