---
paths:
  - "database.py"
  - "models.py"
  - "copiar_base.py"
---

# Base de datos

## Base externa y conexiones

- **Base externa:** con la variable `HOMETHINKS_DB_URL` (en Streamlit Community Cloud, desde Settings › Secrets) `database.py` usa esa base en vez de `homethinks.db` (`url_base_datos()` cambia `postgres://`/`postgresql://` por `postgresql+psycopg://`, driver `psycopg[binary]`; `crear_motor()`, `ES_SQLITE`). Hace falta en la nube porque allí el disco es temporal y `homethinks.db` vuelve a la copia de GitHub en cada reinicio. `revisar_archivo_db()` solo actúa con SQLite. `init_db()` corre en cada arranque: lee las columnas de todas las tablas en una consulta (`_columnas_bd()`), llama a `create_all()` solo con las tablas que falten y no revisa nada tabla por tabla (así tardaba medio minuto en la nube); una comprobación nueva debe usar ese resultado. En PostgreSQL, tras insertar filas con el id fijo (la semilla, una tabla recreada) llamar a `ajustar_secuencias(conn, [tablas])` en la misma transacción; sin eso la próxima fila chocaría. `python copiar_base.py <url>` copia `homethinks.db` a una base externa vacía en una transacción (`_padres_primero()` ordena las tablas que se apuntan a sí mismas, como `Cuenta`) y ajusta las secuencias. En uso: Supabase por el Session pooler (la conexión directa es solo IPv6). Ojo: `_sync_tablas_vacias()` (columnas nuevas o de `COLUMNAS_ELIMINADAS`) borra y recrea la tabla, y PostgreSQL no deja borrar una tabla a la que apuntan claves foráneas: un cambio de esquema en una tabla referenciada necesita una migración aparte en la base externa.
- **Conexiones a la base externa:** `OPCIONES_EXTERNA` de `database.py` las limita (5 a la vez, 3 quedan abiertas). Al publicar, Streamlit vuelve a importar los módulos sin reiniciar el proceso: `_motor_del_proceso()` reutiliza el motor (anotado en el módulo `_homethinks_motor` de `sys.modules`), porque el anterior quedaría vivo con sus conexiones hasta agotar las del servidor. No crear otro motor en la app. Si la base no responde al abrir la página, `aviso_sin_conexion()` de `views/common.py` muestra un aviso con «Reintentar» (envuelve el arranque y el acceso en `app.py`).
- **Modelos recargados:** al publicar, Streamlit puede volver a importar `models.py` con `database` (y su `Base`) aún en memoria. Por eso `models.py` empieza por vaciar `Base.registry` y `Base.metadata` si ya tienen tablas: sin eso la app quedaba caída («Table … is already defined») hasta un Reboot. No quitarlo ni definir modelos en otro módulo.
- `_arranque(id(svc))` en `app.py`: al publicar sin reiniciar el proceso, `init_db()` vuelve a correr y crea las tablas y columnas nuevas.
