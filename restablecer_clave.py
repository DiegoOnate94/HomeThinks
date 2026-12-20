"""Recupera el acceso cuando alguien olvida su contraseña (se ejecuta en el equipo donde está la app):

    python restablecer_clave.py <usuario>
"""
import sys
from getpass import getpass

import services as svc
from database import SessionLocal


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    nueva = getpass("Nueva contraseña: ")
    if nueva != getpass("Repítela: "):
        print("Las contraseñas no coinciden.")
        return 1
    with SessionLocal() as db:
        try:
            svc.restablecer_clave_local(db, sys.argv[1], nueva)
        except svc.ServiceError as e:
            print(e)
            return 1
    print(f"Contraseña de '{sys.argv[1]}' actualizada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
