# Piloto para Wallbit

Dices cuánto quieres invertir y cuánto aceptas perder. Piloto analiza el mercado, compra con dinero real a través de la [API pública de Wallbit](https://developer.wallbit.io/docs), **demuestra que la compra se ejecutó** y vigila tu límite de pérdida.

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
- **Nunca compra dos veces por error.** Guarda la intención antes de enviar. Si se pierde la respuesta, busca la orden en tu historial en lugar de repetirla.
- **Prueba antes de arriesgar.** Primero compra unos 5 USD y, solo si Wallbit lo confirma, invierte el resto.
- **Recibo verificable.** Cruza la transacción de Wallbit con el cambio real de acciones y efectivo. La bitácora va encadenada con SHA-256.
- **Solo vende lo que compró.** Las acciones que ya tenías no se tocan.

## Vincular tu cuenta

Necesitas Python 3.11+ y la verificación de inversión (KYC) completa en Wallbit.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m piloto conectar
```

1. Crea la clave en [developer.wallbit.io/dashboard](https://developer.wallbit.io/dashboard) → **Agents** → **Create agent**, con permisos `read` y `trade`.
2. Pégala cuando `conectar` la pida. Se guarda solo en tu `.env`, que está excluido de git. El panel se abre solo.
3. Abre <http://127.0.0.1:8765>, escribe tu mandato y pulsa **Analizar sin invertir**.
4. Para usar dinero real, escribe `INVERTIR` y pulsa **Activar Piloto**.

Después: `python -m piloto panel` abre el panel y `python -m piloto revisar` comprueba conexión y saldo sin operar.

La clave es la misma que usa [wallbit-cli](https://github.com/cuevaio/wallbit-cli): Piloto también acepta `WALLBIT_API_KEY_FILE`. El CLI cubre todas las operaciones de la API; Piloto añade la decisión, el control de riesgo y la verificación.

Para que decida el comité con Claude, añade `ANTHROPIC_API_KEY` al `.env`. Sin ella deciden reglas fijas, y el panel lo indica.

## Límites conocidos

- Opera en horario de la bolsa de EE. UU. Fuera de él, espera la apertura.
- El límite de pérdida se vigila desde tu computadora: **debe quedar encendida**. No es una orden en el bróker, así que una caída brusca puede superarlo.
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
| [server.py](piloto/server.py) | Panel local |

Pruebas: `.venv\Scripts\python -m pytest`. Usan un Wallbit simulado solo para provocar fallos; el agente siempre habla con la API real.

Lo que aporta a Wallbit: [docs/APORTE_WALLBIT.md](docs/APORTE_WALLBIT.md).
