import os
import io
import docx

PLANTILLA_MATRIZ = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "plantillas",
    "Resolucion_Matriz_Huamanga.docx"
)

PLANTILLA_OCROS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "plantillas",
    "OCROS_Cusi_Valle_San_Francisco.docx"
)
if not os.path.exists(PLANTILLA_OCROS):
    PLANTILLA_OCROS = PLANTILLA_MATRIZ

def esta_resaltado(run):
    """Verifica si un fragmento (run) tiene resalte o sombreado (ej. amarillo)."""
    rPr = run._r.get_or_add_rPr()
    hl = rPr.find('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}highlight')
    return hl is not None

def generar_resolucion_bytes(datos):
    """
    Genera el archivo Word (.docx) de la Resolución de Alcaldía en memoria BytesIO
    realizando sustituciones exclusivamente en runs NO resaltados.
    """
    if not os.path.exists(PLANTILLA_MATRIZ):
        raise FileNotFoundError(f"No se encontró la plantilla matriz en: {PLANTILLA_MATRIZ}")

    with open(PLANTILLA_MATRIZ, "rb") as f:
        plantilla_bytes = f.read()

    doc = docx.Document(io.BytesIO(plantilla_bytes))

    cp = datos.get('centro_poblado', '')
    dist = datos.get('distrito', '')
    party = datos.get('agrupacion_politica', '')
    auths = datos.get('autoridades', [])

    if party.lower().startswith(('agrupación', 'agrupacion', 'organización', 'organizacion')):
        frase_partido = f"de la {party}"
    else:
        frase_partido = f"del {party}"

    # P06: VISTO - Sustitución del Centro Poblado y Distrito en runs NO resaltados
    if len(doc.paragraphs) > 6:
        p6 = doc.paragraphs[6]
        if len(p6.runs) > 58:
            if not esta_resaltado(p6.runs[54]): p6.runs[54].text = cp
            if not esta_resaltado(p6.runs[56]): p6.runs[56].text = f"Distrito de {dist}"
            if not esta_resaltado(p6.runs[57]): p6.runs[57].text = ""
            if not esta_resaltado(p6.runs[58]): p6.runs[58].text = " – Huamanga"

    # P21: CONSIDERANDO
    if len(doc.paragraphs) > 21:
        p21 = doc.paragraphs[21]
        if len(p21.runs) > 9:
            if not esta_resaltado(p21.runs[7]): p21.runs[7].text = cp
            if not esta_resaltado(p21.runs[9]): p21.runs[9].text = dist

    # P23: CONSIDERANDO
    if len(doc.paragraphs) > 23:
        p23 = doc.paragraphs[23]
        if len(p23.runs) > 5:
            if not esta_resaltado(p23.runs[3]): p23.runs[3].text = cp
            if not esta_resaltado(p23.runs[5]): p23.runs[5].text = dist

    # P35: ARTÍCULO PRIMERO
    if len(doc.paragraphs) > 35:
        p35 = doc.paragraphs[35]
        if len(p35.runs) > 11:
            if not esta_resaltado(p35.runs[5]): p35.runs[5].text = f"{cp} "
            if not esta_resaltado(p35.runs[7]): p35.runs[7].text = dist
            if not esta_resaltado(p35.runs[11]): p35.runs[11].text = f"o, {frase_partido}"

    # P39 - P44: Lista de Ganadores y sus DNI (Alcalde + 5 Regidores)
    for p_idx in range(39, 45):
        if p_idx < len(doc.paragraphs):
            p = doc.paragraphs[p_idx]
            auth_idx = p_idx - 39
            if auth_idx < len(auths):
                auth = auths[auth_idx]
                nombre = auth.get('nombre', '')
                dni = auth.get('dni', '--')

                if ',' in nombre:
                    partes = nombre.split(',', 1)
                    apellidos = partes[0].strip()
                    nombres = partes[1].strip()
                else:
                    apellidos = nombre
                    nombres = ""

                if p_idx == 39 and len(p.runs) > 9:   # ALCALDE
                    if not esta_resaltado(p.runs[4]): p.runs[4].text = f"{apellidos}, "
                    if not esta_resaltado(p.runs[5]): p.runs[5].text = nombres
                    if not esta_resaltado(p.runs[9]): p.runs[9].text = f"\tDNI {dni}"
                elif p_idx == 40 and len(p.runs) > 6: # PRIMER REGIDOR
                    if not esta_resaltado(p.runs[3]): p.runs[3].text = nombre
                    if not esta_resaltado(p.runs[6]): p.runs[6].text = f"\tDNI {dni}"
                elif p_idx == 41 and len(p.runs) > 9: # SEGUNDO REGIDOR
                    if not esta_resaltado(p.runs[4]): p.runs[4].text = f"{apellidos}, "
                    if not esta_resaltado(p.runs[5]): p.runs[5].text = nombres
                    if not esta_resaltado(p.runs[9]): p.runs[9].text = f"DNI {dni}"
                elif p_idx == 42 and len(p.runs) > 5: # TERCER REGIDOR
                    if not esta_resaltado(p.runs[3]): p.runs[3].text = nombre
                    if not esta_resaltado(p.runs[5]): p.runs[5].text = f"\tDNI {dni}"
                elif p_idx == 43 and len(p.runs) > 8: # CUARTO REGIDOR
                    if not esta_resaltado(p.runs[4]): p.runs[4].text = f"{nombre} "
                    if not esta_resaltado(p.runs[8]): p.runs[8].text = f"DNI {dni}"
                elif p_idx == 44 and len(p.runs) > 8: # QUINTO REGIDOR
                    if not esta_resaltado(p.runs[5]): p.runs[5].text = f"{nombre} "
                    if not esta_resaltado(p.runs[8]): p.runs[8].text = f"\tDNI {dni}"

    # P46: ARTÍCULO SEGUNDO
    if len(doc.paragraphs) > 46:
        p46 = doc.paragraphs[46]
        if len(p46.runs) > 7:
            if not esta_resaltado(p46.runs[5]): p46.runs[5].text = cp
            if not esta_resaltado(p46.runs[7]): p46.runs[7].text = dist

    # P50: ARTÍCULO CUARTO
    if len(doc.paragraphs) > 50:
        p50 = doc.paragraphs[50]
        if len(p50.runs) > 7:
            if not esta_resaltado(p50.runs[5]): p50.runs[5].text = f"{cp} "
            if not esta_resaltado(p50.runs[7]): p50.runs[7].text = dist

    out_io = io.BytesIO()
    doc.save(out_io)
    out_io.seek(0)
    return out_io

