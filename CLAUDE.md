# Proyecto: HomeThinks (App Local de Gestión de Hogar)

- **Stack:** Python, Streamlit, SQLAlchemy 2.0 (estilo declarativo moderno) y dos motores: SQLite (`homethinks.db`) en el equipo y PostgreSQL (Supabase) en la nube. Todo debe funcionar en ambos.
- **Nombres en este documento:** «Dashboard» es la pantalla «Inicio» y «Categorías» es la opción «Categorías y Etiquetas». En el código que navega va siempre el texto exacto de la opción del menú.
- **Prohibición estricta:** NUNCA importar `sqlite3` ni escribir SQL crudo (`text()`, `execute("SELECT...")`, etc.). Toda consulta, filtro, agregación y DDL debe hacerse 100% con SQLAlchemy, para que sirva igual en SQLite y PostgreSQL y se pueda migrar a SQL Server.

## Reglas por tema

El detalle está en `.claude/rules/`. Cada archivo se carga solo al leer o editar las vistas de su tema, pero **no al trabajar en `services.py`**, que es común a todos (ahí solo se carga `rendimiento.md`), ni al modificar archivos con comandos de la terminal: en esos casos, leer antes el del tema.

| Archivo | Cuándo leerlo |
|---|---|
| [rendimiento.md](.claude/rules/rendimiento.md) | `services.py`, `app.py` o una vista: consultas, sesión de la base, fragmentos y ventanas. |
| [base-datos.md](.claude/rules/base-datos.md) | `database.py`, `models.py`, cambios de esquema o la base externa (PostgreSQL). |
| [usuarios.md](.claude/rules/usuarios.md) | Acceso, contraseñas, familias, invitaciones, «Usuarios» y «Uso de la App». |
| [cuentas.md](.claude/rules/cuentas.md) | Cuentas, bolsillos, cuentas privadas y compartidas, otras monedas, transferencias y recurrentes. **Obligatorio antes de listar o sumar `Movimiento` o mostrar un saldo.** |
| [tarjetas.md](.claude/rules/tarjetas.md) | Compras con tarjeta, cortes, pagos, cargos y etiquetas. |
| [presupuesto.md](.claude/rules/presupuesto.md) | Presupuestos, categorías, pasillos y subcategorías por etiqueta. **Obligatorio antes de sumar gastos por categoría.** |
| [creditos.md](.claude/rules/creditos.md) | Créditos, préstamos y CDT. |
| [compras.md](.claude/rules/compras.md) | Listas de compras, compras parciales, supermercados y precios. |
| [cocina.md](.claude/rules/cocina.md) | Artículos y Despensa, Recetario y Planificador de Menú. |
| [inicio.md](.claude/rules/inicio.md) | Dashboard y Calendario. |
| [interfaz.md](.claude/rules/interfaz.md) | Cualquier pantalla: textos, colores, botones, ventanas y campos. |
| [estilos.md](.claude/rules/estilos.md) | `styles.py`, el menú lateral o `.streamlit/config.toml`. |
| [https.md](.claude/rules/https.md) | `configurar_https.py` y el certificado local. |

Una regla nueva va en el archivo de su tema y en un solo lugar; aquí, solo lo que vale para todo el proyecto.

## Arquitectura modular

- `models.py`: Modelos ORM de las tablas del sistema.
- `database.py`: Engine SQLite (`check_same_thread=False`), `SessionLocal`, `Base` e `init_db()` idempotente. `revisar_archivo_db()` (al inicio de cada ejecución de `app.py`) descarta las conexiones si `homethinks.db` fue reemplazado con la app corriendo (un push que llega a Streamlit Community Cloud), porque SQLite no deja escribir en el archivo anterior. Para quitar una columna de un modelo, agregarla a `COLUMNAS_ELIMINADAS` de `database.py`: `init_db()` recrea la tabla sin ella y conserva lo demás (sin esa lista, una columna sobrante en la BD no se toca). En PostgreSQL esto falla, también al agregar una columna, si otras tablas apuntan a esa: ver `.claude/rules/base-datos.md`.
- `services.py`: Toda la lógica de negocio, validaciones y transacciones recibiendo `db: Session`.
- `app.py`: Interfaz Streamlit limpia; jamás consulta la BD directamente, solo llama a `services.py`.
- `styles.py`: CSS global del Sistema de Diseño UI (Paper Card), inyectado en todas las vistas de `app.py`.

