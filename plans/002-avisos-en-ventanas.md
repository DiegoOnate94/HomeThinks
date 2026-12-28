# 002 — Animar los errores y advertencias que salen dentro de las ventanas

- **Status**: DONE (2026-12-28)
- **Commit**: ca07909
- **Severity**: MEDIUM
- **Category**: Missed opportunities
- **Estimated scope**: 1 archivo: `styles.py` (unas 13 líneas de CSS)

## Problem

HomeThinks es una app Streamlit 1.68. Casi todo se registra y edita en ventanas (`st.dialog`). Si al guardar algo falla, o si un gasto deja una cuenta en negativo, el aviso aparece de golpe dentro de la ventana y empuja lo que tiene debajo. Los avisos de la página y los de las pantallas de acceso sí entran con un fundido.

De dónde salen, por ejemplo:

- `views/common.py:340`, en `ejecutar()`: `st.error(str(e))`, el error de casi todos los formularios.
- `views/finanzas/__init__.py:97`, en `avisar_saldo()`: `st.warning(...)`, al escribir el monto de un gasto.
- `views/finanzas/__init__.py:130`, en `ejecutar_baja()`: `(aviso or st).error(str(e))`.

Código actual que se modifica:

```css
/* styles.py:4385-4395 — actual */
/* Avisos tras guardar (mostrar_flash en views/common.py) y errores de las pantallas de acceso: entran con un
   fundido y bajan 4 px, para que se note que algo cambió aunque la vista se redibuje igual. */
:is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"] {
  transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
}
@starting-style {
  :is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"] {
    opacity: 0;
    transform: translateY(-4px);
  }
}
```

```css
/* styles.py:4548-4551, dentro de @media (prefers-reduced-motion: reduce) — actual */
  :is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"],
  .st-key-hog_qr {
    transition: opacity 200ms ease;
  }
```

## Target

Los `st.error` y `st.warning` de una ventana entran desde `opacity: 0; transform: translateY(-4px)`, con `opacity` y `transform` a `200ms var(--ease-out)`. Con `prefers-reduced-motion: reduce` queda solo el fundido, `opacity 200ms ease`.

Tres decisiones que no se deben cambiar:

- **Solo errores y advertencias.** Streamlit les pone `role="alert"` en `stAlertContainer`, hijo directo de `stAlert`; `st.info` y `st.success` llevan `role="status"`. Los `st.info` de las ventanas son casi todos textos fijos («Primero crea una cuenta…») y no deben moverse.
- **`@starting-style` y no `@keyframes`.** Lo que ya está al abrir la ventana entra con ella: React Aria cancela las transiciones en curso al abrirla. Con `@keyframes` esos avisos fijos se animarían además de la ventana.
- **La salida y el empuje de lo de abajo quedan instantáneos.** Streamlit retira el elemento sin esperar, y animar la altura movería el botón que la persona está por pulsar.

## Repo conventions to follow

- La curva ya existe en `styles.py:84`: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`. Usar `var(--ease-out)`.
- El ejemplo a imitar es la regla citada arriba: mismos valores, en un bloque propio justo después.
- Las transiciones nombran propiedades concretas, nunca `all`.
- Comentarios del CSS en español, cortos, que expliquen el porqué.

## Steps

1. **`styles.py`, después del bloque `@starting-style` de «Avisos tras guardar» (línea 4395)** y antes del comentario «Globos de st.popover», agregar:

   ```css
   /* Errores y advertencias dentro de una ventana: igual. role="alert" deja fuera los st.info, que son textos fijos */
   [data-testid="stDialog"] [data-testid="stAlert"]:has(> [role="alert"]) {
     transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
   }
   @starting-style {
     [data-testid="stDialog"] [data-testid="stAlert"]:has(> [role="alert"]) {
       opacity: 0;
       transform: translateY(-4px);
     }
   }
   ```

2. **`styles.py`, movimiento reducido (línea 4548).** Agregar el selector a la regla que ya existe:

   ```css
     :is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"],
     [data-testid="stDialog"] [data-testid="stAlert"]:has(> [role="alert"]),
     .st-key-hog_qr {
       transition: opacity 200ms ease;
     }
   ```

   Al no estar `transform` en `transition`, el desplazamiento desaparece.

## Boundaries

- Modificar solo `styles.py`. No tocar las vistas, los textos de los avisos ni dónde se dibujan.
- `homethinks.db` tiene cambios sin confirmar: no tocarlo, revertirlo ni incluirlo en un commit.
- No cambiar la entrada de las ventanas ni la de los globos.
- No agregar dependencias, scripts de JavaScript ni esperas en Python.
- No ejecutar `streamlit run` (regla de `CLAUDE.md`): el usuario reinicia la app.
- Si el código no coincide con lo citado, DETENERSE e informar.

## Verification

**Mecánica**, desde la raíz del proyecto:

```powershell
python -c "import styles; c = styles.CLEAN_CSS; assert c.count('{') == c.count('}'); assert c.count('@starting-style') == 7; assert c.count('[data-testid=\'stAlert\']:has(> [role=\'alert\'])'.replace(chr(39), chr(34))) == 3; print('OK')"
```

Debe mostrar `OK` (antes del cambio hay 6 bloques `@starting-style`).

**En la app.** Antes de pedir el reinicio, se puede probar inyectando el CSS en la página abierta. Después, pedir al usuario que reinicie con `python -m streamlit run app.py`. Ninguna de estas pruebas guarda datos:

- **Advertencia:** en Transacciones, abrir «Ingreso / gasto», elegir Gasto y una cuenta de ahorros con saldo visible, y escribir un monto mayor que su saldo. La advertencia se funde y baja 4 px. Al cambiar el monto por otro también mayor, solo cambia el texto: no se repite la entrada. Cerrar sin guardar.
- **Error:** en Mi Cuenta, abrir el cambio de contraseña y escribir dos contraseñas nuevas distintas. El error entra igual. Un segundo intento seguido puede cambiar solo el texto: es lo esperado.
- **Al abrir:** abrir una ventana que ya muestre una advertencia. Debe llegar con la ventana, sin un segundo movimiento.
- **Textos fijos:** un `st.info` dentro de una ventana no se anima.
- **Las dos clases de ventana:** repetir la advertencia al menos en una corrediza, y comprobar que las centradas de Inicio (un día del calendario) se abren igual que antes.
- **Cámara lenta:** en DevTools › Animations, al 10 %, el aviso nunca se aleja más de 4 px de su sitio.
- **Movimiento reducido:** en DevTools › Rendering, activar `prefers-reduced-motion: reduce`. Solo queda el fundido.
- **Teléfono (menos de 640 px):** repetir la advertencia.

**Done when**: el comando muestra `OK`, los errores y advertencias entran como se describe y nada se mueve dos veces al abrir una ventana.
