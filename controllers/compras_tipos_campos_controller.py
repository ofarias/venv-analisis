import streamlit as st

from models.compras_tipos_campos_model import (
    generar_clave_campo,
    obtener_campos_tipo_model,
    existe_clave_campo_model,
    crear_campo_tipo_model,
    actualizar_campo_tipo_model,
    eliminar_campo_tipo_model,
    TIPOS_DATO_VALIDOS,
    CATALOGOS_SAE_VALIDOS,
    OPERACIONES_CALCULADO_VALIDAS,
    serializar_formula_calculado,
    parsear_formula_calculado,
)
from models.sae45_model import buscar_producto_sae, buscar_proveedores_sae

TIPOS_DATO = sorted(TIPOS_DATO_VALIDOS)
CATALOGOS_SAE = CATALOGOS_SAE_VALIDOS
OPERACIONES_CALCULADO = OPERACIONES_CALCULADO_VALIDAS


@st.cache_data(ttl=300, show_spinner=False)
def obtener_catalogo_sae_ctrl(catalogo: str) -> list[dict]:
    """Opciones reales de SAE para un campo tipo "Catálogo SAE" —
    `catalogo` es la clave guardada en `opciones` del campo ('proveedores'
    o 'productos')."""
    catalogo = str(catalogo or "").strip().lower()
    if catalogo == "proveedores":
        return buscar_proveedores_sae(st.secrets)
    if catalogo == "productos":
        return buscar_producto_sae(st.secrets)
    return []


def obtener_campos_tipo_ctrl(id_tipo_compra: int, seccion: str | None = None) -> list[dict]:
    return obtener_campos_tipo_model(int(id_tipo_compra), seccion)


def obtener_campos_eligibles_calculado_ctrl(
    id_tipo_compra: int, seccion: str, id_excluir: int | None = None,
) -> list[dict]:
    """Campos numéricos o de fecha de la MISMA sección (cabecera↔cabecera,
    detalle↔detalle) que pueden usarse como operando de un campo
    "calculado" — se excluyen otros campos calculados (no se encadenan,
    para no complicar el cálculo ni permitir ciclos) y, al editar, el
    campo que se está editando."""
    campos = obtener_campos_tipo_model(int(id_tipo_compra), seccion)
    return [
        c for c in campos
        if c["tipo_dato"] in ("numero", "fecha")
        and (id_excluir is None or int(c["id"]) != int(id_excluir))
    ]


def _validar_formula_calculado(
    id_tipo_compra: int, seccion: str, opciones: str, id_excluir: int | None,
) -> str | None:
    """None si la fórmula es válida, si no el mensaje de error."""
    formula = parsear_formula_calculado(opciones)
    if not formula:
        return "elige los dos campos y la operación para el campo calculado."
    clave_a, operacion, clave_b = formula
    if clave_a == clave_b:
        return "el campo calculado necesita dos campos distintos."

    elegibles = {c["clave_campo"]: c for c in obtener_campos_eligibles_calculado_ctrl(id_tipo_compra, seccion, id_excluir)}
    campo_a = elegibles.get(clave_a)
    campo_b = elegibles.get(clave_b)
    if not campo_a or not campo_b:
        return "los campos elegidos ya no existen o no son válidos (debe ser número o fecha, de la misma sección)."
    if campo_a["tipo_dato"] != campo_b["tipo_dato"]:
        return "los dos campos deben ser del mismo tipo (ambos número, o ambos fecha)."
    if campo_a["tipo_dato"] == "fecha" and operacion != "-":
        return "con fechas solo se puede restar (A menos B, resultado en días)."
    return None


