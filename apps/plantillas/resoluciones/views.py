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
from apps.actas.models import VotoPartidoMesa
from apps.mesas.models import MesaElectoral
from apps.elecciones.views import log_audit
from .generator import generar_resolucion_bytes, generar_documento_ocros_bytes

def obtener_datos_resolucion_centro(consolidado):
    centro = consolidado.centro_poblado
    proceso = consolidado.proceso
    distrito = centro.distrito

    # 1. Obtener todas las mesas de este centro poblado y procesar votación
    mesas_cp = list(MesaElectoral.objects.filter(centro_poblado=centro, proceso=proceso).select_related('acta'))

    total_validos = sum(m.acta.votos_validos for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_blancos = sum(m.acta.votos_blancos for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_nulos = sum(m.acta.votos_nulos for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_impugnados = sum(m.acta.votos_impugnados for m in mesas_cp if hasattr(m, 'acta') and m.acta)
    total_votos = total_validos + total_blancos + total_nulos + total_impugnados

    # 2. Obtener todos los partidos políticos de este centro poblado
    partidos_list = list(PartidoPolitico.objects.filter(
        Q(proceso=proceso, centro_poblado=centro) |
        Q(integrantes__proceso=proceso, integrantes__centro_poblado=centro)
    ).distinct().order_by('id'))

    partidos_lista_info = []
    top_partido = None
    top_votos = -1

    for p in partidos_list:
        v_p = VotoPartidoMesa.objects.filter(
            acta__mesa__centro_poblado=centro,
            acta__mesa__proceso=proceso,
            partido=p
        ).aggregate(total=Sum('votos'))['total'] or 0

        if v_p > top_votos:
            top_votos = v_p
            top_partido = p

        alcalde_cand = IntegranteLista.objects.filter(
            partido=p, proceso=proceso, centro_poblado=centro
        ).filter(Q(cargo__icontains='alcalde') | Q(id__in=IntegranteLista.objects.filter(partido=p).order_by('id')[:1])).first()

        alcalde_nombre = alcalde_cand.nombres_apellidos if (alcalde_cand and alcalde_cand.nombres_apellidos) else '---'

        pct = (v_p / total_votos * 100) if total_votos > 0 else 0

        partidos_lista_info.append({
            'partido': p,
            'nombre': p.nombre,
            'alcalde': alcalde_nombre,
            'votos': v_p,
            'porcentaje': round(pct, 2),
            'porcentaje_str': f"{round(pct, 2):.2f}" if v_p > 0 else "---"
        })

    ganador = consolidado.lista_ganadora
    if not ganador:
        ganador = top_partido if (top_partido and top_votos > 0) else (partidos_list[0] if partidos_list else None)

    agrupacion_nombre = ganador.nombre if ganador else "ORGANIZACIÓN POLÍTICA ELECTA"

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
        integrantes = list(IntegranteLista.objects.filter(
            partido=ganador,
            proceso=proceso,
            centro_poblado=centro
        ).order_by('id'))

        for idx in range(6):
            if idx < len(integrantes):
                i = integrantes[idx]
                autoridades.append({
                    'rol_raw': i.cargo or roles_def[idx],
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
    consolidado = get_object_or_404(ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora'), pk=consolidado_id)
    datos = obtener_datos_resolucion_centro(consolidado)

    return JsonResponse({
        'status': 'success',
        'centro_poblado': datos['centro_poblado'],
        'distrito': datos['distrito'],
        'agrupacion_politica': datos['agrupacion_politica'],
        'autoridades': datos['autoridades'],
        'total_autoridades': len(datos['autoridades'])
    })

def resolucion_preview(request, consolidado_id):
    """Muestra la vista previa visual del documento de Resolución de Alcaldía en una ventana temporal."""
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=consolidado_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)

    return render(request, 'dashboard/resolucion_preview.html', {
        'consolidado': consolidado,
        'datos': datos,
        'centro': consolidado.centro_poblado,
        'distrito': consolidado.centro_poblado.distrito,
        'proceso': consolidado.proceso,
        'autoridades': datos['autoridades'],
    })

def descargar_resolucion_docx(request, consolidado_id):
    """
    Genera la Resolución de Alcaldía con los datos almacenados en la BD,
    la guarda directamente en Cloudflare R2 / Storage (removiendo versiones anteriores)
    en la ruta estructurada:
      documento/<PROVINCIA>/<DISTRITO>/<CENTRO_POBLADO>/resolucion/resolucion_<distrito>_<centroPoblado>_<ganador>.docx
    y descarga el archivo directamente al usuario.
    """
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=consolidado_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)

    centro = consolidado.centro_poblado
    distrito = centro.distrito
    provincia = distrito.provincia if distrito else None

    prov_slug = slugify(provincia.nombre).replace('-', '_').upper() if provincia else 'HUAMANGA'
    dist_slug = slugify(distrito.nombre).replace('-', '_').lower() if distrito else 'distrito'
    centro_slug = slugify(centro.nombre).replace('-', '_').lower()
    ganador_slug = slugify(datos['agrupacion_politica']).replace('-', '_').lower() if datos['agrupacion_politica'] else 'ganador'

    filename = f"resolucion_{dist_slug}_{centro_slug}_{ganador_slug}.docx"
    r2_storage_path = f"documento/{prov_slug}/{dist_slug.upper()}/{centro_slug.upper()}/resolucion/{filename}"

    try:
        doc_io = generar_resolucion_bytes(datos)
        doc_bytes = doc_io.getvalue()

        # Si ya existe una versión anterior en Cloudflare R2 / Storage, se elimina para sobreescribirla
        if default_storage.exists(r2_storage_path):
            try:
                default_storage.delete(r2_storage_path)
            except Exception as del_err:
                print("Aviso al eliminar resolución anterior en R2:", del_err)

        # Guardar archivo actualizado directamente en Cloudflare R2 / Storage
        default_storage.save(r2_storage_path, ContentFile(doc_bytes))

        log_audit(
            request, 'CREACION', 'ResolucionAlcaldia', consolidado.id,
            f"Generación y descarga de Resolución de Alcaldía Word (.docx) para centro poblado {centro.nombre} ({distrito.nombre}). Archivo guardado."
        )

        # Descarga directa del archivo al usuario
        response = HttpResponse(
            doc_bytes,
            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    except Exception as e:
        return HttpResponse(f"Error al generar y guardar la resolución en Cloudflare R2: {str(e)}", status=500)

def descargar_documento_ocros_docx(request, consolidado_id):
    """
    Genera el Reporte Consolidado Modelo OCROS en Word (.docx),
    lo guarda directamente en Cloudflare R2 / Storage en la ruta:
      documento/<PROVINCIA>/<DISTRITO>/<CENTRO_POBLADO>/resolucion/reporte_ocros_<distrito>_<centroPoblado>.docx
    y descarga el archivo con el nombre:
      "Modelo Matriz Oficial - Centro Poblado de <CENTRO_POBLADO> Distrito de <DISTRITO>.docx"
    """
    consolidado = get_object_or_404(
        ConsolidadoCentroPoblado.objects.select_related(
            'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'proceso', 'lista_ganadora'
        ),
        pk=consolidado_id
    )
    datos = obtener_datos_resolucion_centro(consolidado)

    centro = consolidado.centro_poblado
    distrito = centro.distrito
    provincia = distrito.provincia if distrito else None

    prov_slug = slugify(provincia.nombre).replace('-', '_').upper() if provincia else 'HUAMANGA'
    dist_slug = slugify(distrito.nombre).replace('-', '_').lower() if distrito else 'distrito'
    centro_slug = slugify(centro.nombre).replace('-', '_').lower()

    filename = f"Modelo Matriz Oficial - Centro Poblado de {datos['centro_poblado']} Distrito de {datos['distrito']}.docx"
    r2_storage_path = f"documento/{prov_slug}/{dist_slug.upper()}/{centro_slug.upper()}/resolucion/reporte_ocros_{dist_slug}_{centro_slug}.docx"

    try:
        doc_io = generar_documento_ocros_bytes(datos)
        doc_bytes = doc_io.getvalue()

        # Si ya existe una versión anterior en Cloudflare R2 / Storage, se elimina para sobreescribirla
        if default_storage.exists(r2_storage_path):
            try:
                default_storage.delete(r2_storage_path)
            except Exception as del_err:
                print("Aviso al eliminar reporte OCROS anterior en R2:", del_err)

        # Guardar en Cloudflare R2 / Storage
        default_storage.save(r2_storage_path, ContentFile(doc_bytes))

        log_audit(
            request, 'CREACION', 'ReporteOCROS', consolidado.id,
            f"Generación y descarga de Reporte Consolidado Modelo OCROS Word (.docx) para centro poblado {centro.nombre} ({distrito.nombre}). Archivo guardado."
        )

        # Descarga directa del archivo al usuario
        response = HttpResponse(
            doc_bytes,
            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    except Exception as e:
        return HttpResponse(f"Error al generar y guardar el reporte OCROS en Cloudflare R2: {str(e)}", status=500)
