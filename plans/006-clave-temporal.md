# 006 — Suavizar la aparición de la contraseña temporal en Usuarios

- **Status**: DONE (2026-12-29)
- **Commit**: b43bde3
- **Severity**: LOW
- **Category**: Missed opportunities
- **Estimated scope**: 2 archivos: `views/usuarios.py` (2 líneas) y `styles.py` (unas 14 líneas de CSS)

## Problem

En el Administrador de Usuarios de HomeThinks (Streamlit 1.68), al generar una contraseña al azar se cierra la ventana de «Opciones» o «Nuevo usuario» y aparece de golpe una tarjeta entre los indicadores y la lista, que empuja todo hacia abajo. Esa contraseña se muestra una sola vez, y nada lleva la vista hacia ella.

```python
# views/usuarios.py:63-70, en _clave_generada() — actual
    datos = st.session_state.get(CLAVE_GENERADA)
    if not datos:
        return
    _, nombre, user, clave = datos
    with st.container(border=True):
        st.markdown(f"#### :material/key: Contraseña temporal de {escape(nombre)}")
```

## Target

La tarjeta completa entra una vez, al generarse: `opacity: 0; translateY(-4px)` → su sitio, `250ms var(--ease-out)`. Con movimiento reducido solo se funde: `200ms ease`.

Decisiones que no se deben cambiar:

- **Sin escala.** El QR de las invitaciones usa `scale(0.97)` porque mide 220 px. Esta tarjeta ocupa todo el ancho: en una pantalla grande cada borde se movería más de 30 px.
- **La contraseña se lee completa desde el principio:** sin revelarla letra por letra, sin esperas ni destellos.
- **Un contenedor con clave alrededor de la tarjeta, no en ella.** En esta app un contenedor con `key` pierde el aspecto de tarjeta (ver «Paper Cards» en `styles.py`).
- **La clave lleva el id de la persona, nunca la contraseña.** Con otra persona es un contenedor nuevo y vuelve a entrar; al buscar o filtrar es el mismo y no se repite. La clave queda como clase CSS en la página: poner ahí la contraseña la dejaría escrita en otro lugar.
- **«Listo, ocultar» no se anima:** Streamlit quita el elemento de inmediato.

## Repo conventions to follow

- La curva ya existe en `styles.py`: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`. Usar `var(--ease-out)`.
- Ejemplo a imitar en `styles.py`: el QR de una invitación (`.st-key-hog_qr`), con `transition` y `@starting-style`.
- Las transiciones nombran propiedades concretas, nunca `all`.
- Comentarios en español, cortos, que expliquen el porqué.

## Steps

1. **`views/usuarios.py`, en `_clave_generada()`.** Reemplazar las líneas `_, nombre, user, clave = datos` y `with st.container(border=True):` que le sigue por:

   ```python
       uid, nombre, user, clave = datos
       # Con key: el gancho de su animación de entrada (styles.py). Nunca poner la contraseña en la clave.
       with st.container(key=f"usr_clave_{uid}"), st.container(border=True):
   ```

   El contenido no cambia de sangría.

2. **`styles.py`, animación.** Justo antes del comentario que empieza por «Calendario: al cambiar de mes las semanas entran», agregar:

   ```css
   /* Contraseña temporal recién generada (Usuarios). Sin escala: la tarjeta ocupa todo el ancho */
   [class*="st-key-usr_clave_"] {
     transition: opacity 250ms var(--ease-out), transform 250ms var(--ease-out);
   }
   @starting-style {
     [class*="st-key-usr_clave_"] {
       opacity: 0;
       transform: translateY(-4px);
     }
   }
   ```

3. **`styles.py`, movimiento reducido.** En el último bloque `@media (prefers-reduced-motion: reduce)`, en la lista que termina en `.st-key-hog_qr {` y usa `transition: opacity 200ms ease`, reemplazar `  .st-key-hog_qr {` por:

   ```css
     [class*="st-key-usr_clave_"],
     .st-key-hog_qr {
   ```

## Boundaries

- Modificar solo `views/usuarios.py` y `styles.py`.
- No tocar cómo se genera, guarda u oculta la contraseña, ni los textos.
- `homethinks.db` tiene cambios sin confirmar: no tocarlo, revertirlo ni incluirlo en un commit.
- No agregar dependencias, JavaScript ni esperas en Python.
- No ejecutar `streamlit run` (regla de `CLAUDE.md`): el usuario reinicia la app.
- Si el código no coincide con lo citado, DETENERSE e informar.

## Verification

**Mecánica**, desde la raíz del proyecto:

```powershell
python -m py_compile styles.py views/usuarios.py
```

```powershell
python -c "import styles; c = styles.CLEAN_CSS; assert c.count('{') == c.count('}'); assert c.count('@starting-style') == 11; assert c.count('st-key-usr_clave_') == 3; print('OK')"
```

El primero no muestra nada; el segundo, `OK` (antes del cambio hay 10 bloques `@starting-style`).

**Lógica**, con una base de prueba (variable `HOMETHINKS_DB_URL` apuntando a un SQLite temporal, nunca `homethinks.db`) y `AppTest`: generar para una persona, ejecutar otra vez, generar para otra y ocultar. El contenedor lleva el id de cada una, se conserva entre ejecuciones y desaparece al ocultar.

**En la app**, tras reiniciarla. Generar una contraseña cambia la de esa persona y cierra sus sesiones: probar solo con un usuario de prueba.

- La tarjeta entra una vez, conserva su aspecto (fondo blanco, borde y separación) y no cambia de ancho.
- Escribir en «Buscar» o cambiar el filtro no repite la animación.
- Teléfono (375 × 812): sin desplazamiento horizontal.
- Con «prefers-reduced-motion» (DevTools › Rendering), solo se funde.

**Done when**: los dos comandos pasan y la tarjeta entra con suavidad una sola vez por contraseña generada para una persona.
