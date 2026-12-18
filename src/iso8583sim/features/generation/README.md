# Generación sintética: PAN, tarjetas, aceptadores y transacciones

Este paquete define el espacio de PAN sintéticos del simulador. Un PAN tiene 16 dígitos: el prefijo sintético, un código de emisor del catálogo, una secuencia de 7 dígitos y un dígito de control Luhn. El catálogo de emisores es una tupla de cuatro emisores inmutables.

El espacio de PAN es seguro por construcción: ISO/IEC 7812-1 asigna el primer dígito 9 a organismos nacionales y lo hace seguir del código numérico de país de ISO 3166-1, y ISO 3166-1 deja los códigos 900 a 999 de asignación libre y no los usa nunca para países; por tanto el prefijo 999 no pertenece a ningún emisor nacional. Pero no está reservado por norma para pruebas: ningún estándar garantiza que el prefijo elegido no se asigne algún día a un emisor real.

El pool de tarjetas es determinista según la semilla y, por defecto, tiene 3 500 tarjetas con cuotas exactas por emisor. Cada tarjeta lleva un peso de actividad sesgado (tipo Pareto) con un tope. Cada tarjeta lleva además un perfil de gasto (`spend_factor`, lognormal de mediana 1, acotado entre 0,1 y 10): en punto de venta y comercio electrónico sus montos se reparten alrededor de la mediana del canal multiplicada por ese perfil; en cajeros no cambia nada. El catálogo de aceptadores es fijo y tiene 58 entradas en tres canales: terminales de punto de venta, cajeros y comercios electrónicos, con comercio, terminal, adquirente y MCC.

El generador recibe un pool de tarjetas, una semilla, una cantidad y una fecha de inicio (medianoche, sin zona horaria) con una ventana de 1 a 31 días. Devuelve una tupla de transacciones tipadas ordenadas por hora, con tarjeta, aceptador, monto, moneda, códigos de campo, STAN, RRN y respuesta. Es determinista: la misma entrada produce siempre el mismo lote.

Los parámetros de realismo (perfil horario, mezcla de canales, montos, tasas de respuesta) son hipótesis de modelado, no datos reales. Quedan como constantes públicas para ajustarlas tras revisar un lote. Los códigos de campo por canal son una convención del simulador, no verificada contra un esquema real.

La API pública incluye el catálogo de emisores, la generación y comprobación de PAN, el cálculo de Luhn, el error de parámetro inválido, la tarjeta y su constructor de pool, el canal, el aceptador y su catálogo, la transacción, el generador y las constantes de todos ellos.

El paquete no produce mensajes ISO 8583 ni archivos: la conversión de transacciones a mensajes es de la capa `app`.
