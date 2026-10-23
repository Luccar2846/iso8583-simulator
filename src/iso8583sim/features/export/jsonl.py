"""Escritura atómica de registros ``dict`` en un archivo JSONL."""

import json
import os
from collections.abc import Iterable
from pathlib import Path


class ExportError(Exception):
    """La exportación no se pudo completar; ``parameter`` nombra el argumento inválido, si lo hay."""

    def __init__(self, message: str, parameter: str | None = None) -> None:
        super().__init__(message)
        self.parameter = parameter


def _validate_destination(path: object, overwrite: object) -> Path:
    """Aplica las validaciones 2 a 5 del contrato, en orden, y devuelve el destino."""
    if not isinstance(path, (str, Path)) or (isinstance(path, str) and path == ""):
        raise ExportError("path debe ser un str no vacío o un Path", parameter="path")
    if type(overwrite) is not bool:
        raise ExportError("overwrite debe ser un bool", parameter="overwrite")
    destination = Path(path)
    if not destination.parent.is_dir():
        raise ExportError("el directorio padre de path no existe", parameter="path")
    if os.path.lexists(destination) and (not overwrite or not destination.is_file()):
        raise ExportError(
            "el destino ya existe y no se puede sobrescribir", parameter="path"
        )
    return destination


def _encode_line(record: object) -> str:
    """Serializa un registro a una línea JSON compacta, solo ASCII y con ``\\n`` final."""
    if type(record) is not dict:
        raise ExportError("cada registro debe ser un dict", parameter="records")
    try:
        text = json.dumps(
            record, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        )
    except (TypeError, ValueError, RecursionError) as exc:
        raise ExportError(
            "un registro no se puede serializar a JSON", parameter="records"
        ) from exc
    return text + "\n"


def write_jsonl(
    path: str | Path, records: Iterable[dict], overwrite: bool = False
) -> int:
    """Escribe un registro por línea y devuelve cuántas líneas escribió.

    Es atómica: se escribe ``<destino>.part`` y se renombra al final. Si algo falla, el
    destino no se crea ni se modifica y no queda el ``.part``. Un ``OSError`` se envuelve en
    ``ExportError``; cualquier otra excepción (incluida la de un generador) se propaga.
    """
    destination = _validate_destination(path, overwrite)
    part = destination.with_name(destination.name + ".part")
    try:
        iterator = iter(records)
    except TypeError as exc:
        raise ExportError("records debe ser iterable", parameter="records") from exc

    count = 0
    source_error: BaseException | None = None
    try:
        try:
            with open(part, "w", encoding="utf-8", newline="\n") as handle:
                while True:
                    try:
                        record = next(iterator)
                    except StopIteration:
                        break
                    except BaseException as exc:
                        # El fallo es del generador, no de la escritura: se propaga tal cual.
                        source_error = exc
                        break
                    handle.write(_encode_line(record))
                    count += 1
            if source_error is None:
                os.replace(part, destination)
        except OSError as exc:
            raise ExportError(
                f"no se pudo escribir el archivo: {exc}", parameter=None
            ) from exc
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    if source_error is not None:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise source_error
    return count
