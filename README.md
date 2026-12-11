# Proofline

[![Pruebas](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml) [![Seguridad](https://github.com/OwerLopez/bot_wallbit/actions/workflows/seguridad.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/seguridad.yml)

Terminal de inversión para cuentas de Wallbit. Muestra el mercado y tu cuenta con datos reales, revisa el riesgo de cada compra antes de que pongas dinero y comprueba después que la operación salió bien.

**Pruébala: [proofline-five.vercel.app](https://proofline-five.vercel.app)**

Proyecto independiente: no es un producto de Wallbit.

![Terminal de Proofline](docs/capturas/terminal.png)

## Qué hace

| Sección | Para qué sirve |
| --- | --- |
| Terminal | Gráfico en velas con indicadores, comparación con otro activo y niveles de precio. Al lado, la orden con su costo real. |
| Gráficos | Hasta nueve activos a la vez. |
| Mercado | Resumen del día, mapa de calor por sector, filtro de empresas y el catálogo de Wallbit con su precio oficial. |
| Cartera | Patrimonio, posiciones, costo promedio, ganancia y movimientos leídos de la API de Wallbit. |
| Agente | Revisa un activo en seis pasos: precios, tendencia, riesgo, empresa, costos y controles. Puede decir que no. |
| Laboratorio | Compara activos, prueba estrategias y aportes mensuales con precios del pasado, comisión incluida. |
| Calendario | Datos económicos, resultados de empresas y tasas del Tesoro. |

La calculadora, las alertas, las noticias, las bolsas del mundo y el cambio a soles se abren en un panel lateral que no tapa nada. También se desprenden como ventanas que se alinean, se ordenan y recuerdan su lugar.

![Ventanas de trabajo](docs/capturas/ventanas.png)

![Mercado](docs/capturas/mercado.png)

## De dónde salen los datos

| Fuente | Qué entrega |
| --- | --- |
| [Wallbit](https://developer.wallbit.io/docs) | Saldos, inversiones, movimientos, comisiones, catálogo y precio oficial |
| Yahoo Finance | Gráficos, noticias y empresas, con hasta 15 minutos de retraso |
| SEC | Informes oficiales de las empresas |
| Forex Factory | Calendario económico |

Si una fuente no responde, Proofline lo dice. Nunca rellena con datos inventados.

## Tu clave y tu dinero

- **En la web**, la clave queda en tu pestaña y se borra al cerrarla. Viaja cifrada solo para consultar Wallbit: no se guarda ni se registra. Desde la web no se puede enviar una orden.
- **En tu equipo**, la clave se guarda en el almacén seguro del sistema.
- Con una clave de solo lectura, la compra la confirmas tú en la app de Wallbit y Proofline comprueba que apareció en tu historial.
- Las consultas se reintentan. Las órdenes **nunca**: Wallbit no ofrece claves de idempotencia y repetir un envío podría comprar dos veces.
- Si Wallbit pide una pausa por exceso de consultas, Proofline la respeta.

Más detalle en [seguridad](docs/SEGURIDAD.md) y [privacidad](docs/PRIVACIDAD.md).

## Usarla en tu equipo

Con Windows y Python 3.12:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements.txt
.venv\Scripts\python -m piloto panel
```

Abre `http://127.0.0.1:8765` y conecta una clave de solo lectura del [panel de desarrolladores de Wallbit](https://developer.wallbit.io/dashboard).

Atajos: `Ctrl K` busca o recibe una orden escrita («compra 5 de NVDA»), `B` compra, `S` vende, `?` muestra el resto.

## Pruebas

```powershell
.venv\Scripts\python -m pytest -q tests
.venv\Scripts\python -m pip install --require-hashes -r requirements-browser.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python -m pytest -q browser
```

Las de navegador recorren las ocho pantallas en cinco tamaños, las ventanas, la reconexión, el teclado y la privacidad de la clave. Imitan a Wallbit y al mercado para no depender de internet ni tocar una cuenta real.

## Límites

- Invertir puede hacerte perder dinero. Los resultados del pasado no garantizan los futuros.
- Falta validar la primera compra con dinero real de principio a fin.
- En la web, la SEC rechaza a los servidores en la nube: los informes se abren con un enlace.
- Las alertas funcionan mientras Proofline está abierto.

Gráficos con [Lightweight Charts](https://www.tradingview.com/lightweight-charts/) de TradingView (Apache 2.0). Letra Manrope (OFL).
