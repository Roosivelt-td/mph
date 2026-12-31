import json
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.http import Http404
from django.urls import reverse
from django.db.models import Q
from django.contrib import messages

from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral
from apps.territorio.models import Provincia, Distrito, CentroPoblado
from apps.mesas.models import Mesa
from apps.partidos.models import PartidoPolitico

from .utils import log_audit
from .territorio import resolve_proceso, resolve_distrito

def procesos_list(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            municipalidad_provincial_id = request.POST.get('municipalidad_provincial_id')
            fecha_eleccion = request.POST.get('fecha_eleccion')

            if nombre and municipalidad_provincial_id and fecha_eleccion:
                provincia = Provincia.objects.get(pk=int(municipalidad_provincial_id))
                proceso = NombreProceso.objects.create(
                    nombre=nombre.strip(),
                    fecha=fecha_eleccion,
                    provincia=provincia
                )
                log_audit(request, 'CREACION', 'NombreProceso', proceso.id, f"Registro del proceso electoral: {nombre}")
                messages.success(request, 'Proceso electoral registrado correctamente.')
            else:
                messages.error(request, 'Complete todos los campos obligatorios del proceso electoral.')
        except Exception as e:
            messages.error(request, f'Error al registrar el proceso electoral: {str(e)}')
        return redirect('procesos_list')

    query = request.GET.get('q', '')
    sort_by = request.GET.get('sort', '-fecha')

    procesos = NombreProceso.objects.select_related('provincia').all()
    if query:
        procesos = procesos.filter(nombre__icontains=query) | procesos.filter(provincia__nombre__icontains=query)

    if sort_by in ['nombre', '-nombre', 'fecha', '-fecha']:
        procesos = procesos.order_by(sort_by)
    else:
        procesos = procesos.order_by('-fecha')

    paginator = Paginator(procesos, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    provincias = Provincia.objects.all()
    return render(request, 'dashboard/procesos.html', {
        'page_obj': page_obj,
        'provincias': provincias,
        'query': query,
        'sort': sort_by
    })

def proceso_detail(request, pk):
    if str(pk).isdigit():
        proceso_obj = NombreProceso.objects.filter(pk=int(pk)).first()
        if proceso_obj:
            return redirect('proceso_detail', pk=proceso_obj.slug_nombre)
        raise Http404("Proceso no encontrado")

    proceso = resolve_proceso(pk)
    if not proceso:
        raise Http404("Proceso no encontrado")
    distritos_participantes = Distrito.objects.filter(centros_poblados__procesos_centros__nombre_proceso=proceso).distinct().prefetch_related('centros_poblados')
    distritos_participantes_ids = list(distritos_participantes.values_list('id', flat=True))
    distritos_disponibles = Distrito.objects.filter(provincia=proceso.provincia)
    return render(request, 'dashboard/proceso_detail.html', {
        'proceso': proceso,
        'distritos': distritos_participantes,
        'distritos_participantes_ids': distritos_participantes_ids,
        'distritos_disponibles': distritos_disponibles
    })

def proceso_distritos_assign(request, pk):
    if str(pk).isdigit():
        proceso_obj = NombreProceso.objects.filter(pk=int(pk)).first()
        if proceso_obj:
            return redirect('proceso_distritos_assign', pk=proceso_obj.slug_nombre)
        raise Http404("Proceso no encontrado")

    proceso = resolve_proceso(pk)
    if not proceso:
        raise Http404("Proceso no encontrado")
    if request.method == 'POST':
        distritos_ids = request.POST.getlist('distritos_ids')
        distrito_ids_int = [int(d_id) for d_id in distritos_ids if str(d_id).isdigit()]

        for d_id in distrito_ids_int:
            if not CentroPoblado.objects.filter(distrito_id=d_id).exists():
                d = Distrito.objects.filter(pk=d_id).first()
                if d:
                    CentroPoblado.objects.create(distrito=d, nombre=d.nombre)

        centros_en_distritos = CentroPoblado.objects.filter(distrito_id__in=distrito_ids_int)
        existing_cp_ids = set(ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso).values_list('centro_poblado_id', flat=True))
        target_cp_ids = set(centros_en_distritos.values_list('id', flat=True))

        to_create = target_cp_ids - existing_cp_ids
        to_delete = existing_cp_ids - target_cp_ids

        if to_create:
            cp_objs = CentroPoblado.objects.filter(id__in=to_create)
            bulk_objs = [
                ProcesoCentroPoblado(
                    nombre_proceso=proceso,
                    centro_poblado=cp,
                    nombre=proceso.nombre,
                    fecha=proceso.fecha,
                    cantidad_padron=0
                )
                for cp in cp_objs
            ]
            ProcesoCentroPoblado.objects.bulk_create(bulk_objs)

        if to_delete:
            ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado_id__in=to_delete).delete()

        log_audit(request, 'MODIFICACION', 'NombreProceso', proceso.id, f"Actualización de distritos participantes en proceso: {proceso.nombre}")
        messages.success(request, 'Distritos participantes actualizados correctamente.')
    return redirect('proceso_detail', pk=proceso.slug_nombre)

