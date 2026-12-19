"""Reglas de matrícula, deterministas. El modelo no decide la edad: lo hace este módulo.

Vigentes al 19-dic-2026 según Dirección. Lo que cambia en enero de 2027 está marcado.
Supuesto NO confirmado: entrevista de 18 a 23 años hasta el 31-dic-2026.
"""
from datetime import date
from typing import Optional

JAN_2027 = date(2027, 1, 1)
FICHA_URL = "https://forms.gle/pbM2NTxYdkVrCDUC9"


def enrollable(edad: Optional[int], cumple17_en_2027: Optional[bool]) -> str:
    """yes | conditional | no | unknown"""
    if edad is None:
        return "unknown"
    if edad >= 17:
        return "yes"
    if edad == 16:
        if cumple17_en_2027 is True:
            return "conditional"
        if cumple17_en_2027 is False:
            return "no"
        return "unknown"
    return "no"


def interview_applies(edad: Optional[int], today: date) -> Optional[bool]:
    """¿Corresponde coordinar entrevista? Menores de 18: siempre, en línea con apoderado.
    18 a 23: solo hasta el 31-dic-2026 (supuesto). 24 o más: no."""
    if edad is None:
        return None
    if edad < 18:
        return True
    if edad < 24:
        return today < JAN_2027
    return False


def ficha_allowed(edad: Optional[int], cumple17_en_2027: Optional[bool], today: date) -> bool:
    """Ficha de adultos: hasta 31-dic-2026 desde los 24; desde enero de 2027 desde los 18. Nunca a menores."""
    if edad is None or edad < 18:
        return False
    if enrollable(edad, cumple17_en_2027) == "no":
        return False
    return edad >= 24 or today >= JAN_2027
