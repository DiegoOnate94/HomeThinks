"""Sesión de base de datos compartida entre la página y sus ventanas.

Con la base externa, abrir una sesión cuesta unos tres viajes por la red (comprobar la conexión, abrir la transacción y
cerrarla). Al abrirse, una ventana (st.dialog) o un fragmento se dibuja dentro de la misma ejecución que la página, que ya
tiene la suya; cuando se vuelve a ejecutar solo, la página no se ejecuta y necesita una propia."""
import threading
from contextlib import contextmanager

from database import SessionLocal

_actual = threading.local()  # cada ejecución de Streamlit ocupa un hilo: no se mezclan las de dos personas


@contextmanager
def sesion_pagina(db):
    """Presta `db`, la sesión de la página, mientras dure el bloque (solo la usa app.py)."""
    _actual.db = db
    try:
        yield db
    finally:
        _actual.db = None


@contextmanager
def sesion_ventana():
    """Sesión para leer lo que muestra una ventana o un fragmento: la de la página si se está dibujando, sin cerrarla al
    terminar, o una nueva si se ejecuta solo. Para guardar, siempre `SessionLocal()` (como `ejecutar`)."""
    db = getattr(_actual, "db", None)
    if db is not None:
        yield db
    else:
        with SessionLocal() as propia:
            yield propia