def generar_documento_ocros_bytes(datos):
    """
    Genera el archivo Word (.docx) basado en la plantilla 'OCROS - Cusi Valle San Francisco'
    poblando dinámicamente:
      - Tabla 0 (Cuadro 01): Candidatos a Alcalde y Agrupaciones de ese Centro Poblado.
      - Tabla 1 (Cuadro 02): Votación por Agrupación Política, %, Blancos, Nulos, Impugnados y Total.
      - Tabla 2 (Cuadro 03): Nómina de Autoridades Electas (Alcalde + 5 Regidores) con DNI.
      Si no hay datos en alguna celda, se inserta '---'.
    """
    if not os.path.exists(PLANTILLA_OCROS):
        raise FileNotFoundError(f"No se encontró la plantilla OCROS en: {PLANTILLA_OCROS}")

    with open(PLANTILLA_OCROS, "rb") as f:
        doc = docx.Document(io.BytesIO(f.read()))

    cp = datos.get('centro_poblado', '---')
    dist = datos.get('distrito', '---')
    agrupacion_ganadora = datos.get('agrupacion_politica', '---')
    autoridades = datos.get('autoridades', [])
    partidos_info = datos.get('partidos_lista_info', [])

    # TABLA 0 (Cuadro 01: AUTORIDADES / AGRUPACION POLITICA AL QUE PERTENECE)
    if len(doc.tables) > 0:
        t0 = doc.tables[0]
        # Limpiar filas existentes (salvo la cabecera en fila 0)
        while len(t0.rows) > 1:
            t0._tbl.remove(t0.rows[-1]._tr)

        if partidos_info:
            for p_item in partidos_info:
                row_cells = t0.add_row().cells
                row_cells[0].text = str(p_item.get('alcalde') or '---')
                row_cells[1].text = str(p_item.get('nombre') or '---')
        else:
            row_cells = t0.add_row().cells
            row_cells[0].text = '---'
            row_cells[1].text = '---'

    # TABLA 1 (Cuadro 02: AGRUPACIÓN POLÍTICA, VOTOS OBTENIDOS N°, %)
    if len(doc.tables) > 1:
        t1 = doc.tables[1]
        # Limpiar filas de partidos/resultados (dejar solo cabeceras filas 0 y 1)
        while len(t1.rows) > 2:
            t1._tbl.remove(t1.rows[-1]._tr)

        if partidos_info:
            for p_item in partidos_info:
                row_cells = t1.add_row().cells
                row_cells[0].text = str(p_item.get('nombre') or '---')
                v_count = p_item.get('votos', 0)
                row_cells[1].text = str(v_count) if (isinstance(v_count, int) and v_count > 0) else '---'
                pct_val = p_item.get('porcentaje_str', '---')
                row_cells[2].text = str(pct_val)
        else:
            row_cells = t1.add_row().cells
            row_cells[0].text = '---'
            row_cells[1].text = '---'
            row_cells[2].text = '---'

        # Fila Votos Blancos
        r_b = t1.add_row().cells
        r_b[0].text = 'Votos Blancos'
        r_b[1].text = str(datos.get('total_blancos', '---'))
        r_b[2].text = str(datos.get('pct_blancos', '---'))

        # Fila Votos Nulos
        r_n = t1.add_row().cells
        r_n[0].text = 'Votos Nulos'
        r_n[1].text = str(datos.get('total_nulos', '---'))
        r_n[2].text = str(datos.get('pct_nulos', '---'))

        # Fila Votos Impugnados
        r_i = t1.add_row().cells
        r_i[0].text = 'Votos impugnados'
        r_i[1].text = str(datos.get('total_impugnados', '---'))
        r_i[2].text = str(datos.get('pct_impugnados', '---'))

        # Fila TOTAL
        r_tot = t1.add_row().cells
        r_tot[0].text = 'TOTAL'
        tot_val = datos.get('total_votos', '---')
        r_tot[1].text = str(tot_val)
        r_tot[2].text = '100%' if tot_val != '---' else '---'

    # TABLA 2 (Cuadro 03: AUTORIDAD, DNI, AGRUPACIÓN POLÍTICA AL QUE PERTENECE)
    if len(doc.tables) > 2:
        t2 = doc.tables[2]
        # Limpiar filas anteriores excepto cabecera
        while len(t2.rows) > 1:
            t2._tbl.remove(t2.rows[-1]._tr)

        roles_def = [
            'Alcalde',
            '1.- Regidor',
            '2.- Regidor',
            '3.- Regidor',
            '4.- Regidor',
            '5.- Regidor'
        ]

        for idx in range(6):
            row_cells = t2.add_row().cells
            label_role = roles_def[idx]

            if idx < len(autoridades):
                auth = autoridades[idx]
                nom = auth.get('nombre') or '---'
                dni = auth.get('dni') or '---'
                row_cells[0].text = f"{label_role}: {nom}"
                row_cells[1].text = str(dni)
                row_cells[2].text = f"“{agrupacion_ganadora}”" if agrupacion_ganadora != '---' else '---'
            else:
                row_cells[0].text = f"{label_role}: ---"
                row_cells[1].text = '---'
                row_cells[2].text = '---'

    out_io = io.BytesIO()
    doc.save(out_io)
    out_io.seek(0)
    return out_io
