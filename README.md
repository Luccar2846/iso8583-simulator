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
