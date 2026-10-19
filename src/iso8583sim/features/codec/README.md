Este paquete ofrece un códec sintáctico para el perfil neutro ISO 8583:1987 del proyecto.

La API pública contiene `Message`, `encode(message) -> bytes` y `decode(data: bytes) -> Message`.
Las entradas que incumplen el perfil producen `CodecError`.

En el cable, el mensaje comienza con el MTI de cuatro dígitos ASCII.
A continuación lleva el bitmap primario binario de ocho bytes.
Cuando hay campos por encima del 64, el bitmap secundario binario añade otros ocho bytes.
Los campos del perfil se codifican como valores ASCII en orden numérico.

El códec valida sintaxis: campos permitidos, presencia, longitud y caracteres.
No incluye cabeceras de red, prefijos externos de longitud ni transporte.
No valida semántica de negocio, por ejemplo Luhn, fechas reales o coherencia de importes.
