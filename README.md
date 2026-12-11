# Proofline

[![Pruebas](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/pruebas.yml) [![Seguridad](https://github.com/OwerLopez/bot_wallbit/actions/workflows/seguridad.yml/badge.svg)](https://github.com/OwerLopez/bot_wallbit/actions/workflows/seguridad.yml)

Panel local para simular una inversión, revisar cuánto costaría y contrastar la ejecución con Wallbit. Proyecto independiente. Los resultados históricos y simulados no garantizan rentabilidad.

## Panel

![Dashboard de Proofline ejecutado en Chromium, con cotizaciones públicas y fondos ficticios](docs/capturas/dashboard.png)

En escritorio, la terminal coloca el seguimiento, el gráfico, la cartera y la orden en una sola pantalla. El catálogo, el gráfico ampliado, el estado, los ajustes y el recibo se abren como ventanas flotantes. En móvil, la orden y la actividad se apilan con accesos directos.

Las capturas se obtuvieron ejecutando el panel. La cartera, los saldos y las operaciones de las imágenes son ficticios. [Plan](docs/capturas/plan.png) · [Guía animada](docs/capturas/portada.png) · [Vista móvil](docs/capturas/movil.png) · [Evidencia](docs/capturas/evidencia.png) · [PDF de ejemplo](docs/recibo-simulacion.pdf)

Los patrones de organización se contrastaron con [OpenCharts](https://github.com/dylanpersonguy/OpenCharts), [Dockview](https://dockview.dev/docs/overview/introduction/) y [comentarios de diseño sobre terminales en Reddit](https://www.reddit.com/r/UI_Design/comments/1whrvrw/feedback_on_a_darkmode_crypto_trading_dashboard/). Las ventanas usan [dialog](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog). Las fuentes locales son Manrope y JetBrains Mono de [Fontsource](https://fontsource.org/), con sus licencias en [static/fonts](piloto/static/fonts).

- **Simula.** Elige el presupuesto, el umbral y uno de cuatro escenarios, incluido un corte después de enviar.
- **Revisa.** El plan muestra activo, precio de referencia, desembolso, comisión y vencimiento. El estimador muestra el costo en USD y en PEN cuando hay tipo de cambio.
- **Opera.** En simulación las operaciones son ficticias. En modo guiado, el usuario opera en la app de Wallbit y puede seguir en Proofline la evidencia disponible. La ejecución directa requiere permiso `trade`, configuración local y confirmación de un plan vigente. [Permisos de la API](https://developer.wallbit.io/docs/api-reference/authentication)
- **Verifica.** Consulta la evidencia de cada orden, las discrepancias y la última cotización. El sello se traza con la huella de la bitácora incluida en el recibo. Guarda un PDF con el diálogo de impresión o descarga las operaciones como CSV.

## Empezar en Windows

Python 3.12 es la versión verificada en CI. Para probar una sesión aislada, inicia la demostración:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --require-hashes -r requirements.txt
.venv\Scripts\python -m piloto demo
```

La demostración abre `http://127.0.0.1:8766` con almacenamiento temporal, conexión a Wallbit bloqueada y fondos ficticios. Puede consultar cotizaciones públicas. La terminal es la vista inicial. Para volver a la edición local persistente y conectar una clave `read` desde el panel, ejecuta `.venv\Scripts\python -m piloto panel` y abre `http://127.0.0.1:8765`. Para recoger cambios de esta versión, reinicia una instancia antigua una vez resueltas sus órdenes pendientes.

El instalador por usuario se compila con:

```powershell
.venv\Scripts\python -m pip install pyinstaller==6.22.3
.\windows\build.ps1
```

Abre `dist/Proofline-Instalador.exe`. Crea accesos a Proofline y a la demostración en el menú Inicio y conserva los datos separados del ejecutable. El archivo SHA-256 acompaña al instalador. La distribución pública requiere firma, validación de seguridad independiente, beta y revisión legal y comercial.

## Verificación y pruebas

```powershell
.venv\Scripts\python -m pytest -q tests
.venv\Scripts\python -m pip install --require-hashes -r requirements-browser.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python -m pytest -q browser
```

Las pruebas de navegador levantan un servidor aislado con SQLite temporal. Cubren análisis, vigencia del plan, compra simulada, evidencia, pausa, CSV, impresión, venta, rechazo, modo móvil y conexión del diálogo por teclado. Para usar Chrome ya instalado, define `PROOFLINE_BROWSER_CHANNEL=chrome` en la sesión de prueba.

La estrategia de reglas obtuvo **13,6 %** anualizado en el backtest sin comisión frente a **14,6 %** de SPY. Con 0,4 % por operación fueron **7,8 %** y **14,5 %**, respectivamente. El ejercicio es histórico y usa los precios publicados por Yahoo Finance. [Estudio de aportes y rebalanceo](docs/VALIDACION-APORTES.md)

**Límites operativos.** La vigilancia local depende del proceso, de los datos y del horario de mercado. Una orden pendiente o con diferencias puede requerir revisión en Wallbit. La primera ejecución con dinero real del flujo actual sigue pendiente de validación. Las órdenes STOP se mantienen fuera del panel hasta confirmar fracciones y cancelación con el proveedor. [Evaluación de STOP](docs/ORDENES-STOP.md)

[Seguridad y amenazas](docs/SEGURIDAD.md) · [Privacidad](docs/PRIVACIDAD.md) · [Soporte e incidentes](docs/SOPORTE.md) · [Integración con Wallbit](docs/APORTE_WALLBIT.md)

Para clientes MCP, inicia el panel y usa `python -m piloto mcp`. El servidor MCP ofrece consulta, análisis, recibos y freno.
