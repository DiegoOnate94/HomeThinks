# 004 — Suavizar el paso entre las pantallas de acceso

- **Status**: DONE (2026-12-29)
- **Commit**: f05211a
- **Severity**: LOW
- **Category**: Missed opportunities
- **Estimated scope**: 2 archivos: `views/acceso.py` (unas 6 líneas) y `styles.py` (unas 12 líneas de CSS)

## Problem

Las pantallas de acceso de HomeThinks (Streamlit 1.68) comparten una tarjeta y cambian solo sus campos: iniciar sesión, recuperar acceso, pedir ayuda, contraseña nueva, código nuevo y los pasos de una invitación. Al pasar de una a otra los campos se reemplazan de golpe. Como casi todas tienen dos campos y un botón en el mismo sitio, cuesta notar que ya se está en el paso siguiente.

Agregar solo CSS no sirve. `st.form` no lleva identidad en el navegador: se comprobó que, al ir de «Recuperar acceso» a «Pedir ayuda» y volver, el elemento `stForm` es siempre el mismo, y `@starting-style` solo actúa cuando un elemento aparece.

```python
# views/acceso.py:127-141, en _tarjeta() — actual
        with st.container(key="acc_campos"):
            yield avisos
```

```python
# views/acceso.py:169-170, en _inicio_sesion() — actual
        with st.container(key="acc_campos"):
            with st.form("form_login", border=False):
```

```css
/* styles.py:3985-3988 — actual */
.st-key-acc_campos {
  position: relative;
  gap: calc(16 * var(--u));
}
```

## Target

Al cambiar de pantalla, los campos, el botón y los enlaces de la nueva entran con un fundido: `opacity: 0 → 1`, `200ms var(--ease-out)`. El logo, el nombre, el rótulo de la pantalla, el pie, la ilustración y la tarjeta no se animan.

Cuatro decisiones que no se deben cambiar:

- **Solo opacidad.** Los campos quedan casi en el mismo sitio: desplazarlos sería movimiento sin motivo, y se escriben datos justo al llegar. Por eso tampoco hace falta una regla de movimiento reducido.
- **Un contenedor por pantalla, dentro de `acc_campos`.** `acc_campos` conserva su clave: de ella dependen muchas reglas de `styles.py`, y «¿Olvidaste tu clave?» se ubica respecto a él.
- **Nunca poner opacidad, transición ni `position` en `acc_login` ni en el bloque de la ilustración.** Formarían una capa propia y la ilustración taparía el fondo de la tarjeta (ver el comentario junto a `.ht-login-art`).
- **La clave sale del rótulo de la pantalla** (`titulo` o `sub`). Un error en la misma pantalla no la cambia, así que los campos no vuelven a fundirse y lo escrito se conserva.

## Repo conventions to follow

- La curva ya existe en `styles.py:84`: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`. Usar `var(--ease-out)`.
- Ejemplo a imitar en `styles.py`: la fila «Deshacer» (`[class*="st-key-lc_quitado_"]`), que también es solo un fundido con `@starting-style`.
- Las transiciones nombran propiedades concretas, nunca `all`.
- Comentarios en español, cortos, que expliquen el porqué.

## Steps

1. **`views/acceso.py`, en `_tarjeta()`.** Reemplazar las dos líneas citadas por:

   ```python
           # Un contenedor por pantalla: al cambiar de paso es otro y sus campos entran con un fundido (styles.py).
           with st.container(key="acc_campos"), st.container(key=f"acc_paso_{titulo or sub}"):
               yield avisos
   ```

2. **`views/acceso.py`, en `_inicio_sesion()`.** Reemplazar la línea `with st.container(key="acc_campos"):` (la que va seguida de `with st.form("form_login", border=False):`) por:

   ```python
           with st.container(key="acc_campos"), st.container(key="acc_paso_inicio"):
   ```

   El contenido no cambia de sangría.

3. **`styles.py:3985`, separación.** El contenedor nuevo necesita la misma que `acc_campos`. Reemplazar la regla citada por:

   ```css
   .st-key-acc_campos {
     position: relative;
   }
   .st-key-acc_campos, [class*="st-key-acc_paso_"] {
     gap: calc(16 * var(--u));
   }
   ```

   No poner `position: relative` en `acc_paso_*`.

4. **`styles.py`, animación.** Justo antes del comentario «QR de una invitación recién creada», agregar:

   ```css
   /* Pantallas de acceso: al pasar a otra, sus campos entran con un fundido (acc_paso_* en views/acceso.py) */
   [class*="st-key-acc_paso_"] {
     transition: opacity 200ms var(--ease-out);
   }
   @starting-style {
     [class*="st-key-acc_paso_"] {
       opacity: 0;
     }
   }
   ```

## Boundaries

- Modificar solo `views/acceso.py` y `styles.py`.
- No tocar la validación, los intentos, las cookies, los textos ni las claves de los formularios.
- `homethinks.db` tiene cambios sin confirmar: no tocarlo, revertirlo ni incluirlo en un commit.
- No agregar dependencias, scripts de JavaScript ni esperas en Python.
- No ejecutar `streamlit run` (regla de `CLAUDE.md`): el usuario reinicia la app.
- Si el código no coincide con lo citado, DETENERSE e informar.

## Verification

**Mecánica**, desde la raíz del proyecto:

```powershell
python -m py_compile styles.py views/acceso.py
```

```powershell
python -c "import styles; c = styles.CLEAN_CSS; assert c.count('{') == c.count('}'); assert c.count('@starting-style') == 9; assert c.count('st-key-acc_paso_') == 3; print('OK')"
```

El primero no muestra nada; el segundo, `OK` (antes del cambio hay 8 bloques `@starting-style`).

**En la app**, tras reiniciarla. Abrir `https://127.0.0.1:8501` muestra el inicio de sesión sin cerrar la sesión de `localhost`, porque la cookie es de cada dirección:

- **Pasos:** «¿Olvidaste tu clave?», «¿Sin código? Pide ayuda al administrador», «Volver» y «Volver a iniciar sesión». Los campos se funden en cada cambio; el logo, la ilustración y la tarjeta no parpadean. No enviar ningún formulario.
- **Medidas:** en una ventana de 1211 × 908, la tarjeta mide lo mismo que antes: 697 px en el inicio de sesión, 733 en «Recuperar acceso» y 690 en «Pedir ayuda». «¿Olvidaste tu clave?» sigue a la derecha de «Mantener sesión».
- **Teléfono (375 × 812):** la ilustración sigue detrás de la tarjeta, sin tapar su fondo durante el fundido, y no aparece desplazamiento.
- **Error en la misma pantalla:** enviar «Verificar código» con los campos vacíos, una sola vez. Sale el error y los campos no vuelven a fundirse.
- **Cámara lenta:** en DevTools › Animations, al 10 %, no debe verse el paso anterior dentro del nuevo.

No probar aquí los pasos que cambian una contraseña o un código: usan el mismo contenedor.

**Done when**: los dos comandos pasan, los campos se funden en cada cambio de pantalla y las medidas no cambiaron.
