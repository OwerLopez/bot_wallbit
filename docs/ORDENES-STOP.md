# Evaluación de órdenes STOP en Wallbit

El selector order_type de la [API pública](https://developer.wallbit.io/docs/api-reference/trades/create) enumera MARKET, LIMIT, STOP y STOP_LIMIT, aunque el texto introductorio solo menciona las dos primeras. La ficha pide stop_price para las dos últimas y limit_price adicional para STOP_LIMIT. El [esquema público del MCP de Wallbit](https://glama.ai/mcp/servers/Wallbit/wallbit-mcp/tree) también incluye ambas variantes.

El ejemplo oficial de fracciones corresponde a una orden MARKET. El esquema común admite cantidad en acciones o importe, pero no establece que los tipos STOP admitan cantidades fraccionarias para la cuenta concreta. El [índice oficial](https://developer.wallbit.io/docs/llms.txt) tampoco documenta una operación específica de cancelación de órdenes. Plan, permisos y redondeos pueden cambiar la elegibilidad.

**Estado en Proofline.** STOP y STOP_LIMIT quedan deshabilitadas. La evaluación se limitó a documentación pública y se realizó sin crear, modificar ni cancelar órdenes.

## Evidencia necesaria antes de integrar

1. Wallbit confirma qué activos, permisos, lotes fraccionarios y valores de time_in_force acepta cada tipo y cada lado.
2. Wallbit proporciona en un entorno de prueba un identificador trazable de orden y el método para consultar y cancelar la orden, incluidos plazos y posibles rechazos.
3. Se comprueba con fondos ficticios la transición pendiente, activada, parcial, ejecutada y cancelada. Se comprueba qué ocurre si la activación coincide con una cancelación o una venta manual.
4. Se verifica desde un arranque limpio que Proofline reconoce la orden existente. Se sincronizan órdenes protectoras, parciales y posición atribuible antes de dejar que otro flujo pueda vender.
5. La interfaz explica que STOP puede ejecutarse a otro precio y que STOP_LIMIT puede quedar sin ejecutar. La habilitación comercial exige revisión de los resultados con Wallbit.
