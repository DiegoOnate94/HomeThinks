---
paths:
  - "views/finanzas/creditos.py"
  - "views/finanzas/prestamos.py"
  - "views/finanzas/cdt.py"
---

# Créditos, préstamos y CDT

## Seguros de los créditos (endoso)

- `Credito.CreditoSeguro` es el total mensual; su desglose va en `CreditoSeguroVida`, `CreditoSeguroInmueble` y `CreditoSeguroOtros` (todos NULL = crédito sin desglose: `svc.seguros_credito()` lo muestra en «otros»). `CreditoEndosoVida` / `CreditoEndosoInmueble`: póliza externa endosada al banco, ese seguro queda en 0.
- «Seguros» en cada crédito (con endoso) (`form_seguros()` en `views/finanzas/creditos.py`, en su ventana corrediza) llama a `svc.actualizar_seguros_credito()`: cambia el seguro de las cuotas pendientes desde la cuota elegida y recalcula su total y `CreditoMontoPendiente`; capital, interés y saldo no cambian.
- Si un extracto cambia el total de seguros, la diferencia va a `CreditoSeguroOtros` (o se pierde el desglose si no alcanza).

## Eliminar un crédito

- «Eliminar» en cada crédito activo, o en «Créditos pagados» (`form_eliminar()` en `views/finanzas/creditos.py`, en su ventana corrediza), llama a `svc.eliminar_credito()`: borra el crédito y sus cuotas. Los gastos de las cuotas pagadas se conservan en Transacciones, salvo que se marque anularlos (`anular_pagos`, el dinero vuelve a sus cuentas). Los abonos a capital no están enlazados al crédito: se anulan desde Transacciones.

## Proyección de abonos en los créditos

- En «Tabla de amortización» de cada crédito, la pestaña «Proyección con abonos» (`proyeccion_abonos()` en `views/finanzas/creditos.py`, un `st.fragment` que no consulta la BD) simula abonos extraordinarios digitados en la columna «Abono extra» de la misma tabla (`st.data_editor`). `svc.proyectar_abonos_credito()` recalcula con las reglas de `registrar_abono_capital_credito` y no guarda nada; un cambio en esas reglas va en los dos.
- La vista lee `edited_rows` de `st.session_state` antes de dibujar la tabla. Para que Streamlit conserve lo digitado al cambiar los demás valores, la `key`, las columnas, sus tipos y el número de filas deben quedar iguales: las cuotas que ya no se pagan van en blanco, no se quitan.
- Con esa pestaña a la vista, `styles.py` oculta los botones del crédito (`cred_acc_*`): la regla depende de que la proyección sea la segunda pestaña dentro de `cred_tabla_*`.

## Consultas de estas pantallas

- CDT: `listar_cdts()` trae los pagos en la misma consulta (son pocos por CDT) y ordenados por `CDTPagoId`.
- Créditos, Préstamos y CDT piden `listar_cuentas(con_bolsillos=False)` en la página (aviso de cuentas privadas) y en sus ventanas; en Créditos, «Extracto» y «Seguros» no usan las cuentas, y el crédito de cada ventana sale de la lista de la página (`listar_creditos(incluir_pagados=True)`, en `_memoria`).
