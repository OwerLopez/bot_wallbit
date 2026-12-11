# Qué aporta Proofline a Wallbit

## El problema

Wallbit ya permite que agentes operen por API. Falta la capa que haga seguro dejarlos actuar: si una respuesta se pierde, el agente no sabe si compró, y repetir la orden puede duplicarla.

## Lo que Proofline resuelve hoy

| Riesgo para el usuario | Respuesta de Proofline |
|---|---|
| Doble compra por fallo de red | Guarda la intención, envía una vez y concilia con el historial |
| «¿De verdad se ejecutó?» | Recibo que cruza transacción, acciones y efectivo |
| Una IA que se equivoca | Guardián determinista con topes que la IA no puede cambiar |
| Orden fuera de horario, sin forma de cancelarla por API | Espera la apertura de la bolsa |
| Miedo al primer uso | Modo de solo lectura y compra de prueba |

## Complementa lo que Wallbit ya tiene

| Pieza | Qué hace | Qué añade Proofline |
|---|---|---|
| API pública | 14 operaciones | Envío único, conciliación y prueba de ejecución |
| MCP oficial | La IA puede crear órdenes directamente | Un MCP que analiza y frena, pero no mueve dinero |
| [wallbit-cli](https://github.com/cuevaio/wallbit-cli) (comunidad) | Ejecuta una operación y avisa si el resultado es dudoso | Resuelve la duda: busca la orden y la concilia |

## Propuestas para la API

Por orden de impacto:

1. **Clave de idempotencia** en `POST /trades` y `POST /operations/internal`. Elimina la doble compra de raíz.
2. **Identificador de orden** en la respuesta, y `GET /trades/{id}` para consultarla.
3. **Cancelación** de órdenes pendientes.
4. **Órdenes `STOP` probadas de punta a punta**: el MCP oficial ya las anuncia. Confirmar si aceptan fracciones y cómo se cancelan permitiría un límite de pérdida que funcione con la computadora apagada.
5. **Webhooks** de orden ejecutada o rechazada, en lugar de consultas repetidas.
6. **Límites por clave**: monto máximo y lista de activos por agente, aplicados por Wallbit.
7. **Entorno de pruebas** público para desarrolladores.
8. **Acceso de prueba a `trade`** en el plan Classic, con un tope bajo: hoy un desarrollador nuevo no puede probar el ciclo completo sin pagar.
9. **Documentación de comisiones**: `percentage_fee` aparece como `0.5` y como `0.005`.

Las propuestas 2 y 3 parten de la especificación publicada y de lo reportado por desarrolladores que ya usan la API; conviene confirmarlas con el equipo.

## Integración en la app

El mandato en lenguaje natural, el guardián y el recibo no dependen del panel. Podrían vivir dentro de la app como «Invertir con un agente»: el usuario fija monto y pérdida máxima, y Wallbit aplica esos límites en su propio servidor.
