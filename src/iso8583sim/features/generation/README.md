# Generación sintética: espacio de PAN

Este paquete define el espacio de PAN sintéticos del simulador. Un PAN tiene 16 dígitos:
el prefijo `999999`, un código de emisor de 2 dígitos tomado del catálogo, una secuencia de
7 dígitos con ceros a la izquierda y un dígito de control Luhn al final.

El catálogo de emisores es una tupla ordenada de cuatro emisores inmutables. Cada uno tiene
código, país (ISO 3166-1 numérico), producto (débito o crédito) y esquema; su prefijo de
8 dígitos se obtiene del prefijo sintético más el código.

La API pública consiste en el catálogo y sus constantes (el prefijo sintético y la secuencia
máxima), el error de parámetro inválido, el cálculo del dígito Luhn, la comprobación de un PAN
con Luhn, la generación de un PAN a partir de emisor y secuencia, y la comprobación de que un
PAN pertenece al espacio sintético.

El espacio es seguro por construcción: con el primer dígito 9, el segundo bloque debería ser
un código de país y 999 no corresponde a ninguno. No está reservado por norma para pruebas.

Por ahora el paquete no genera transacciones; eso queda para una spec posterior.