def distrito_centros_list(request, proceso_pk, distrito_pk):
    if str(proceso_pk).isdigit():
        proceso_obj = NombreProceso.objects.filter(pk=int(proceso_pk)).first()
        if proceso_obj:
            return redirect('distrito_centros_list', proceso_pk=proceso_obj.slug_nombre, distrito_pk=distrito_pk)
        raise Http404("Proceso no encontrado")

    proceso = resolve_proceso(proceso_pk)
    if not proceso:
        raise Http404("Proceso no encontrado")

    distrito = resolve_distrito(distrito_pk)
    if not distrito:
        distrito = get_object_or_404(Distrito, pk=distrito_pk) if str(distrito_pk).isdigit() else get_object_or_404(Distrito, nombre__icontains=str(distrito_pk).replace('_', ' '))

    centros_disponibles = CentroPoblado.objects.filter(distrito=distrito)
    centros_habilitados_ids = list(ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado__distrito=distrito).values_list('centro_poblado_id', flat=True))
    centros_habilitados = CentroPoblado.objects.filter(id__in=centros_habilitados_ids)

    query = request.GET.get('q', '')
    if query:
        centros_habilitados = centros_habilitados.filter(nombre__icontains=query) | centros_habilitados.filter(ubigeo__icontains=query)

    paginator = Paginator(centros_habilitados, 9)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    for cp in page_obj:
        proc_cp = ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado=cp).first()
        pe_obj = ProcesoElectoral.objects.filter(proceso_centro_poblado=proc_cp).first() if proc_cp else None

        mesas_qs = Mesa.objects.filter(
            votaciones__proceso_electoral=pe_obj
        ).distinct().prefetch_related('votaciones__documento_acta_individual', 'votaciones_partidos') if pe_obj else Mesa.objects.none()

        total_electores = 0
        total_validos = 0
        total_blancos = 0
        total_nulos = 0
        total_impugnados = 0
        mesas_data_list = []

        for m in mesas_qs:
            votacion = m.votaciones.filter(proceso_electoral=pe_obj).first() if pe_obj else m.votaciones.first()
            habiles = votacion.cantidad_votantes if votacion else 300
            v_bla = votacion.voto_blanco if votacion else 0
            v_nul = votacion.voto_nulo if votacion else 0
            v_imp = votacion.voto_impugnado if votacion else 0

            votos_partidos_dict = {}
            v_val = 0
            for vp in m.votaciones_partidos.all():
                votos_partidos_dict[str(vp.partidos_politicos_id)] = vp.cantidad
                v_val += vp.cantidad

            total_v_mesa = v_val + v_bla + v_nul + v_imp
            pct_mesa = round((total_v_mesa / habiles * 100), 2) if habiles > 0 else 0.0

            total_electores += habiles
            total_validos += v_val
            total_blancos += v_bla
            total_nulos += v_nul
            total_impugnados += v_imp

            acta_ind = votacion.documento_acta_individual if votacion else None
            acta_url = acta_ind.archivo.url if (acta_ind and acta_ind.archivo) else ''

            mesas_data_list.append({
                'id': str(m.id),
                'numero_mesa': str(m.num_mesa),
                'electores_habiles': habiles,
                'electores': habiles,
                'votos_validos': v_val,
                'votos_blancos': v_bla,
                'votos_nulos': v_nul,
                'votos_impugnados': v_imp,
                'total_votos': total_v_mesa,
                'votos': total_v_mesa,
                'pct_votaron': f"{pct_mesa:.2f}",
                'acta_pdf': acta_url,
                'acta_pdf_url': acta_url,
                'votos_partidos': votos_partidos_dict
            })

        total_votos = total_validos + total_blancos + total_nulos + total_impugnados
        pct_part = round((total_votos / total_electores * 100), 2) if total_electores > 0 else 0.0

        partidos_qs = PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=cp) |
            Q(centro_poblado__isnull=True, proceso=proceso)
        ).distinct().order_by('orden', 'id')

        partidos_resultados_list = []
        votos_por_partido = {}
        for m_d in mesas_data_list:
            for pid, v_cnt in m_d['votos_partidos'].items():
                votos_por_partido[pid] = votos_por_partido.get(pid, 0) + v_cnt

        for p in partidos_qs:
            v_p = votos_por_partido.get(str(p.id), 0)
            pct_p = round((v_p / total_votos * 100), 2) if total_votos > 0 else 0.0
            integrantes = list(p.integrantes.all())
            alcalde_obj = next((i for i in integrantes if i.tipo_cargo and 'Alcalde' in i.tipo_cargo.cargo), integrantes[0] if integrantes else None)

            partidos_resultados_list.append({
                'nombre': p.nombre,
                'siglas': p.siglas or '',
                'logo': p.logo.url if p.logo else '',
                'votos': v_p,
                'porcentaje': f"{pct_p:.2f}",
                'porcentaje_str': f"{pct_p:.2f}",
                'alcalde': alcalde_obj.nombre if alcalde_obj else 'Por definir'
            })

        ganador_res = max(partidos_resultados_list, key=lambda x: x['votos']) if partidos_resultados_list and any(x['votos'] > 0 for x in partidos_resultados_list) else None
        max_votos = max((res['votos'] for res in partidos_resultados_list), default=0)
        for res in partidos_resultados_list:
            rel = (res['votos'] / max_votos * 100) if max_votos > 0 else 0.0
            res['porcentaje_relativo'] = f"{rel:.2f}"
        partidos_resultados_list = sorted(partidos_resultados_list, key=lambda x: x['votos'], reverse=True)

        cp.calc_total_votos = total_votos
        cp.calc_pct_participacion = f"{pct_part:.2f}"
        cp.mesas_count = len(mesas_data_list)
        cp.calc_electores = total_electores
        cp.partidos_count = partidos_qs.count()
        cp.calc_ganador = ganador_res

        padron_doc = proc_cp.documentos if proc_cp else None
        padron_url = padron_doc.archivo.url if (padron_doc and padron_doc.archivo) else ''
        acta_gen_doc = cp.documento_acta_completa if hasattr(cp, 'documento_acta_completa') else None
        acta_gen_url = acta_gen_doc.archivo.url if (acta_gen_doc and acta_gen_doc.archivo) else ''

        if cp.bloqueado:
            cp.estado_label = 'Finalizado'
            cp.estado_badge_class = 'bg-emerald-100 text-emerald-800 border-emerald-300 font-bold'
            cp.estado_text = 'terminada'
        elif cp.mesas_count > 0 or cp.partidos_count > 0:
            cp.estado_label = 'En proceso'
            cp.estado_badge_class = 'bg-blue-100 text-blue-800 border-blue-200 font-semibold'
            cp.estado_text = 'en proceso'
        else:
            cp.estado_label = 'Habilitada'
            cp.estado_badge_class = 'bg-gray-100 text-gray-700 border-gray-200 font-medium'
            cp.estado_text = 'habilitada'

        try:
            detail_url = reverse('proceso_distrito_centro_detail', args=[proceso.slug_nombre, distrito.slug_nombre, cp.slug_nombre])
        except Exception:
            detail_url = '#'

        cp_modal_data = {
            'id': str(cp.id),
            'nombre': cp.nombre,
            'distrito': distrito.nombre,
            'ubigeo': cp.ubigeo or '--',
            'electores': total_electores,
            'total_votos': total_votos,
            'validos': total_validos,
            'blancos': total_blancos,
            'nulos': total_nulos,
            'impugnados': total_impugnados,
            'pct_participacion': f"{pct_part:.2f}",
            'acta_pdf': acta_gen_url,
            'padron_pdf': padron_url,
            'consolidado_pdf': '#',
            'bloqueado': bool(cp.bloqueado),
            'detail_url': detail_url,
            'partidos': partidos_resultados_list,
            'mesas': mesas_data_list
        }
        cp.cp_data_json = json.dumps(cp_modal_data)

    return render(request, 'dashboard/distrito_centros.html', {
        'proceso': proceso,
        'distrito': distrito,
        'centros_disponibles': centros_disponibles,
        'page_obj': page_obj,
        'centros_habilitados': page_obj,
        'centros_habilitados_ids': centros_habilitados_ids,
        'query': query
    })

