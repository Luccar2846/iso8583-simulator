"""Escritura atómica de líneas JSON (JSONL) a partir de diccionarios genéricos."""

import json
import os
from collections.abc import Iterable
from pathlib import Path

from iso8583sim.shared import Iso8583SimError


class ExportError(Iso8583SimError):
    """La exportación no se pudo realizar; ``parameter`` nombra el argumento inválido, si aplica."""

    def __init__(self, message: str, parameter: str | None = None) -> None:
        super().__init__(message)
        self.parameter = parameter


def _validate_destination(path: object, overwrite: object) -> Path:
    """Valida ``path`` y ``overwrite`` en el orden del contrato; no crea nada."""
    if type(path) is not str and not isinstance(path, Path):
        raise ExportError("path debe ser un str o un Path", parameter="path")
    if type(path) is str and path == "":
        raise ExportError("path no puede ser un texto vacío", parameter="path")
    if type(overwrite) is not bool:
        raise ExportError("overwrite debe ser un bool", parameter="overwrite")
    if "\x00" in str(path):
        raise ExportError("path no puede contener el carácter NUL", parameter="path")
    destination = Path(path)
    try:
        if not destination.parent.is_dir():
            raise ExportError("el directorio padre de path no existe", parameter="path")
        if destination.exists() and (not overwrite or not destination.is_file()):
            raise ExportError(
                "el destino ya existe (y no se puede o no se debe sobrescribir)", parameter="path"
            )
    except OSError as exc:
        raise ExportError(f"path no es utilizable: {exc}", parameter="path") from exc
    return destination


def _encode_line(record: object) -> str:
    """Serializa un registro a una línea JSON compacta, solo ASCII y terminada en salto de línea."""
    if type(record) is not dict:
        raise ExportError("cada registro debe ser un dict", parameter="records")
    try:
        return json.dumps(record, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise ExportError(
            f"un registro no se puede serializar a JSON: {exc}", parameter="records"
        ) from exc


def write_jsonl(path: str | Path, records: Iterable[dict], overwrite: bool = False) -> int:
    """Escribe un registro por línea y devuelve cuántas líneas escribió.

    La escritura es atómica: se produce en ``<destino>.part`` y se renombra al final. Ante
    cualquier fallo el destino no se crea ni se modifica y no queda el ``.part``. Un
    ``OSError`` se convierte en ``ExportError``; cualquier otra excepción se propaga.
    """
    destination = _validate_destination(path, overwrite)
    partial = destination.with_name(destination.name + ".part")
    count = 0
    try:
        try:
            with open(partial, "w", encoding="utf-8", newline="\n") as handle:
                for record in records:
                    handle.write(_encode_line(record))
                    count += 1
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(partial, destination)
        except OSError as exc:
            raise ExportError(f"no se pudo escribir el archivo: {exc}") from exc
    except BaseException:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return count
