import json
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Count, Sum, Q, Max
from django.template.loader import render_to_string
from django.http import JsonResponse
from django.contrib import messages

from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado
from apps.territorio.models import Provincia, Distrito, CentroPoblado
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista, TipoCargo
from apps.mesas.models import Mesa
from apps.actas.models import Votacion, VotacionPartido

from .utils import log_audit, is_valid_dni, is_valid_name

def partidos_list(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            siglas = request.POST.get('siglas', '')
            descripcion = request.POST.get('descripcion', '')
            logo_file = request.FILES.get('logo', None)
            expediente_file = request.FILES.get('expediente_pdf', None)
            centro_id = request.POST.get('centro_id', '')
            proceso_id = request.POST.get('proceso_id', '')
            integrantes_raw = request.POST.get('integrantes_json', '')

            if not nombre:
                msg = 'Ingrese el nombre del partido político.'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': msg}, status=400)
                messages.error(request, msg)
                return redirect(request.POST.get('next') or request.META.get('HTTP_REFERER') or 'partidos_list')

            centro_obj = CentroPoblado.objects.filter(pk=int(centro_id)).first() if centro_id and str(centro_id).isdigit() else None
            proceso = NombreProceso.objects.filter(pk=int(proceso_id)).first() if proceso_id and str(proceso_id).isdigit() else NombreProceso.objects.first()

            if centro_obj and proceso:
                proceso_cp = ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado=centro_obj).first()
                if proceso_cp and proceso_cp.bloqueado:
                    msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten nuevos registros.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.POST.get('next') or request.META.get('HTTP_REFERER') or 'partidos_list')

                existing_partido = PartidoPolitico.objects.filter(
                    centro_poblado=centro_obj,
                    proceso=proceso,
                    nombre__iexact=nombre.strip()
                ).exists()

                if existing_partido:
                    msg_err = f'Error: El partido político "{nombre.strip()}" ya se encuentra registrado en este centro poblado.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.POST.get('next') or request.META.get('HTTP_REFERER') or 'partidos_list')

            max_orden = PartidoPolitico.objects.filter(centro_poblado=centro_obj, proceso=proceso).aggregate(max_o=Max('orden'))['max_o']
            next_orden = (max_orden + 1) if max_orden is not None else 0

            partido = PartidoPolitico.objects.create(
                proceso=proceso,
                centro_poblado=centro_obj,
                nombre=nombre.strip(),
                partido_politico=nombre.strip(),
                siglas=siglas.strip() if siglas else '',
                descripcion=descripcion.strip() if descripcion else '',
                logo=logo_file,
                expediente_pdf=expediente_file,
                orden=next_orden
            )

            if integrantes_raw:
                integrantes_data = json.loads(integrantes_raw)
                seen_dnis = set()
                seen_cargos = set()
                for item in integrantes_data:
                    dni_val = (item.get('dni') or '').strip()
                    cargo_id = item.get('cargo')
                    tipo_cargo_obj = TipoCargo.objects.filter(pk=int(cargo_id)).first() if (cargo_id and str(cargo_id).isdigit()) else TipoCargo.objects.first()
                    if not tipo_cargo_obj:
                        tipo_cargo_obj = TipoCargo.objects.first()
                    cargo_nombre = tipo_cargo_obj.cargo if tipo_cargo_obj else 'Regidor'
                    if dni_val:
                        if dni_val in seen_dnis:
                            msg_err = f"Error de validación: El DNI '{dni_val}' está repetido entre los integrantes."
                            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                            messages.error(request, msg_err)
                            return redirect(request.POST.get('next') or request.META.get('HTTP_REFERER') or 'partidos_list')
                        seen_dnis.add(dni_val)
                    if cargo_nombre in seen_cargos:
                        msg_err = f"Error de validación: El tipo de cargo '{cargo_nombre}' está repetido. Solo puede haber un integrante por tipo de cargo."
                        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                            return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                        messages.error(request, msg_err)
                        return redirect(request.POST.get('next') or request.META.get('HTTP_REFERER') or 'partidos_list')
                    seen_cargos.add(cargo_nombre)

                for item in integrantes_data:
                    ap_pat = (item.get('apellido_paterno') or '').strip()
                    ap_mat = (item.get('apellido_materno') or '').strip()
                    noms = (item.get('nombres') or '').strip()
                    dni_val = (item.get('dni') or '').strip()
                    cargo_id = item.get('cargo')

                    apellidos = f"{ap_pat} {ap_mat}".strip()
                    full_name = f"{apellidos}, {noms}" if (apellidos and noms) else (apellidos or noms or (item.get('nombres_apellidos') or '').strip())

                    tipo_cargo_obj = TipoCargo.objects.filter(pk=int(cargo_id)).first() if (cargo_id and str(cargo_id).isdigit()) else TipoCargo.objects.first()
                    if not tipo_cargo_obj:
                        tipo_cargo_obj = TipoCargo.objects.first()

                    if full_name:
                        IntegranteLista.objects.create(
                            partidos_politicos=partido,
                            nombre=full_name,
                            apellido_paterno=ap_pat,
                            apellido_materno=ap_mat,
                            nombres=noms,
                            dni=dni_val,
                            tipo_cargo=tipo_cargo_obj
                        )

            log_audit(request, 'CREACION', 'PartidoPolitico', partido.id, f"Registro del partido político: {nombre}")
            success_msg = f'Partido político "{nombre}" registrado correctamente.'

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'message': success_msg})

            messages.success(request, success_msg)
        except Exception as e:
            err_msg = f'Error al registrar el partido político: {str(e)}'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)

        next_url = request.POST.get('next') or request.META.get('HTTP_REFERER')
        if next_url:
            return redirect(next_url)
        return redirect('partidos_list')

    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')
    sort_by = request.GET.get('sort', 'nombre')

    procesos = NombreProceso.objects.all()

    partidos = PartidoPolitico.objects.select_related('proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia').all()

    selected_proceso_id = ''
    if proceso_id:
        try:
            selected_proceso_id = int(proceso_id)
            partidos = partidos.filter(proceso_id=selected_proceso_id)
        except ValueError:
            pass

    if distrito_id:
        try:
            partidos = partidos.filter(centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass
    if centro_id:
        try:
            partidos = partidos.filter(centro_poblado_id=int(centro_id))
        except ValueError:
            pass

    if query:
        partidos = partidos.filter(Q(nombre__icontains=query) | Q(partido_politico__icontains=query) | Q(siglas__icontains=query))

    if sort_by in ['nombre', '-nombre', 'siglas', '-siglas']:
        partidos = partidos.order_by(sort_by)
    else:
        partidos = partidos.order_by('id')

    total_count = partidos.count()
    expedientes_count = partidos.filter(expediente_pdf__isnull=False).exclude(expediente_pdf='').count()
    candidatos_count = IntegranteLista.objects.filter(partidos_politicos__in=partidos).count()
    pct_expedientes = f"{round((expedientes_count / total_count * 100), 1):.1f}" if total_count > 0 else "0.0"

    paginator = Paginator(partidos, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    distritos_all = Distrito.objects.select_related('provincia').prefetch_related('centros_poblados').all()

    context = {
        'page_obj': page_obj,
        'query': query,
        'sort': sort_by,
        'procesos': procesos,
        'selected_proceso_id': selected_proceso_id,
        'distritos_all': distritos_all,
        'selected_distrito_id': int(distrito_id) if distrito_id else '',
        'selected_centro_id': int(centro_id) if centro_id else '',
        'total_count': total_count,
        'expedientes_count': expedientes_count,
        'candidatos_count': candidatos_count,
        'pct_expedientes': pct_expedientes,
        'tipos_cargo': TipoCargo.objects.all().order_by('id'),
    }

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        html = render_to_string('dashboard/partials/partidos_table.html', context, request=request)
        return JsonResponse({
            'status': 'success',
            'html': html,
            'count': page_obj.paginator.count,
            'total_count': total_count,
            'expedientes_count': expedientes_count,
            'candidatos_count': candidatos_count,
            'pct_expedientes': pct_expedientes
        })

    return render(request, 'dashboard/partidos.html', context)

def partido_update(request, pk):
    obj = get_object_or_404(PartidoPolitico, pk=pk)
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            siglas = request.POST.get('siglas', '')
            descripcion = request.POST.get('descripcion', '')
            logo_file = request.FILES.get('logo', None)
            expediente_file = request.FILES.get('expediente_pdf', None)
            centro_id = request.POST.get('centro_id', '')
            proceso_id = request.POST.get('proceso_id', '')
            integrantes_raw = request.POST.get('integrantes_json', '')

            if not nombre:
                msg = 'Ingrese el nombre del partido político.'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': msg}, status=400)
                messages.error(request, msg)
                return redirect(request.META.get('HTTP_REFERER') or 'partidos_list')

            centro_obj = CentroPoblado.objects.filter(pk=int(centro_id)).first() if centro_id and str(centro_id).isdigit() else obj.centro_poblado
            proceso = NombreProceso.objects.filter(pk=int(proceso_id)).first() if proceso_id and str(proceso_id).isdigit() else obj.proceso

            if centro_obj and proceso:
                proceso_cp = ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado=centro_obj).first()
                if proceso_cp and proceso_cp.bloqueado:
                    msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten modificaciones.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.META.get('HTTP_REFERER') or 'partidos_list')

                existing_partido = PartidoPolitico.objects.filter(
                    centro_poblado=centro_obj,
                    proceso=proceso,
                    nombre__iexact=nombre.strip()
                ).exclude(pk=obj.pk).exists()

                if existing_partido:
                    msg_err = f'Error: El partido político "{nombre.strip()}" ya se encuentra registrado en este centro poblado.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.META.get('HTTP_REFERER') or 'partidos_list')

            if integrantes_raw is not None and integrantes_raw != '':
                try:
                    integrantes_data = json.loads(integrantes_raw)
                    seen_dnis = set()
                    seen_cargos = set()
                    for item in integrantes_data:
                        dni_val = (item.get('dni') or '').strip()
                        cargo_id = item.get('cargo')
                        tipo_cargo_obj = TipoCargo.objects.filter(pk=int(cargo_id)).first() if (cargo_id and str(cargo_id).isdigit()) else TipoCargo.objects.first()
                        if not tipo_cargo_obj:
                            tipo_cargo_obj = TipoCargo.objects.first()
                        cargo_nombre = tipo_cargo_obj.cargo if tipo_cargo_obj else 'Regidor'
                        if dni_val:
                            if dni_val in seen_dnis:
                                msg_err = f"Error de validación: El DNI '{dni_val}' está repetido entre los integrantes."
                                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                                    return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                                messages.error(request, msg_err)
                                return redirect(request.META.get('HTTP_REFERER') or 'partidos_list')
                            seen_dnis.add(dni_val)
                        if cargo_nombre in seen_cargos:
                            msg_err = f"Error de validación: El tipo de cargo '{cargo_nombre}' está repetido. Solo puede haber un integrante por tipo de cargo."
                            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                            messages.error(request, msg_err)
                            return redirect(request.META.get('HTTP_REFERER') or 'partidos_list')
                        seen_cargos.add(cargo_nombre)
                except Exception as json_err:
                    msg_err = f"Error al procesar los integrantes: {str(json_err)}"
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.META.get('HTTP_REFERER') or 'partidos_list')

            obj.nombre = nombre.strip()
            obj.partido_politico = nombre.strip()
            obj.siglas = siglas.strip() if siglas else ''
            obj.descripcion = descripcion.strip() if descripcion else ''
            obj.proceso = proceso
            obj.centro_poblado = centro_obj

            if logo_file:
                if obj.logo:
                    try:
                        obj.logo.delete(save=False)
                    except Exception as e:
                        print("Error deleting old logo:", e)
                obj.logo = logo_file

            if expediente_file:
                if obj.expediente_pdf:
                    try:
                        obj.expediente_pdf.delete(save=False)
                    except Exception as e:
                        print("Error deleting old expediente:", e)
                obj.expediente_pdf = expediente_file

            obj.save()

            if integrantes_raw is not None and integrantes_raw != '':
                integrantes_data = json.loads(integrantes_raw)
                IntegranteLista.objects.filter(partidos_politicos=obj).delete()

                for item in integrantes_data:
                    ap_pat = (item.get('apellido_paterno') or '').strip()
                    ap_mat = (item.get('apellido_materno') or '').strip()
                    noms = (item.get('nombres') or '').strip()
                    dni_val = (item.get('dni') or '').strip()
                    cargo_id = item.get('cargo')

                    apellidos = f"{ap_pat} {ap_mat}".strip()
                    full_name = f"{apellidos}, {noms}" if (apellidos and noms) else (apellidos or noms or (item.get('nombres_apellidos') or '').strip())

                    tipo_cargo_obj = TipoCargo.objects.filter(pk=int(cargo_id)).first() if (cargo_id and str(cargo_id).isdigit()) else TipoCargo.objects.first()
                    if not tipo_cargo_obj:
                        tipo_cargo_obj = TipoCargo.objects.first()

                    if full_name:
                        IntegranteLista.objects.create(
                            partidos_politicos=obj,
                            nombre=full_name,
                            apellido_paterno=ap_pat,
                            apellido_materno=ap_mat,
                            nombres=noms,
                            dni=dni_val,
                            tipo_cargo=tipo_cargo_obj
                        )

            log_audit(request, 'MODIFICACION', 'PartidoPolitico', obj.id, f"Actualización del partido político: {nombre}")
            success_msg = 'Partido político actualizado correctamente.'

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'message': success_msg})

            messages.success(request, success_msg)
        except Exception as e:
            err_msg = f'Error al actualizar el partido político: {str(e)}'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)

        referer = request.POST.get('next') or request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
    return redirect('partidos_list')

