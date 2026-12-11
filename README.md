# Proofline para Wallbit

[![pruebas](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml)

Dices cuánto quieres invertir y cuánto aceptas perder. Proofline analiza el mercado, compra con dinero real a través de la [API pública de Wallbit](https://developer.wallbit.io/docs), **demuestra que la compra se ejecutó** y vigila tu límite de pérdida.

> Proyecto independiente, no es un producto oficial de Wallbit. No es asesoría financiera: invertir implica riesgo de pérdida y nada aquí garantiza ganancias.

## Cómo funciona

```mermaid
flowchart LR
  M[Tu mandato] --> C[Comité IA<br/>a favor · en contra · gestor]
  C --> G{Guardián<br/>reglas fijas}
  G -- rechaza --> X[No invierte]
  G -- aprueba --> P[Compra de prueba<br/>unos 5 USD]
  P --> V1{¿Confirmada?}
  V1 -- sí --> B[Compra principal]
  V1 -- dudosa --> R[Concilia, nunca reenvía]
  B --> V[Recibo verificable]
  V --> H[Vigila el límite de pérdida]
```

- **La IA propone, el código dispone.** El comité nunca ve tu clave ni puede enviar órdenes. El guardián comprueba monto, lista de activos, saldo, precio y comisión.
- **Evita compras duplicadas.** La base de datos admite una sola orden pendiente y un solo envío por etapa, también entre procesos. Si se pierde la respuesta, busca la orden en tu historial en lugar de repetirla.
- **Prueba antes de arriesgar.** Primero compra unos 5 USD y, solo si Wallbit lo confirma, invierte el resto.
- **Apruebas un plan concreto.** Vale 2 minutos. Si cambia el precio, la comisión o el saldo, no compra y pide confirmar de nuevo.
- **Recibo con evidencia.** Compara activo, lado, importe, acciones y efectivo con Wallbit. Si algo no cuadra o hay dos transacciones posibles, queda en revisión y nunca como confirmado. La cadena SHA-256 solo controla la integridad local.
- **Monto = tope.** El mandato incluye la comisión: nunca se planea gastar más.
- **Solo vende lo que compró.** Las acciones que ya tenías no se tocan.

## Vincular tu cuenta

Necesitas Python 3.11+, la verificación de inversión (KYC) completa y un plan **Pro o Max**: Wallbit no permite claves con permiso `trade` en el plan Classic. Con una clave solo `read` funciona el **modo guiado**: Proofline te dice qué comprar, tú lo confirmas en la app de Wallbit y él verifica la compra y vigila tu límite de pérdida.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m piloto conectar
```

1. Crea la clave en [developer.wallbit.io/dashboard](https://developer.wallbit.io/dashboard) → **Agents** → **Create agent**, con permisos `read` y `trade`. No hace falta `Wallsync`.
2. Pégala cuando `conectar` la pida. Se guarda en el almacén seguro de tu sistema, no en archivos. El panel se abre solo.
3. Abre <http://127.0.0.1:8765>, escribe tu mandato y pulsa **Analizar sin invertir**.
4. Con clave `read`, pulsa **Guiarme para invertir**. Con `trade`, escribe `INVERTIR` y pulsa **Activar Proofline**.

Después: `python -m piloto panel` abre el panel y `python -m piloto revisar` comprueba conexión y saldo sin operar.

La clave es la misma que usa [wallbit-cli](https://github.com/cuevaio/wallbit-cli): Proofline también acepta `WALLBIT_API_KEY_FILE`. El CLI cubre todas las operaciones de la API; Proofline añade la decisión, el control de riesgo y la verificación.

Para que decida el comité con Claude, añade `ANTHROPIC_API_KEY` al `.env`. Sin ella deciden reglas fijas, y el panel lo indica.

## Usarlo desde otra IA (MCP)

Con el panel abierto, cualquier cliente MCP puede consultar, analizar, pedir el recibo o detener a Proofline:

```json
{"mcpServers": {"proofline": {"command": "C:\\ruta\\al\\repo\\.venv\\Scripts\\python.exe", "args": ["-m", "piloto", "mcp"], "cwd": "C:\\ruta\\al\\repo"}}}
```

El MCP oficial de Wallbit deja que la IA cree órdenes directamente. El de Proofline, a propósito, **no puede mover dinero**: invertir lo confirma siempre la persona en el panel.

## ¿Gana dinero?

No está garantizado, y lo medimos. `python -m piloto validar` prueba las reglas con unos 15 años de precios reales, decidiendo cada 20 sesiones solo con datos anteriores:

| | Anual | Peor caída |
|---|---|---|
| Reglas, sin comisión | 13.6% | -34.9% |
| Comprar y mantener SPY, sin comisión | 14.6% | -33.7% |
| Reglas, 0.4% por operación | 7.8% | -41.2% |
| Comprar y mantener SPY, 0.4% por operación | 14.5% | -33.7% |

**Las reglas no superan a comprar y mantener SPY.** El valor de Proofline está en ejecutar sin errores, limitar el riesgo y demostrarlo. Son resultados históricos simulados, sin el límite de pérdida ni el comité de IA.

## Límites conocidos

- **Aún no se ha ejecutado ninguna orden real.** La conciliación se probó con fallos simulados; falta contrastarla con una operación real de Wallbit.
- Opera en horario de la bolsa de EE. UU. Fuera de él, espera la apertura.
- El límite de pérdida se vigila desde tu computadora: **debe quedar encendida**. No es una orden en el bróker (la API anuncia órdenes `STOP`, todavía sin integrar), así que una caída brusca puede superarlo.
- Universo por defecto: `SPY`, `QQQ` y `SGOV`. Se cambia en `.env`.

## Estructura

| Archivo | Función |
|---|---|
| [wallbit.py](piloto/wallbit.py) | Cliente de la API: reintenta lecturas, nunca escrituras |
| [guardian.py](piloto/guardian.py) | Control de riesgo determinista |
| [executor.py](piloto/executor.py) | Envío único y conciliación |
| [engine.py](piloto/engine.py) | Ciclo autónomo y recuperación tras reinicio |
| [committee.py](piloto/committee.py) | Comité con Claude y reglas de respaldo |
| [market.py](piloto/market.py) | Calendario bursátil y señales |
| [journal.py](piloto/journal.py) | Bitácora encadenada |
| [mcp_server.py](piloto/mcp_server.py) | Herramientas MCP de solo consulta y freno |
| [sim.py](piloto/sim.py) | Bróker de simulación con precios reales (API lista; falta su pantalla) |
| [server.py](piloto/server.py) | Panel local y sus controles de seguridad |

Pruebas: `.venv\Scripts\python -m pytest`. Usan un Wallbit simulado solo para provocar fallos; el agente siempre habla con la API real.

Lo que aporta a Wallbit: [docs/APORTE_WALLBIT.md](docs/APORTE_WALLBIT.md).
