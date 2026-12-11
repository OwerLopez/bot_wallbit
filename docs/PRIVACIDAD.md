# Datos y privacidad

## Edición web

Cada persona usa su propia clave de Wallbit. Queda en la memoria de esa pestaña (`sessionStorage`) y se borra al cerrarla, igual que la última lectura de tu cuenta. Viaja por HTTPS en la cabecera `X-Wallbit-Key` únicamente a las rutas `/api/w/`, se usa en esa solicitud y se descarta. El servidor no tiene base de datos, no guarda la clave ni los datos de la cuenta, y marca esas respuestas como `no-store`. Los nombres y direcciones de terceros que Wallbit incluye en los movimientos se eliminan antes de mostrarlos. Las alertas, la lista y los ajustes quedan en el navegador. La web no tiene ninguna ruta que envíe una orden.

## Edición local

Proofline guarda en el equipo la bitácora SQLite, los mandatos, los planes, las diferencias y las referencias necesarias para verificar operaciones. El modo demostración usa una base temporal y bloquea la conexión a una cuenta. El modo Simulación de la edición normal tiene su propia base y usa fondos ficticios.

La clave ingresada en el panel se guarda mediante el almacén seguro del sistema operativo. Desconectar la elimina de ese almacén. Revocarla en Wallbit invalida la credencial en el proveedor. Las configuraciones heredadas que cargan la clave desde un archivo o desde el entorno requieren retirarla también de ese origen.

Al vincular Wallbit, el proceso consulta saldos, activos, comisiones, tipo de cambio e historial. Las consultas de precios y noticias se hacen a Yahoo Finance, la SEC, Forex Factory y Google News. Si se habilita Claude, el comité envía el monto del mandato, el umbral, los activos, señales y titulares. Antes de activar esa integración, revisa las condiciones de tratamiento del proveedor.

Los CSV y PDF pueden contener saldos, cantidades e identificadores. Guarda las exportaciones donde controles quién puede leerlas. La edición local carece de una cuenta central de Proofline. El borrado local debe hacerse con el panel cerrado y afecta al historial y a los mandatos del equipo. Las posiciones y registros de Wallbit se administran desde Wallbit.

Esta guía describe la edición local. Para distribuir una edición comercial en Perú se requiere documentar al responsable del tratamiento, canales para ejercer derechos, plazos de retención, flujos internacionales y los demás requisitos aplicables del [Reglamento de Protección de Datos Personales](https://busquedas.elperuano.pe/dispositivo/SE/2349653-1).
