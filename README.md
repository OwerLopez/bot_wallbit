<div align="center">

<img src="piloto/static/icono.svg" width="72" alt="">

# Proofline

**La terminal de inversión para tu cuenta de Wallbit.**
Mira el riesgo y el costo de cada compra antes de poner dinero.

[![Pruebas](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml)
[![Seguridad](https://github.com/OwerLopez/bot_wallbit/actions/workflows/seguridad.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/seguridad.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)

### [Abrir Proofline](https://proofline-five.vercel.app)

[Qué hace](#qué-hace) · [Modelo](#el-modelo-de-riesgo) · [Arquitectura](#arquitectura) · [Seguridad](#seguridad) · [Instalación](#instalación) · [API](#api)

</div>

![Terminal de Proofline con gráfico, lista de activos y orden](docs/capturas/terminal.png)

## El problema

Comprar una acción toma segundos. Saber cuánto puedes perder, cuánto cuesta entrar y salir o si la orden se ejecutó bien exige varias herramientas. Proofline lo reúne en una pantalla conectada a tu cuenta.

| Antes de comprar | Al comprar | Después |
| --- | --- | --- |
| Estima el rango de precio del próximo mes y la probabilidad de una caída fuerte | Muestra la comisión y cuánto debe subir el activo para no perder | Comprueba en tu historial de Wallbit que la operación apareció |

## Qué hace

| Sección | Para qué sirve |
| --- | --- |
| **Terminal** | Velas, indicadores, comparación de activos y la orden con su costo |
| **Gráficos** | Hasta nueve activos a la vez |
| **Mercado** | Mapa de calor por sector, filtro de empresas y catálogo oficial de Wallbit |
| **Cartera** | Patrimonio, posiciones, ganancia y movimientos de tu cuenta |
| **Agente** | Riesgo de 1 a 7, rango probable, costos y controles. Puede decir que no |
| **Laboratorio** | Estrategias y aportes mensuales con precios del pasado, comisión incluida |
| **Calendario** | Datos económicos, resultados de empresas y tasas del Tesoro |

Funciona en computadora y celular. La calculadora, las alertas y las noticias se abren en ventanas que se ordenan solas.

<details>
<summary><b>Ver más pantallas</b></summary>

**Agente**
![Agente](docs/capturas/agente.png)

**Mercado**
![Mercado](docs/capturas/mercado.png)

**Ventanas de trabajo**
![Ventanas](docs/capturas/ventanas.png)

**Celular**

<img src="docs/capturas/celular.png" width="300" alt="Agente en el celular">

</details>

## El modelo de riesgo

El agente usa un modelo entrenado con **90 319 observaciones de 137 activos**. Cada año, de 2020 a 2026, se evaluó con un modelo que solo conocía los años anteriores: 78 406 pruebas en total.

| Qué se midió, fuera de muestra | Resultado |
| --- | --- |
| Veces que el precio quedó dentro del rango estimado (objetivo: 80 %) | **77,4 %** |
| Error frente a usar la volatilidad del último mes | **27,9 % menos** |
| Capacidad de distinguir meses con caídas de 10 % o más (AUC) | **0,751** |
| Capacidad de anticipar si sube o baja, en 2026 (AUC) | **0,505** |

La última fila equivale a lanzar una moneda. Por eso Proofline estima **cuánto** puede moverse un activo y no afirma **hacia dónde**. El entrenamiento está en [`modelo/entrenar.py`](modelo/entrenar.py) y los resultados por año, en [`piloto/modelo.json`](piloto/modelo.json).

## Arquitectura

```mermaid
flowchart LR
    U["Navegador<br/>JavaScript"] --> W["Edición web<br/>nube.py"]
    U --> L["Edición local<br/>server.py"]
    W --> T["API de la terminal<br/>terminal.py"]
    L --> T
    L --> G["Motor de órdenes<br/>guardian.py y executor.py"]
    T --> R["Riesgo y cálculo<br/>riesgo.py y cuant.py"]
    T --> D["Datos de mercado<br/>datos.py"]
    T --> C["Cliente de Wallbit<br/>wallbit.py"]
    G --> C
    G --> B[("Bitácora<br/>SQLite")]
    D --> X["Yahoo Finance, SEC<br/>y Forex Factory"]
    C --> API["API de Wallbit"]
```

| Decisión | Motivo |
| --- | --- |
| Las órdenes nunca se reintentan | Wallbit no ofrece claves de idempotencia: repetir un envío podría comprar dos veces |
| La web no puede enviar órdenes | Cada persona confirma su compra en la app de Wallbit |
| Las reglas deciden, no la IA | El guardián es código determinista y ninguna IA puede saltárselo |
| El ritmo de consultas es limitado | Hay un tope por visitante y por servidor, y se respeta toda pausa que pida Wallbit |
| Si falta un dato, se dice | Nunca se rellena con datos inventados |

## Seguridad

- **Tu clave en la web** vive en tu pestaña y se borra al cerrarla. Viaja cifrada solo para consultar Wallbit: no se guarda ni se registra.
- **Tu clave en tu equipo** queda en el almacén seguro del sistema.
- **Solo lectura** es suficiente para usar toda la web. Proofline nunca pide tu contraseña de Wallbit.
- **En cada cambio** se ejecutan las pruebas y una auditoría de dependencias, fijadas por hash.

Detalles: [seguridad](docs/SEGURIDAD.md), [privacidad](docs/PRIVACIDAD.md) y [soporte](docs/SOPORTE.md).

## Empezar

1. Abre [proofline-five.vercel.app](https://proofline-five.vercel.app). El mercado se ve sin cuenta.
2. Crea una clave con permiso `read` en el [panel de Wallbit](https://developer.wallbit.io/dashboard).
3. Pulsa **Conectar Wallbit** y pégala.

| Atajo | Acción |
| --- | --- |
| `Ctrl K` | Buscar o escribir una orden, como «compra 5 de NVDA» |
| `B` / `S` | Preparar una compra o una venta |
| `?` | Ver todos los atajos |

## Instalación

Requiere Windows y Python 3.12.

```powershell
git clone https://github.com/OwerLopez/bot_wallbit.git
cd bot_wallbit
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements.txt
.venv\Scripts\python -m piloto panel
```

Abre `http://127.0.0.1:8765`. Las órdenes reales están desactivadas de fábrica; las opciones están en [`.env.example`](.env.example).

### Pruebas

```powershell
.venv\Scripts\python -m pip install --require-hashes -r requirements-browser.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python -m pytest -q tests browser
```

Son **120 pruebas**. Las de navegador recorren las pantallas en varios tamaños, el teclado y la privacidad de la clave. Ninguna toca una cuenta real.

## API

| Ruta | Entrega |
| --- | --- |
| `GET /api/t/velas` | Velas de un activo |
| `GET /api/t/mapa` | Mapa del mercado |
| `GET /api/t/perspectiva` | Rango y probabilidad de caída a un mes |
| `GET /api/t/radar` | Riesgo comparado de varios activos |
| `GET /api/t/modelo` | Ficha y validación del modelo |
| `GET /api/w/cuenta` | Cuenta de Wallbit (requiere clave) |
| `GET /api/w/consumo` | Uso del cupo de consultas |

Las rutas `/api/t` son públicas y las `/api/w` leen de Wallbit. `python -m piloto mcp` conecta la edición local con asistentes compatibles con MCP.

<details>
<summary><b>Estructura del proyecto</b></summary>

```text
api/            Entrada de la edición web
piloto/         Aplicación
  terminal.py   Rutas de mercado y cuenta
  wallbit.py    Cliente de Wallbit y control de consultas
  riesgo.py     Modelo de riesgo
  guardian.py   Reglas que toda orden debe cumplir
  executor.py   Envío único y verificación de órdenes
  static/       Interfaz
modelo/         Entrenamiento y validación
tests/          Pruebas de lógica
browser/        Pruebas de navegador
docs/           Seguridad, privacidad y soporte
```

</details>

## Fuentes

| Fuente | Datos |
| --- | --- |
| [Wallbit](https://developer.wallbit.io/docs) | Cuenta, comisiones, catálogo y precio oficial |
| Yahoo Finance | Gráficos, noticias y empresas, con hasta 15 minutos de retraso |
| SEC | Informes oficiales de las empresas |
| Forex Factory | Calendario económico |

---

Creado por **[Ower Frank](https://github.com/OwerLopez)**. Proyecto independiente: no es un producto de Wallbit.
Gráficos con [Lightweight Charts](https://www.tradingview.com/lightweight-charts/) (Apache 2.0). Letra Manrope (OFL).