def partido_delete(request, pk):
    obj = get_object_or_404(PartidoPolitico, pk=pk)
    if request.method == 'POST':
        nombre = obj.partido_politico or obj.nombre
        centro = obj.centro_poblado
        proceso = obj.proceso

        mesas_exist = False
        if centro:
            mesas_exist = Mesa.objects.filter(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado=centro).exists()
        elif proceso:
            mesas_exist = Mesa.objects.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso).exists()

        if centro:
            total_partidos = PartidoPolitico.objects.filter(centro_poblado=centro).count()
        elif proceso:
            total_partidos = PartidoPolitico.objects.filter(proceso=proceso).count()
        else:
            total_partidos = PartidoPolitico.objects.count()

        if mesas_exist and total_partidos <= 1:
            messages.error(request, f'No se puede eliminar el último partido político ("{nombre}") mientras existan mesas electorales registradas. Elimine primero las mesas.')
            referer = request.META.get('HTTP_REFERER')
            if referer:
                return redirect(referer)
            return redirect('partidos_list')

        votos_partido_qs = VotacionPartido.objects.filter(partidos_politicos=obj)
        for vp in votos_partido_qs:
            mesa_obj = vp.mesa
            votos_cant = vp.cantidad
            if votos_cant > 0:
                votacion_record = Votacion.objects.filter(mesa=mesa_obj).first()
                if votacion_record:
                    votacion_record.cantidad_votantes = max(0, votacion_record.cantidad_votantes - votos_cant)
                    votacion_record.save()

        for i in IntegranteLista.objects.filter(partidos_politicos=obj):
            i.delete()
        obj.delete()

        log_audit(request, 'ELIMINACION', 'PartidoPolitico', pk, f"Eliminación del partido político '{nombre}'")
        messages.success(request, f'El partido político "{nombre}" fue eliminado correctamente y sus votos fueron devueltos a los electores no votantes.')
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
    return redirect('partidos_list')

