# iso8583-simulator

Esqueleto inicial local de un simulador ISO 8583. La API mínima expone `GET /health` en loopback.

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
| Linux/macOS | No verificado |

## Códec

El paquete `iso8583sim.features.codec` ofrece `Message`, `encode(message) -> bytes` y `decode(data: bytes) -> Message`, además de `CodecError` para entradas inválidas. Implementa el perfil neutro ISO 8583:1987 con MTI 0200, 0210, 0400 y 0410, campos ASCII y bitmap binario. Es un códec sintáctico: no incluye cabecera ni framing de red y no valida semántica de negocio (por ejemplo, Luhn, fechas reales ni coherencia de importes).
