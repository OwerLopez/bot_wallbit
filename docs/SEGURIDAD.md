# Seguridad de Proofline

El navegador se conecta por loopback. El proceso consulta Wallbit, cotizaciones y, si se configura, Anthropic por HTTPS. Los navegadores de prueba usan una base temporal y fondos ficticios.

| Amenaza | Control implementado | Riesgo residual |
|---|---|---|
| Solicitudes desde otro sitio | Token, validación del host y origen, escucha en loopback. | Un equipo comprometido puede acceder al servicio local. |
| Datos externos activos | CSP sin scripts ni estilos en línea, texto insertado como texto y bloqueo de iframes. | Evaluar los orígenes y licencias antes de sumar activos. |
| Exposición de claves | Almacén del sistema, validación que omite el cuerpo, redacción de claves reflejadas por el proveedor y access log desactivado. | Migrar o proteger configuraciones heredadas en archivos. |
| Reenvío o error de conciliación | Consumo local del plan, unicidad, estados explícitos y contraste de evidencia. | Wallbit controla la ejecución. Un resultado ambiguo requiere revisar la cuenta. |
| Cotización vencida o caída de red | Control de frescura, alerta de interrupción y revalidación antes del envío. | El umbral local depende de conectividad, proceso y mercado. |
| Clave de un visitante en la web | Solo en su pestaña y en la cabecera de sus propias consultas, sin base de datos ni registro, respuestas sin caché. | Quien controla el servidor podría cambiar el código: usa una clave de solo lectura. |
| Exceso de consultas a Wallbit | Se obedece `Retry-After` sin insistir y las lecturas se agrupan. | El límite es por dirección IP: en la web la comparten los visitantes. |
| Paquetes comprometidos | Versiones y hashes, pip-audit, CodeQL, Dependabot y SBOM CycloneDX en CI. | Revisar alertas nuevas, cadena de firma y distribución. |
| Manipulación del recibo | Huella local y referencia del bróker si existe. | La huella local carece de anclaje independiente. |

La revisión interna cubre control de acceso, validación, comunicaciones, registros, credenciales y cadena de suministro según [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/). Quedan pendientes auditoría independiente, firma del instalador y evaluación específica para cualquier despliegue compartido.

Actualiza el bloqueo con uv pip compile --universal --python-version 3.12 --generate-hashes -o requirements.txt requirements.in. Las herramientas de navegador tienen su propio archivo bloqueado.