def partidos_reordenar(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            orden_ids = data.get('orden', [])
            for index, partido_id in enumerate(orden_ids):
                PartidoPolitico.objects.filter(id=partido_id).update(orden=index)
            log_audit(request, 'MODIFICACION', 'PartidoPolitico', 0, "Reordenamiento de partidos políticos")
            return JsonResponse({'status': 'success', 'message': 'Orden de partidos actualizado correctamente.'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=400)
    return JsonResponse({'status': 'error', 'message': 'Método no permitido'}, status=405)

def listas_list(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    provincia_id = request.GET.get('provincia_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    integrantes = IntegranteLista.objects.select_related(
        'partidos_politicos', 'tipo_cargo'
    ).all()

    procesos = NombreProceso.objects.all()
    provincias = Provincia.objects.prefetch_related('distritos__centros_poblados').all()

    if proceso_id:
        try:
            integrantes = integrantes.filter(partidos_politicos__proceso_id=int(proceso_id))
        except ValueError:
            pass
    if provincia_id:
        try:
            integrantes = integrantes.filter(partidos_politicos__centro_poblado__distrito__provincia_id=int(provincia_id))
        except ValueError:
            pass
    if distrito_id:
        try:
            integrantes = integrantes.filter(partidos_politicos__centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass
    if centro_id:
        try:
            integrantes = integrantes.filter(partidos_politicos__centro_poblado_id=int(centro_id))
        except ValueError:
            pass
    if query:
        integrantes = integrantes.filter(
            Q(nombre__icontains=query) |
            Q(nombres__icontains=query) |
            Q(apellido_paterno__icontains=query) |
            Q(apellido_materno__icontains=query) |
            Q(dni__icontains=query) |
            Q(tipo_cargo__cargo__icontains=query)
        )

    total_count = integrantes.count()
    alcaldes_count = integrantes.filter(tipo_cargo__cargo__icontains='alcalde').count()
    regidores_count = max(0, total_count - alcaldes_count)

    paginator = Paginator(integrantes.order_by('partidos_politicos__nombre', 'tipo_cargo__cargo'), 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    distritos_all = Distrito.objects.select_related('provincia').prefetch_related('centros_poblados').all()

    context = {
        'page_obj': page_obj,
        'query': query,
        'procesos': procesos,
        'provincias': provincias,
        'distritos_all': distritos_all,
        'selected_proceso_id': int(proceso_id) if proceso_id else '',
        'selected_provincia_id': int(provincia_id) if provincia_id else '',
        'selected_distrito_id': int(distrito_id) if distrito_id else '',
        'selected_centro_id': int(centro_id) if centro_id else '',
        'total_count': total_count,
        'alcaldes_count': alcaldes_count,
        'regidores_count': regidores_count,
    }

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        html = render_to_string('dashboard/partials/listas_table.html', context, request=request)
        return JsonResponse({
            'status': 'success',
            'html': html,
            'count': page_obj.paginator.count,
            'total_count': total_count,
            'alcaldes_count': alcaldes_count,
            'regidores_count': regidores_count
        })

    return render(request, 'dashboard/listas.html', context)

def lista_update(request, pk):
    obj = get_object_or_404(IntegranteLista, pk=pk)
    if request.method == 'POST':
        nombres_apellidos = request.POST.get('nombres_apellidos')
        cargo = request.POST.get('cargo')
        dni = request.POST.get('dni', '').strip()
        expediente_pdf = request.FILES.get('expediente_pdf')

        if nombres_apellidos and cargo:
            if dni:
                if not is_valid_dni(dni):
                    messages.error(request, 'El DNI debe tener exactamente 8 dígitos numéricos.')
                    referer = request.META.get('HTTP_REFERER')
                    return redirect(referer or 'listas_list')
                if IntegranteLista.objects.filter(proceso=obj.proceso, dni=dni).exclude(pk=obj.pk).exists():
                    messages.error(request, f'El DNI {dni} ya se encuentra registrado para otro candidato en este proceso electoral.')
                    referer = request.META.get('HTTP_REFERER')
                    return redirect(referer or 'listas_list')

            obj.nombres_apellidos = nombres_apellidos.strip()
            obj.cargo = cargo.strip()
            obj.dni = dni
            if expediente_pdf:
                obj.expediente_pdf = expediente_pdf
            obj.save()
            log_audit(request, 'MODIFICACION', 'IntegranteLista', obj.id, f"Actualización de integrante: {obj.nombres_apellidos}")
            messages.success(request, 'Integrante actualizado correctamente.')
        else:
            messages.error(request, 'Complete los campos obligatorios.')
    referer = request.META.get('HTTP_REFERER')
    return redirect(referer or 'listas_list')

def lista_delete(request, pk):
    obj = get_object_or_404(IntegranteLista, pk=pk)
    if request.method == 'POST':
        log_audit(request, 'ELIMINACION', 'IntegranteLista', pk, f"Eliminación de integrante: {obj.nombres_apellidos}")
        obj.delete()
        messages.success(request, 'Integrante eliminado correctamente.')
    return redirect('listas_list')
