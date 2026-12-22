"""Copia todos los datos de homethinks.db a una base externa (por ejemplo PostgreSQL en Supabase o Neon).

Uso:
    python copiar_base.py "postgresql://usuario:clave@servidor:5432/basedatos"

Sin la dirección como argumento usa la variable HOMETHINKS_DB_URL. Crea las tablas en la base destino y copia las
filas conservando sus ids, todo en una transacción. Se niega a copiar si la base destino ya tiene datos, para no
mezclar ni pisar nada. Después pon la misma dirección en HOMETHINKS_DB_URL (en Streamlit Community Cloud, en
Settings › Secrets) para que la app la use.
"""
import sys

from sqlalchemy import func, inspect, select

import database
import models  # noqa: F401  (registra los modelos en Base.metadata)
from database import Base, DB_PATH, ajustar_secuencias, crear_motor, url_base_datos

LOTE = 500


def copiar(url_destino: str) -> dict[str, int]:
    """Copia homethinks.db a `url_destino`. Devuelve las filas copiadas por tabla."""
    if not DB_PATH.exists():
        raise SystemExit(f"No se encontró {DB_PATH}.")
    url = url_base_datos(url_destino)
    if url.startswith("sqlite"):
        raise SystemExit("La dirección de destino no es una base externa.")
    origen = crear_motor(url_base_datos(""))
    destino = crear_motor(url)

    # Pone al día el esquema de homethinks.db (columnas nuevas o quitadas) antes de leerla. Solo si la app usa
    # homethinks.db (sin HOMETHINKS_DB_URL): init_db() trabaja sobre la base de la app.
    if database.ES_SQLITE:
        database.init_db()

    tablas = Base.metadata.sorted_tables
    Base.metadata.create_all(destino)
    with destino.connect() as conn:
        con_datos = [t.name for t in tablas if conn.execute(select(func.count()).select_from(t)).scalar()]
    if con_datos:
        raise SystemExit("La base destino ya tiene datos (" + ", ".join(con_datos[:5])
                         + ("…" if len(con_datos) > 5 else "") + "). No se copió nada.")

    copiadas: dict[str, int] = {}
    with origen.connect() as leer, destino.begin() as escribir:
        for tabla in tablas:
            filas = [dict(f._mapping) for f in leer.execute(select(tabla))]
            for i in range(0, len(filas), LOTE):
                escribir.execute(tabla.insert(), filas[i:i + LOTE])
            copiadas[tabla.name] = len(filas)
        ajustar_secuencias(escribir)
    return copiadas


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else url_base_datos()
    if not url or url.startswith("sqlite"):
        raise SystemExit(__doc__)
    copiadas = copiar(url)
    total = sum(copiadas.values())
    print(f"Listo: {total} filas copiadas en {sum(1 for n in copiadas.values() if n)} tablas con datos.")
    print(f"Destino: {crear_motor(url_base_datos(url)).url.render_as_string(hide_password=True)}")


if __name__ == "__main__":
    main()