## Convenciones del esquema

- PKs simples (`UsuarioId`, `FamiliaId`, `ArticuloId`, `RecetaId`, etc.) como `Integer` con `primary_key=True, autoincrement=True`.
- Campos `nvarchar` y `nchar` mapeados como `String(longitud)` para evitar padding de espacios.
- La semilla crea `UsuarioId = 1` (`admin`, administrador de la app) y `FamiliaId = 1` (`Hogar Principal`). La sesión la fija el login: las vistas leen `usuario_id()` y `familia_id()` de `views/common.py`, nunca un valor por defecto.
- `FamiliaMiembro.RolFamilia`: `A` = Administrador, `M` = Miembro, `L` = Solo lectura (`svc.ROLES_FAMILIA`).
- Códigos de estado cocina:
  - `MenuMomento`: `D` = Desayuno, `A` = Almuerzo, `C` = Cena, `S` = Snack.
  - `ListaEstado`: `P` = Pendiente, `C` = Comprada.
  - `ArticuloFrecuenciaCompra`: `S` = Semanal (7 días), `Q` = Quincenal (15), `M` = Mensual (30), `NULL` = sin frecuencia.

## Fecha y hora (país de la familia)

- La app usa la hora del país de la familia activa, no la del servidor (Streamlit Community Cloud está en UTC). **Nunca usar `date.today()` ni `datetime.now()` para lo que ve o registra la familia: usar `reloj.hoy()` y `reloj.ahora()`** (`reloj.py`), que devuelven valores sin zona, como se guardan en la BD.
- Siguen con la hora del servidor las marcas internas que solo se comparan entre sí: `...FechaCrea`, `PrestamoCuotaDesde`, `NotificacionFecha` y las vigencias de contraseñas, códigos e invitaciones. Para mostrar una, `reloj.de_servidor(valor)`. Cambiar de país no modifica las fechas ya guardadas.

## Permisos y familias

- **Roles:** toda escritura pasa por `_transaccion(db)` en `services.py`, que exige rol `A` o `M` en la familia activa. Nunca llamar a `db.commit()` por fuera. `exigir_rol=False` es solo para servicios de usuarios y familias, que reciben `actor_id` y validan sus propios permisos.
- **Botones con rol `L`:** no se dibuja ningún botón ni campo que guarde en la familia. `app.py` anota el rol con `fijar_lectura()` y las vistas lo leen con `en_lectura()` (`views/common.py`), que no consulta y sirve en los fragmentos: los encabezados terminan tras el título, `boton_ventana()` no dibuja nada (salvo `en_solo_lectura=True`, para lo de la propia persona: Mi Cuenta, sus opciones de miembro, Usuarios) y los textos no nombran botones que no están. Todo botón nuevo que guarde debe revisarlo. Es solo dibujo: el permiso lo exige `_transaccion(db)`. En la lista pendiente se ven las marcas de quien compra, sin poder cambiarlas ni cerrar la compra.
- **Cambio de familia:** usar `cambiar_familia()` o `abrir_sesion()` de `views/common.py`, que vacían `st.session_state` (guarda identificadores de la familia anterior).
- **Sin borrado:** usuarios, familias y membresías se desactivan (estado `I`), no se eliminan. El propietario (`Familia.UsuarioId`) siempre es administrador.

## Regla de ejecución

- Nunca ejecutes `streamlit run` directamente porque bloquea la terminal; verifica los cambios corriendo scripts cortos de Python o pruebas con `python -c "..."`.
- **Ver un cambio:** al guardar cualquier `.py` (también `styles.py`, `views/*`, `services.py` y `models.py`), Streamlit vuelve a importar los módulos en la siguiente ejecución: basta con recargar la página, sin reiniciar. `runOnSave` está apagado, así que no se recarga sola. Hay que reiniciar con `python -m streamlit run app.py` (`streamlit` no está en el PATH) solo si cambian `config.toml`, las variables de entorno o los paquetes instalados, o si al recargar no aparece la versión nueva. La app corre en `https://localhost:8501` si HTTPS está activo (ver `.claude/rules/https.md`).
  - Para ajustar CSS, probarlo antes inyectándolo en la página abierta con el navegador integrado.
  - Tras recargar o reiniciar, confirmar que cargó la versión nueva (por ejemplo, buscando una regla nueva en los `<style>` de la página) antes de verificar.