def proceso_centros_assign(request, proceso_pk, distrito_pk):
    if str(proceso_pk).isdigit():
        proceso_obj = NombreProceso.objects.filter(pk=int(proceso_pk)).first()
        if proceso_obj:
            return redirect('proceso_centros_assign', proceso_pk=proceso_obj.slug_nombre, distrito_pk=distrito_pk)
        raise Http404("Proceso no encontrado")

    proceso = resolve_proceso(proceso_pk)
    if not proceso:
        raise Http404("Proceso no encontrado")

    distrito = resolve_distrito(distrito_pk)
    if not distrito:
        distrito = get_object_or_404(Distrito, pk=distrito_pk) if str(distrito_pk).isdigit() else get_object_or_404(Distrito, nombre__icontains=str(distrito_pk).replace('_', ' '))

    if request.method == 'POST':
        centros_ids = request.POST.getlist('centros_ids')
        centros_ids_int = [int(cid) for cid in centros_ids if str(cid).isdigit()]

        centros_del_distrito_ids = list(CentroPoblado.objects.filter(distrito=distrito).values_list('id', flat=True))

        ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado_id__in=centros_del_distrito_ids).exclude(centro_poblado_id__in=centros_ids_int).delete()

        for cp_id in centros_ids_int:
            cp = CentroPoblado.objects.filter(pk=cp_id, distrito=distrito).first()
            if cp:
                ProcesoCentroPoblado.objects.get_or_create(
                    nombre_proceso=proceso,
                    centro_poblado=cp,
                    defaults={'nombre': proceso.nombre, 'fecha': proceso.fecha, 'cantidad_padron': 0}
                )

        log_audit(request, 'MODIFICACION', 'NombreProceso', proceso.id, f"Actualización de centros poblados participantes en distrito {distrito.nombre} para proceso: {proceso.nombre}")
        messages.success(request, f'Centros poblados habilitados correctamente para el distrito de {distrito.nombre}.')
    return redirect('distrito_centros_list', proceso_pk=proceso.slug_nombre, distrito_pk=distrito.slug_nombre)

