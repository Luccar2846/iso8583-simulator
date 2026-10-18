"""API local de estado del simulador."""

from fastapi import FastAPI

app = FastAPI(title="iso8583-simulator")


@app.get("/health")
def health() -> dict[str, str]:
    """Indica que el servicio está disponible."""
    return {"status": "ok"}
