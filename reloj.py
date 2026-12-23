"""Fecha y hora de la familia activa.

El servidor puede estar en otro país (Streamlit Community Cloud usa UTC: en Colombia el día cambiaría a las 7 p. m.).
La app usa `reloj.hoy()` y `reloj.ahora()` en vez de `date.today()` y `datetime.now()`: dan la fecha y la hora de la
zona horaria de la familia (tabla `FamiliaUbicacion`), sin zona anotada, como se guardan en la BD.

Siguen con la hora del servidor las marcas internas (`...FechaCrea`, vigencias de contraseñas e invitaciones), que solo
se comparan entre sí; para mostrar una de ellas usar `reloj.de_servidor()`.
"""
from datetime import date, datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

ZONA_DEFECTO = "America/Bogota"  # familias sin país elegido (la moneda por defecto también es el peso colombiano)

# Código ISO 3166 -> (país, {zona horaria: ciudad o región}). La ciudad solo se muestra si el país tiene varias zonas.
PAISES: dict[str, tuple[str, dict[str, str]]] = {
    "DE": ("Alemania", {"Europe/Berlin": ""}),
    "AR": ("Argentina", {"America/Argentina/Buenos_Aires": ""}),
    "AU": ("Australia", {"Australia/Sydney": "Sídney y Melbourne", "Australia/Brisbane": "Brisbane",
                         "Australia/Adelaide": "Adelaida", "Australia/Darwin": "Darwin",
                         "Australia/Perth": "Perth"}),
    "BO": ("Bolivia", {"America/La_Paz": ""}),
    "BR": ("Brasil", {"America/Sao_Paulo": "Brasilia y São Paulo", "America/Manaus": "Manaos",
                      "America/Rio_Branco": "Río Branco", "America/Noronha": "Fernando de Noronha"}),
    "CA": ("Canadá", {"America/Toronto": "Toronto y Montreal", "America/Halifax": "Halifax",
                      "America/St_Johns": "Terranova", "America/Winnipeg": "Winnipeg", "America/Regina": "Regina",
                      "America/Edmonton": "Calgary y Edmonton", "America/Vancouver": "Vancouver"}),
    "CL": ("Chile", {"America/Santiago": "Santiago", "America/Punta_Arenas": "Magallanes",
                     "Pacific/Easter": "Isla de Pascua"}),
    "CO": ("Colombia", {"America/Bogota": ""}),
    "CR": ("Costa Rica", {"America/Costa_Rica": ""}),
    "CU": ("Cuba", {"America/Havana": ""}),
    "EC": ("Ecuador", {"America/Guayaquil": "Continental", "Pacific/Galapagos": "Galápagos"}),
    "SV": ("El Salvador", {"America/El_Salvador": ""}),
    "ES": ("España", {"Europe/Madrid": "Península y Baleares", "Atlantic/Canary": "Canarias"}),
    "US": ("Estados Unidos", {"America/New_York": "Este (Nueva York, Miami)", "America/Chicago": "Centro (Chicago, Houston)",
                              "America/Denver": "Montaña (Denver)", "America/Phoenix": "Arizona",
                              "America/Los_Angeles": "Pacífico (Los Ángeles)", "America/Anchorage": "Alaska",
                              "Pacific/Honolulu": "Hawái"}),
    "FR": ("Francia", {"Europe/Paris": ""}),
    "GT": ("Guatemala", {"America/Guatemala": ""}),
    "HN": ("Honduras", {"America/Tegucigalpa": ""}),
    "IE": ("Irlanda", {"Europe/Dublin": ""}),
    "IT": ("Italia", {"Europe/Rome": ""}),
    "MX": ("México", {"America/Mexico_City": "Ciudad de México", "America/Cancun": "Cancún",
                      "America/Hermosillo": "Sonora", "America/Mazatlan": "Mazatlán y La Paz",
                      "America/Tijuana": "Tijuana"}),
    "NI": ("Nicaragua", {"America/Managua": ""}),
    "NL": ("Países Bajos", {"Europe/Amsterdam": ""}),
    "PA": ("Panamá", {"America/Panama": ""}),
    "PY": ("Paraguay", {"America/Asuncion": ""}),
    "PE": ("Perú", {"America/Lima": ""}),
    "PT": ("Portugal", {"Europe/Lisbon": "Continental y Madeira", "Atlantic/Azores": "Azores"}),
    "PR": ("Puerto Rico", {"America/Puerto_Rico": ""}),
    "GB": ("Reino Unido", {"Europe/London": ""}),
    "DO": ("República Dominicana", {"America/Santo_Domingo": ""}),
    "CH": ("Suiza", {"Europe/Zurich": ""}),
    "UY": ("Uruguay", {"America/Montevideo": ""}),
    "VE": ("Venezuela", {"America/Caracas": ""}),
}
_PAIS_DE_ZONA = {zona: codigo for codigo, (_, zonas) in PAISES.items() for zona in zonas}
ZONAS = tuple(_PAIS_DE_ZONA)  # opciones del selector, en orden alfabético de país

# Función que devuelve la zona de la familia activa, o None si no hay sesión. La registra app.py; en scripts y pruebas
# queda en None y se usa la hora del equipo.
_zona_activa: Optional[Callable[[], Optional[str]]] = None


def definir_zona_activa(fn: Optional[Callable[[], Optional[str]]]) -> None:
    global _zona_activa
    _zona_activa = fn


def pais_de_zona(zona: str) -> Optional[str]:
    """Código del país de una zona de `ZONAS`; None si no está en la lista."""
    return _PAIS_DE_ZONA.get(zona)


def etiqueta_zona(zona: str) -> str:
    """«Colombia» o, si el país tiene varias zonas, «México · Cancún»."""
    codigo = _PAIS_DE_ZONA.get(zona)
    if codigo is None:
        return zona
    pais, zonas = PAISES[codigo]
    return f"{pais} · {zonas[zona]}" if zonas[zona] else pais


def ahora(zona: Optional[str] = None) -> datetime:
    """Fecha y hora en `zona` (por defecto, la de la familia activa)."""
    zona = zona or (_zona_activa() if _zona_activa is not None else None)
    return datetime.now(ZoneInfo(zona)).replace(tzinfo=None) if zona else datetime.now()


def hoy() -> date:
    """Fecha de hoy para la familia activa."""
    return ahora().date()


def de_servidor(valor: datetime) -> datetime:
    """Pasa una marca guardada con la hora del servidor a la hora de la familia activa, para mostrarla."""
    zona = _zona_activa() if _zona_activa is not None else None
    return valor.astimezone(ZoneInfo(zona)).replace(tzinfo=None) if zona else valor