def proceso_update(request, pk):
    if request.method == 'POST':
        try:
            proceso = ProcesoElectoral.objects.get(pk=pk) if str(pk).isdigit() else resolve_proceso(pk)
            nombre = request.POST.get('nombre')
            departamento = request.POST.get('departamento')
            municipalidad_provincial_id = request.POST.get('municipalidad_provincial_id')
            descripcion = request.POST.get('descripcion', '')
            fecha_eleccion = request.POST.get('fecha_eleccion')
            estado = request.POST.get('estado')
            motivo = request.POST.get('motivo_edicion', '').strip()

            if nombre and municipalidad_provincial_id and fecha_eleccion:
                provincia = Provincia.objects.get(pk=int(municipalidad_provincial_id))
                proceso.nombre = nombre.strip()
                proceso.departamento = departamento.strip()
                proceso.municipalidad_provincial = provincia
                proceso.descripcion = descripcion.strip()
                proceso.fecha_eleccion = fecha_eleccion
                proceso.estado = estado
                proceso.save()
                log_audit(request, 'MODIFICACION', 'ProcesoElectoral', proceso.id, f"Modificación del proceso electoral: {nombre} (Estado: {estado}). Motivo: {motivo or 'No especificado'}")
                messages.success(request, 'Proceso electoral actualizado correctamente.')
            else:
                messages.error(request, 'Complete todos los campos obligatorios.')
        except Exception as e:
            messages.error(request, f'Error al actualizar el proceso electoral: {str(e)}')
    return redirect('procesos_list')

def proceso_delete(request, pk):
    if request.method == 'POST':
        try:
            proceso = ProcesoElectoral.objects.get(pk=pk) if str(pk).isdigit() else resolve_proceso(pk)
            nombre = proceso.nombre
            motivo = request.POST.get('motivo_eliminacion', '').strip()
            proceso.delete()
            log_audit(request, 'ELIMINACION', 'ProcesoElectoral', pk, f"Eliminación del proceso electoral: {nombre}. Motivo: {motivo or 'No especificado'}")
            messages.success(request, 'Proceso electoral eliminado correctamente.')
        except Exception as e:
            messages.error(request, f'Error al eliminar el proceso electoral: {str(e)}')
    return redirect('procesos_list')
