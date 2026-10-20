# Generación sintética: PAN, pool de tarjetas y aceptadores

Este paquete define el espacio de PAN sintéticos del simulador (spec 005). Un PAN tiene 16 dígitos: el prefijo sintético, un código de emisor del catálogo, una secuencia de 7 dígitos y un dígito de control Luhn. El catálogo de emisores es una tupla de cuatro emisores inmutables.

El pool de tarjetas es determinista según la semilla: la misma semilla y el mismo tamaño producen siempre las mismas tarjetas. Por defecto tiene 3 500 tarjetas, con cuotas exactas por emisor (35, 25, 25 y 15 por ciento, con reparto de restos por mayor resto). Cada tarjeta lleva un peso de actividad sesgado (tipo Pareto) con un tope, de modo que pocas tarjetas concentran muchas transacciones; es una hipótesis de modelado, no un dato real.

El catálogo de aceptadores es fijo y tiene 58 entradas en tres canales: 48 terminales de punto de venta (24 comercios con 2 terminales), 6 cajeros y 4 comercios electrónicos. Cada aceptador trae comercio, terminal, adquirente y MCC, con longitudes que caben en el perfil del códec.

La API pública incluye el catálogo de emisores, la generación y comprobación de PAN, el cálculo de Luhn, el error de parámetro inválido, la tarjeta y su constructor de pool, el canal, el aceptador y el catálogo con sus constantes.

Por ahora el paquete no genera transacciones; eso queda para una spec posterior.