def crear_campo_tipo_ctrl(
    *, id_tipo_compra: int, seccion: str, nombre_campo: str, tipo_dato: str,
    opciones: str = "", requerido: bool = False, orden: int = 0,
) -> tuple[bool, str]:
    nombre_campo = (nombre_campo or "").strip()
    if not nombre_campo:
        return False, "debes capturar el nombre del campo."
    if seccion not in ("cabecera", "detalle"):
        return False, "sección inválida."
    if tipo_dato not in TIPOS_DATO_VALIDOS:
        return False, "tipo de dato inválido."
    if tipo_dato == "seleccion" and not (opciones or "").strip():
        return False, "captura al menos una opción (una por línea) para un campo de selección."
    if tipo_dato == "catalogo_sae" and (opciones or "").strip() not in CATALOGOS_SAE_VALIDOS:
        return False, "elige qué catálogo de SAE alimenta este campo (proveedores o productos)."
    if tipo_dato == "calculado":
        error = _validar_formula_calculado(id_tipo_compra, seccion, opciones, id_excluir=None)
        if error:
            return False, error

    clave_campo = generar_clave_campo(nombre_campo)
    if existe_clave_campo_model(id_tipo_compra, clave_campo):
        return False, "ya existe un campo con un nombre muy similar en este tipo de compra."

    id_campo = crear_campo_tipo_model(
        id_tipo_compra=id_tipo_compra, seccion=seccion, nombre_campo=nombre_campo,
        clave_campo=clave_campo, tipo_dato=tipo_dato,
        opciones=(opciones or "").strip() or None, requerido=1 if requerido else 0, orden=orden,
    )
    return (True, "campo creado correctamente.") if id_campo else (False, "no se pudo crear el campo.")


def actualizar_campo_tipo_ctrl(
    *, id: int, id_tipo_compra: int, seccion: str, nombre_campo: str, tipo_dato: str,
    opciones: str = "", requerido: bool = False, orden: int = 0, activo: bool = True,
) -> tuple[bool, str]:
    nombre_campo = (nombre_campo or "").strip()
    if not nombre_campo:
        return False, "debes capturar el nombre del campo."
    if tipo_dato not in TIPOS_DATO_VALIDOS:
        return False, "tipo de dato inválido."
    if tipo_dato == "seleccion" and not (opciones or "").strip():
        return False, "captura al menos una opción (una por línea) para un campo de selección."
    if tipo_dato == "catalogo_sae" and (opciones or "").strip() not in CATALOGOS_SAE_VALIDOS:
        return False, "elige qué catálogo de SAE alimenta este campo (proveedores o productos)."
    if tipo_dato == "calculado":
        error = _validar_formula_calculado(id_tipo_compra, seccion, opciones, id_excluir=id)
        if error:
            return False, error

    ok = actualizar_campo_tipo_model(
        id=id, nombre_campo=nombre_campo, tipo_dato=tipo_dato,
        opciones=(opciones or "").strip() or None, requerido=1 if requerido else 0,
        orden=orden, activo=1 if activo else 0,
    )
    return (True, "campo actualizado correctamente.") if ok else (False, "no se pudo actualizar el campo.")


def eliminar_campo_tipo_ctrl(id: int) -> tuple[bool, str]:
    ok = eliminar_campo_tipo_model(id)
    return (True, "campo eliminado correctamente.") if ok else (False, "no se pudo eliminar el campo.")


def serializar_formula_calculado_ctrl(clave_a: str, operacion: str, clave_b: str) -> str:
    return serializar_formula_calculado(clave_a, operacion, clave_b)


def parsear_formula_calculado_ctrl(opciones: str | None) -> tuple[str, str, str] | None:
    return parsear_formula_calculado(opciones)


def formatear_formula_calculado_ctrl(campo: dict, nombre_por_clave: dict[str, str]) -> str:
    """Texto legible de la fórmula de un campo calculado, para mostrar en
    la tabla/listado — ej. "Cantidad × Precio unitario"."""
    formula = parsear_formula_calculado(campo.get("opciones"))
    if not formula:
        return "(fórmula inválida)"
    clave_a, operacion, clave_b = formula
    simbolo = {"+": "+", "-": "−", "*": "×", "/": "÷"}.get(operacion, operacion)
    nombre_a = nombre_por_clave.get(clave_a, clave_a)
    nombre_b = nombre_por_clave.get(clave_b, clave_b)
    return f"{nombre_a} {simbolo} {nombre_b}"
