import os
import re
from django.conf import settings
from django.utils.text import slugify
from django.shortcuts import get_object_or_404, render
from django.http import HttpResponse, JsonResponse
from django.db.models import Q, Sum
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from apps.resultados.models import ConsolidadoCentroPoblado
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista
from apps.actas.models import VotacionPartido
from apps.mesas.models import MesaElectoral
from apps.elecciones.models import NombreProceso
from apps.elecciones.views import log_audit
from .generator import generar_resolucion_bytes, generar_documento_ocros_bytes

def obtener_datos_resolucion_centro(consolidado):
    centro = consolidado.centro_poblado
    proceso_electoral = consolidado.proceso
    proceso = proceso_electoral.proceso_centro_poblado.nombre_proceso if (proceso_electoral and proceso_electoral.proceso_centro_poblado) else NombreProceso.objects.first()
    distrito = centro.distrito

    # 1. Obtener todas las mesas de este centro poblado y procesar votación
    mesas_cp = list(centro.mesas.all().filter(votaciones__proceso_electoral=proceso_electoral))

    total_validos = sum(m.acta.votos_validos for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_blancos = sum(m.acta.votos_blancos for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_nulos = sum(m.acta.votos_nulos for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_impugnados = sum(m.acta.votos_impugnados for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_votos = total_validos + total_blancos + total_nulos + total_impugnados

    # 2. Obtener todos los partidos políticos de este centro poblado
    partidos_list = list(PartidoPolitico.objects.filter(
        Q(proceso=proceso, centro_poblado=centro) |
        Q(centro_poblado=centro)
    ).distinct().order_by('id'))

    partidos_lista_info = []
    top_partido = None
    top_votos = -1

    for p in partidos_list:
        v_p = VotacionPartido.objects.filter(
            mesa__votaciones__proceso_electoral=proceso_electoral,
            partidos_politicos=p
        ).aggregate(total=Sum('cantidad'))['total'] or 0

        if v_p > top_votos:
            top_votos = v_p
            top_partido = p

        alcalde_cand = p.integrantes.filter(tipo_cargo__cargo__icontains='alcalde').first() or p.integrantes.first()
        alcalde_nombre = alcalde_cand.nombres_apellidos if (alcalde_cand and alcalde_cand.nombres_apellidos) else '---'

        pct = (v_p / total_votos * 100) if total_votos > 0 else 0

        partidos_lista_info.append({
            'partido': p,
            'nombre': p.nombre or p.partido_politico,
            'alcalde': alcalde_nombre,
            'votos': v_p,
            'porcentaje': round(pct, 2),
            'porcentaje_str': f"{round(pct, 2):.2f}" if v_p > 0 else "---"
        })

    ganador = consolidado.lista_ganadora
    if not ganador:
        ganador = top_partido if (top_partido and top_votos > 0) else (partidos_list[0] if partidos_list else None)

    agrupacion_nombre = ganador.nombre or ganador.partido_politico if ganador else "ORGANIZACIÓN POLÍTICA ELECTA"

    roles_def = [
        'ALCALDE',
        'PRIMER REGIDOR',
        'SEGUNDO REGIDOR',
        'TERCER REGIDOR',
        'CUARTO REGIDOR',
        'QUINTO REGIDOR'
    ]

    autoridades = []
    if ganador:
        integrantes = list(ganador.integrantes.all())

        for idx in range(6):
            if idx < len(integrantes):
                i = integrantes[idx]
                autoridades.append({
                    'rol_raw': i.tipo_cargo.cargo if i.tipo_cargo else roles_def[idx],
                    'nombre': i.nombres_apellidos or '---',
                    'dni': i.dni or '---',
                    'partido': agrupacion_nombre
                })
            else:
                autoridades.append({
                    'rol_raw': roles_def[idx],
                    'nombre': '---',
                    'dni': '---',
                    'partido': agrupacion_nombre
                })

    if not autoridades:
        autoridades = [
            {'rol_raw': 'ALCALDE', 'nombre': '---', 'dni': '---', 'partido': agrupacion_nombre},
            {'rol_raw': 'PRIMER REGIDOR', 'nombre': '---', 'dni': '---', 'partido': agrupacion_nombre},
            {'rol_raw': 'SEGUNDO REGIDOR', 'nombre': '---', 'dni': '---', 'partido': agrupacion_nombre},
            {'rol_raw': 'TERCER REGIDOR', 'nombre': '---', 'dni': '---', 'partido': agrupacion_nombre},
            {'rol_raw': 'CUARTO REGIDOR', 'nombre': '---', 'dni': '---', 'partido': agrupacion_nombre},
            {'rol_raw': 'QUINTO REGIDOR', 'nombre': '---', 'dni': '---', 'partido': agrupacion_nombre},
        ]

    pct_blancos = f"{round((total_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "---"
    pct_nulos = f"{round((total_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "---"
    pct_impugnados = f"{round((total_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "---"

    return {
        'centro_poblado': centro.nombre,
        'distrito': distrito.nombre if distrito else 'Huamanga',
        'agrupacion_politica': agrupacion_nombre,
        'autoridades': autoridades,
        'partidos_lista_info': partidos_lista_info,
        'total_votos': total_votos if total_votos > 0 else "---",
        'total_blancos': total_blancos if total_blancos > 0 else "---",
        'pct_blancos': pct_blancos,
        'total_nulos': total_nulos if total_nulos > 0 else "---",
        'pct_nulos': pct_nulos,
        'total_impugnados': total_impugnados if total_impugnados > 0 else "---",
        'pct_impugnados': pct_impugnados,
    }

def generar_resolucion_modal_data(request, consolidado_id):
    """Retorna los datos estructurados en JSON si fuera necesario consultar la información del centro."""
    pass

def descargar_resolucion_docx(request, consolidado_id=None, pk=None):
    target_id = consolidado_id if consolidado_id is not None else pk
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=target_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)
    docx_bytes = generar_resolucion_bytes(datos)

    prov_s = slugify(consolidado.centro_poblado.distrito.provincia.nombre).replace('-', '_').upper() if (consolidado.centro_poblado.distrito and consolidado.centro_poblado.distrito.provincia) else 'PROVINCIA'
    dist_s = slugify(consolidado.centro_poblado.distrito.nombre).replace('-', '_').upper() if consolidado.centro_poblado.distrito else 'DISTRITO'
    centro_s = slugify(consolidado.centro_poblado.nombre).replace('-', '_').upper()

    filename = f"Resolucion_Alcaldia_{dist_s}_{centro_s}.docx"
    response = HttpResponse(docx_bytes, content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response

def descargar_matriz_docx(request, consolidado_id=None, pk=None):
    target_id = consolidado_id if consolidado_id is not None else pk
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=target_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)
    docx_bytes = generar_documento_ocros_bytes(datos)

    prov_s = slugify(consolidado.centro_poblado.distrito.provincia.nombre).replace('-', '_').upper() if (consolidado.centro_poblado.distrito and consolidado.centro_poblado.distrito.provincia) else 'PROVINCIA'
    dist_s = slugify(consolidado.centro_poblado.distrito.nombre).replace('-', '_').upper() if consolidado.centro_poblado.distrito else 'DISTRITO'
    centro_s = slugify(consolidado.centro_poblado.nombre).replace('-', '_').upper()

    filename = f"Modelo Matriz Oficial - Centro Poblado de {consolidado.centro_poblado.nombre} Distrito de {consolidado.centro_poblado.distrito.nombre if consolidado.centro_poblado.distrito else 'Distrito'}.docx"
    response = HttpResponse(docx_bytes, content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response

def resolucion_preview(request, consolidado_id):
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=consolidado_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)
    return render(request, 'plantillas/resolucion_preview.html', {'datos': datos, 'consolidado': consolidado})

def generar_resolucion_modal_data(request, consolidado_id):
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=consolidado_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)
    return JsonResponse({'status': 'success', 'data': datos})

descargar_documento_ocros_docx = descargar_matriz_docx
