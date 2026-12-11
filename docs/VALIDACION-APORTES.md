# Aportes y rebalanceo, simulación histórica

Comando de reproducción: `python -m piloto.aportes`.

Se fijaron las reglas antes de correr esta comparación. El tramo de evaluación es del **4 de enero de 2021 al 30 de noviembre de 2026**, con **1.484 sesiones** de cierre ajustado de Yahoo Finance y **71 aportes de US$100**. Las reglas 60 % VT / 40 % SGOV y la banda de ±5 puntos porcentuales se formularon a priori, sin ajustar parámetros a las observaciones de ese tramo. El escenario de rebalanceo cada mes es una sensibilidad adicional fija. Para investigar una variante aprendida habría que reservar un tramo futuro de evaluación independiente.

En cada primer día bursátil del mes se simula un aporte. Se calcula el desvío usando el cierre anterior, se ejecuta al cierre siguiente y se permiten fracciones. El TWR elimina el efecto de los aportes y la caída máxima se calcula sobre la misma serie ajustada por flujos. El saldo se valora al último cierre del estudio. La simulación contempla comisión proporcional y deslizamiento fijo. Impuestos, FX, mínimos de orden, restricciones de fracciones y liquidación final quedan fuera.

## Comisión 0,40 % y deslizamiento 0,05 % por orden

| Regla | TWR anualizado | Caída máxima | Saldo final USD | Órdenes | Costos USD |
|---|---:|---:|---:|---:|---:|
| VT/SGOV, ajustar con aportes | 7,33 % | −16,49 % | 9.382,65 | 131 | 31,81 |
| VT/SGOV, banda ±5 pp | 7,33 % | −16,49 % | 9.382,65 | 131 | 31,81 |
| VT/SGOV, rebalanceo mensual | 7,34 % | −16,50 % | 9.386,30 | 142 | 34,60 |
| SPY, aportes mensuales | 13,03 % | −24,80 % | 10.912,04 | 71 | 31,81 |

La banda generó el mismo resultado que ajustar con aportes. Forzar el rebalanceo mensual añadió 11 órdenes y US$2,79 de costos, con un saldo final US$3,65 mayor en esta muestra. Al duplicar costos, ambas variantes VT/SGOV quedan en 6,95 % anualizado al redondear; SPY en 12,63 %. La cartera mixta tuvo una caída menor a cambio de menos retorno en el tramo observado. Son carteras con exposiciones distintas. Este ejercicio no demuestra superioridad futura y queda separado de las reglas de ejecución del panel.
