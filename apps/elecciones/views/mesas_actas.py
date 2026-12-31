import base64
from datetime import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, Sum, Q, IntegerField
from django.db.models.functions import Cast
from django.template.loader import render_to_string
from django.http import JsonResponse
from django.contrib import messages

from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral
from apps.territorio.models import Provincia, Distrito, CentroPoblado, Documento, TipoDocumento
from apps.partidos.models import PartidoPolitico
from apps.mesas.models import MesaElectoral, Mesa
from apps.actas.models import Votacion, VotacionPartido, ActaElectoral

from .utils import log_audit, parse_mesa_number, parse_non_negative_int
from .territorio import auto_consolidar_pdf_centro, centro_poblado_detail

def mesas_list(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    mesas = MesaElectoral.objects.all()

    procesos = NombreProceso.objects.all()

    selected_proceso_id = ''
    if proceso_id:
        try:
            selected_proceso_id = int(proceso_id)
            mesas = mesas.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso_id=selected_proceso_id)
        except ValueError:
            pass

    if distrito_id:
        try:
            mesas = mesas.filter(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass

    if centro_id:
        try:
            mesas = mesas.filter(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado_id=int(centro_id))
        except ValueError:
            pass

    if query:
        mesas = mesas.filter(
            Q(num_mesa__icontains=query) |
            Q(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado__nombre__icontains=query) |
            Q(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado__ubigeo__icontains=query) |
            Q(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado__distrito__nombre__icontains=query)
        ).distinct()

    mesas = mesas.annotate(mesa_int=Cast('num_mesa', IntegerField())).order_by('mesa_int', 'num_mesa')

    total_count = mesas.count()
    registradas_count = sum(1 for m in mesas if m.acta and m.acta.documento_pdf)
    pendientes_count = max(0, total_count - registradas_count)
    pct_registradas = f"{round((registradas_count / total_count * 100), 1):.1f}" if total_count > 0 else "0.0"

    paginator = Paginator(mesas, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    distritos_all = Distrito.objects.select_related('provincia').prefetch_related('centros_poblados').all()

    context = {
        'page_obj': page_obj,
        'query': query,
        'procesos': procesos,
        'selected_proceso_id': selected_proceso_id,
        'distritos_all': distritos_all,
        'selected_distrito_id': int(distrito_id) if distrito_id else '',
        'selected_centro_id': int(centro_id) if centro_id else '',
        'total_count': total_count,
        'registradas_count': registradas_count,
        'pendientes_count': pendientes_count,
        'pct_registradas': pct_registradas,
    }

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        html = render_to_string('dashboard/partials/mesas_table.html', context, request=request)
        return JsonResponse({
            'status': 'success',
            'html': html,
            'count': page_obj.paginator.count,
            'total_count': total_count,
            'registradas_count': registradas_count,
            'pendientes_count': pendientes_count,
            'pct_registradas': pct_registradas
        })

    return render(request, 'dashboard/mesas.html', context)

def mesa_create(request):
    if request.method == 'POST':
        try:
            centro_id = request.POST.get('centro_id')
            proceso_id = request.POST.get('proceso_id')
            numero_mesa_raw = request.POST.get('numero_mesa', '').strip()
            observacion = request.POST.get('observacion', '').strip()

            numero_mesa_fmt = parse_mesa_number(numero_mesa_raw)

            electores_habiles = parse_non_negative_int(
                request.POST.get('electores_habiles') or request.POST.get('cantidad_votantes'),
                'Electores hábiles'
            )
            votos_blancos = parse_non_negative_int(request.POST.get('votos_blancos'), 'Votos blancos')
            votos_nulos = parse_non_negative_int(request.POST.get('votos_nulos'), 'Votos nulos')
            votos_impugnados = parse_non_negative_int(request.POST.get('votos_impugnados'), 'Votos impugnados')

            sum_votos_partidos = 0
            party_votes_to_create = []
            for key, val in request.POST.items():
                if key.startswith('votos_partido_'):
                    party_id = key.replace('votos_partido_', '')
                    if party_id.isdigit():
                        v_cant = parse_non_negative_int(val, 'Los votos del partido político')
                        party_votes_to_create.append((party_id, v_cant))
                        sum_votos_partidos += v_cant

            total_votos_calculado = sum_votos_partidos + votos_blancos + votos_nulos + votos_impugnados

            if electores_habiles > 0 and total_votos_calculado > electores_habiles:
                msg_err = f'Error de validación: La suma total de votos ({total_votos_calculado}) supera a los Electores Hábiles en Mesa ({electores_habiles}).'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                messages.error(request, msg_err)
                return redirect(request.META.get('HTTP_REFERER') or 'mesas_list')

            acta_pdf = request.FILES.get('acta_pdf')
            acta_pdf_base64 = request.POST.get('acta_pdf_base64')

            if not acta_pdf and acta_pdf_base64:
                try:
                    imgstr = acta_pdf_base64.split(';base64,')[-1]
                    filename = request.POST.get('acta_pdf_filename') or f"acta_{numero_mesa_fmt}.pdf"
                    if '.' not in filename:
                        filename = f"{filename}.pdf"
                    acta_pdf = ContentFile(base64.b64decode(imgstr), name=filename)
                except Exception as e:
                    print("Error decoding base64 PDF in mesa_create:", e)

            centro = CentroPoblado.objects.filter(pk=int(centro_id)).first() if centro_id and str(centro_id).isdigit() else None
            proceso_nombre = NombreProceso.objects.filter(pk=int(proceso_id)).first() if proceso_id and str(proceso_id).isdigit() else NombreProceso.objects.first()

            if centro and proceso_nombre:
                proceso_cp = ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso_nombre, centro_poblado=centro).first()
                if proceso_cp and proceso_cp.bloqueado:
                    msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten nuevos registros.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.META.get('HTTP_REFERER') or 'mesas_list')

            with transaction.atomic():
                proc_cp, _ = ProcesoCentroPoblado.objects.get_or_create(
                    nombre_proceso=proceso_nombre,
                    centro_poblado=centro,
                    defaults={'nombre': proceso_nombre.nombre if proceso_nombre else 'Proceso', 'fecha': proceso_nombre.fecha if proceso_nombre else '2026-01-01'}
                )
                proceso_electoral_obj, _ = ProcesoElectoral.objects.get_or_create(
                    proceso_centro_poblado=proc_cp
                )

                existing_mesa_qs = Mesa.objects.filter(
                    votaciones__proceso_electoral=proceso_electoral_obj,
                    num_mesa=numero_mesa_fmt
                ).exists()

                if existing_mesa_qs:
                    msg_err = f'Error: La Mesa N° {numero_mesa_fmt} ya se encuentra registrada para este centro poblado y proceso.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    return redirect(request.META.get('HTTP_REFERER') or 'mesas_list')

                mesa, _ = Mesa.objects.get_or_create(num_mesa=numero_mesa_fmt)

                documento_acta = None
                if acta_pdf:
                    tipo_doc, _ = TipoDocumento.objects.get_or_create(nombre='Acta Electoral Individual')
                    partidos_reg = PartidoPolitico.objects.filter(centro_poblado=centro) if centro else PartidoPolitico.objects.none()
                    first_party = partidos_reg.first()
                    doc = Documento(
                        nombre=f"Acta Mesa {numero_mesa_fmt}",
                        archivo=acta_pdf,
                        tipo_documento=tipo_doc
                    )
                    doc._centro_poblado = centro
                    doc._partido = first_party
                    doc._numero_mesa = numero_mesa_fmt
                    doc.save()
                    documento_acta = doc

                votacion_obj, _ = Votacion.objects.get_or_create(
                    mesa=mesa,
                    proceso_electoral=proceso_electoral_obj,
                    defaults={
                        'documento_acta_individual': documento_acta,
                        'cantidad_votantes': electores_habiles,
                        'voto_blanco': votos_blancos,
                        'voto_nulo': votos_nulos,
                        'voto_impugnado': votos_impugnados,
                        'observaciones': observacion
                    }
                )

                for party_id, v_cant in party_votes_to_create:
                    party = PartidoPolitico.objects.filter(pk=int(party_id)).first()
                    if party:
                        VotacionPartido.objects.update_or_create(
                            mesa=mesa,
                            partidos_politicos=party,
                            defaults={'cantidad': v_cant}
                        )

            log_audit(request, 'CREACION', 'Mesa', mesa.id, f"Registro de mesa N° {numero_mesa_fmt}")
            success_msg = f'Mesa N° {numero_mesa_fmt} registrada correctamente.'

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'message': success_msg})

            messages.success(request, success_msg)
        except ValueError as ve:
            err_msg = str(ve)
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)
        except Exception as e:
            err_msg = f'Error al registrar la mesa: {str(e)}'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)

        referer = request.POST.get('next') or request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('mesas_list')

    return redirect('mesas_list')

def mesa_update(request, pk):
    mesa = get_object_or_404(Mesa, pk=pk)
    if request.method == 'POST':
        try:
            numero_mesa_raw = request.POST.get('numero_mesa', '').strip()
            observacion = request.POST.get('observacion', '').strip()

            numero_mesa_fmt = parse_mesa_number(numero_mesa_raw)

            electores_habiles = parse_non_negative_int(
                request.POST.get('electores_habiles') or request.POST.get('cantidad_votantes'),
                'Electores hábiles'
            )
            votos_blancos = parse_non_negative_int(request.POST.get('votos_blancos'), 'Votos blancos')
            votos_nulos = parse_non_negative_int(request.POST.get('votos_nulos'), 'Votos nulos')
            votos_impugnados = parse_non_negative_int(request.POST.get('votos_impugnados'), 'Votos impugnados')
            acta_pdf = request.FILES.get('acta_pdf')
            acta_pdf_base64 = request.POST.get('acta_pdf_base64')

            if not acta_pdf and acta_pdf_base64:
                try:
                    imgstr = acta_pdf_base64.split(';base64,')[-1]
                    filename = request.POST.get('acta_pdf_filename') or f"acta_{numero_mesa_fmt}.pdf"
                    if '.' not in filename:
                        filename = f"{filename}.pdf"
                    acta_pdf = ContentFile(base64.b64decode(imgstr), name=filename)
                except Exception as e:
                    print("Error decoding base64 PDF in mesa_update:", e)

            sum_votos_partidos = 0
            party_votes_to_update = []
            for key, val in request.POST.items():
                if key.startswith('votos_partido_'):
                    party_id = key.replace('votos_partido_', '')
                    if party_id.isdigit():
                        v_cant = parse_non_negative_int(val, 'Los votos del partido político')
                        party_votes_to_update.append((party_id, v_cant))
                        sum_votos_partidos += v_cant

            total_votos_calculado = sum_votos_partidos + votos_blancos + votos_nulos + votos_impugnados

            if electores_habiles > 0 and total_votos_calculado > electores_habiles:
                msg_err = f'Error de validación: La suma total de votos ({total_votos_calculado}) supera a los Electores Hábiles en Mesa ({electores_habiles}).'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                messages.error(request, msg_err)
                return redirect(request.META.get('HTTP_REFERER') or 'mesas_list')

            with transaction.atomic():
                votacion_obj = Votacion.objects.filter(mesa=mesa).first()
                if votacion_obj:
                    if votacion_obj.proceso_electoral and votacion_obj.proceso_electoral.proceso_centro_poblado and votacion_obj.proceso_electoral.proceso_centro_poblado.bloqueado:
                        msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten modificaciones.'
                        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                            return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                        messages.error(request, msg_err)
                        return redirect(request.META.get('HTTP_REFERER') or 'mesas_list')

                    existing_mesa_qs = Mesa.objects.filter(
                        votaciones__proceso_electoral=votacion_obj.proceso_electoral,
                        num_mesa=numero_mesa_fmt
                    ).exclude(pk=mesa.pk).exists()
                    if existing_mesa_qs:
                        msg_err = f'Error: La Mesa N° {numero_mesa_fmt} ya se encuentra registrada en este centro poblado y proceso.'
                        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                            return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                        messages.error(request, msg_err)
                        return redirect(request.META.get('HTTP_REFERER') or 'mesas_list')

                mesa.num_mesa = numero_mesa_fmt
                mesa.save()

                if votacion_obj:
                    votacion_obj.cantidad_votantes = electores_habiles
                    votacion_obj.voto_blanco = votos_blancos
                    votacion_obj.voto_nulo = votos_nulos
                    votacion_obj.voto_impugnado = votos_impugnados
                    votacion_obj.observaciones = observacion

                    if acta_pdf:
                        partidos_reg = PartidoPolitico.objects.filter(centro_poblado=mesa.centro_poblado) if hasattr(mesa, 'centro_poblado') and mesa.centro_poblado else PartidoPolitico.objects.none()
                        first_party = partidos_reg.first()
                        if votacion_obj.documento_acta_individual:
                            doc = votacion_obj.documento_acta_individual
                            doc.archivo = acta_pdf
                            doc.nombre = f"Acta Mesa {numero_mesa_fmt}"
                            doc._centro_poblado = getattr(mesa, 'centro_poblado', None)
                            doc._partido = first_party
                            doc._numero_mesa = numero_mesa_fmt
                            doc.save()
                        else:
                            tipo_doc, _ = TipoDocumento.objects.get_or_create(nombre='Acta Electoral Individual')
                            doc = Documento(
                                nombre=f"Acta Mesa {numero_mesa_fmt}",
                                archivo=acta_pdf,
                                tipo_documento=tipo_doc
                            )
                            doc._centro_poblado = getattr(mesa, 'centro_poblado', None)
                            doc._partido = first_party
                            doc._numero_mesa = numero_mesa_fmt
                            doc.save()
                            votacion_obj.documento_acta_individual = doc
                    votacion_obj.save()

                for party_id, v_cant in party_votes_to_update:
                    party = PartidoPolitico.objects.filter(pk=int(party_id)).first()
                    if party:
                        VotacionPartido.objects.update_or_create(
                            mesa=mesa,
                            partidos_politicos=party,
                            defaults={'cantidad': v_cant}
                        )

            log_audit(request, 'MODIFICACION', 'Mesa', mesa.id, f"Actualización de mesa N° {numero_mesa_fmt}")
            success_msg = f'Mesa N° {numero_mesa_fmt} actualizada correctamente.'

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'message': success_msg})

            messages.success(request, success_msg)
        except ValueError as ve:
            err_msg = str(ve)
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)
        except Exception as e:
            err_msg = f'Error al actualizar la mesa: {str(e)}'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)

        referer = request.POST.get('next') or request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
    return redirect('mesas_list')

def mesa_delete(request, pk):
    obj = get_object_or_404(MesaElectoral, pk=pk)
    if request.method == 'POST':
        if obj.centro_poblado and obj.centro_poblado.bloqueado:
            msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten eliminaciones.'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
            messages.error(request, msg_err)
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        num_mesa = obj.numero_mesa
        centro_obj = obj.centro_poblado
        proceso_obj = obj.proceso
        acta = getattr(obj, 'acta', None)
        if acta and acta.documento_pdf:
            try:
                acta.documento_pdf.delete(save=False)
            except Exception as e:
                print("Error deleting PDF file on mesa_delete:", e)
        log_audit(request, 'ELIMINACION', 'MesaElectoral', pk, f"Eliminación de mesa N° {num_mesa}")
        obj.delete()
        if centro_obj:
            try:
                auto_consolidar_pdf_centro(centro_obj, proceso_obj)
            except Exception as e:
                print("Error auto-consolidating pdf on mesa_delete:", e)
        messages.success(request, f'Mesa N° {num_mesa} eliminada correctamente.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            if centro_obj:
                return centro_poblado_detail(request, pk=centro_obj.id, proceso_pk=proceso_obj.id if proceso_obj else None)
            return JsonResponse({'status': 'success', 'message': f'Mesa N° {num_mesa} eliminada correctamente.'})

        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
    return redirect('mesas_list')

def actas_list(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    procesos = NombreProceso.objects.all()

    selected_proceso_id = ''
    proceso_selected = None
    if proceso_id:
        try:
            selected_proceso_id = int(proceso_id)
            proceso_selected = procesos.filter(pk=selected_proceso_id).first()
        except ValueError:
            pass

    if not proceso_selected and procesos.exists():
        proceso_selected = procesos.first()

    centros = CentroPoblado.objects.select_related('distrito', 'distrito__provincia').filter(
        partidos__isnull=False
    ).distinct()

    if distrito_id:
        try:
            centros = centros.filter(distrito_id=int(distrito_id))
        except ValueError:
            pass
    if centro_id:
        try:
            centros = centros.filter(pk=int(centro_id))
        except ValueError:
            pass
    if query:
        centros = centros.filter(
            Q(nombre__icontains=query) |
            Q(ubigeo__icontains=query) |
            Q(distrito__nombre__icontains=query) |
            Q(distrito__provincia__nombre__icontains=query)
        )

    centros = list(centros.order_by('distrito__provincia__nombre', 'distrito__nombre', 'nombre'))

    consolidated_list = []
    for cp in centros:
        mesas_cp = cp.mesas.all()
        if proceso_selected:
            mesas_cp = mesas_cp.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso_selected)
        if not mesas_cp.exists():
            continue

        v_validos = 0
        v_blancos = 0
        v_nulos = 0
        v_impugnados = 0
        m_electores = 0
        acta_pdf_url = None
        votos_por_partido = {}

        for m in mesas_cp:
            m_electores += m.electores_habiles
            acta_obj = getattr(m, 'acta', None)
            if acta_obj:
                v_validos += acta_obj.votos_validos
                v_blancos += acta_obj.votos_blancos
                v_nulos += acta_obj.votos_nulos
                v_impugnados += acta_obj.votos_impugnados
                if acta_obj.documento_pdf:
                    acta_pdf_url = acta_obj.documento_pdf.url
                for vp in VotacionPartido.objects.filter(mesa=m):
                    votos_por_partido[vp.partidos_politicos_id] = votos_por_partido.get(vp.partidos_politicos_id, 0) + vp.cantidad

        if hasattr(cp, 'documento_acta_completa') and cp.documento_acta_completa and cp.documento_acta_completa.archivo:
            acta_pdf_url = cp.documento_acta_completa.archivo.url
        elif not acta_pdf_url and mesas_cp.exists():
            if proceso_selected and cp.distrito:
                acta_pdf_url = f"/procesos/{proceso_selected.id}/distrito/{cp.distrito.id}/centros-poblados/{cp.id}/consolidar-pdf/"
            else:
                acta_pdf_url = f"/territorio/centros-poblados/{cp.id}/consolidar-pdf/"

        total_votos = v_validos + v_blancos + v_nulos + v_impugnados

        if cp.documento_padron and hasattr(cp.documento_padron, 'cantidad_electores') and cp.documento_padron.cantidad_electores > 0:
            electores_total = cp.documento_padron.cantidad_electores
        else:
            electores_total = m_electores

        pct_validos = f"{round((v_validos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
        pct_blancos = f"{round((v_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
        pct_nulos = f"{round((v_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
        pct_impugnados = f"{round((v_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"

        pct_participacion = f"{round((total_votos / electores_total * 100), 2):.2f}" if electores_total > 0 else "0.00"
        participacion_mayor_50 = (total_votos / electores_total * 100) >= 50.0 if electores_total > 0 else False

        ganador_info = None
        if votos_por_partido:
            top_partido_id = max(votos_por_partido, key=votos_por_partido.get)
            top_votos = votos_por_partido[top_partido_id]
            top_partido = PartidoPolitico.objects.filter(pk=top_partido_id).first()
            if top_partido and top_votos > 0:
                pct = round((top_votos / v_validos * 100), 2) if v_validos > 0 else 0
                ganador_info = {
                    'nombre': top_partido.nombre,
                    'siglas': top_partido.siglas,
                    'logo': top_partido.logo.url if top_partido.logo else None,
                    'votos': top_votos,
                    'porcentaje': pct
                }

        consolidated_list.append({
            'centro': cp,
            'provincia': cp.distrito.provincia.nombre,
            'distrito': cp.distrito.nombre,
            'proceso': proceso_selected,
            'ganador': ganador_info,
            'electores_total': electores_total,
            'votos_validos': v_validos,
            'pct_validos': pct_validos,
            'votos_blancos': v_blancos,
            'pct_blancos': pct_blancos,
            'votos_nulos': v_nulos,
            'pct_nulos': pct_nulos,
            'votos_impugnados': v_impugnados,
            'pct_impugnados': pct_impugnados,
            'total_votos': total_votos,
            'pct_participacion': pct_participacion,
            'participacion_mayor_50': participacion_mayor_50,
            'acta_pdf_url': acta_pdf_url,
        })

    total_count = len(consolidated_list)
    con_acta_count = sum(1 for item in consolidated_list if item['acta_pdf_url'])
    pendientes_count = max(0, total_count - con_acta_count)
    pct_con_acta = f"{round((con_acta_count / total_count * 100), 1):.1f}" if total_count > 0 else "0.0"

    paginator = Paginator(consolidated_list, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    distritos_all = Distrito.objects.select_related('provincia').prefetch_related('centros_poblados').all()

    context = {
        'page_obj': page_obj,
        'all_items': consolidated_list,
        'query': query,
        'procesos': procesos,
        'selected_proceso_id': selected_proceso_id,
        'proceso_selected': proceso_selected,
        'distritos_all': distritos_all,
        'selected_distrito_id': int(distrito_id) if distrito_id else '',
        'selected_centro_id': int(centro_id) if centro_id else '',
        'total_count': total_count,
        'con_acta_count': con_acta_count,
        'pendientes_count': pendientes_count,
        'pct_con_acta': pct_con_acta,
    }

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        html = render_to_string('dashboard/partials/actas_table.html', context, request=request)
        return JsonResponse({
            'status': 'success',
            'html': html,
            'count': page_obj.paginator.count,
            'total_count': total_count,
            'con_acta_count': con_acta_count,
            'pendientes_count': pendientes_count,
            'pct_con_acta': pct_con_acta
        })

    return render(request, 'dashboard/actas.html', context)

def actas_imprimir(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    procesos = NombreProceso.objects.all()

    selected_proceso_id = ''
    proceso_selected = None
    if proceso_id:
        try:
            selected_proceso_id = int(proceso_id)
            proceso_selected = procesos.filter(pk=selected_proceso_id).first()
        except ValueError:
            pass

    if not proceso_selected and procesos.exists():
        proceso_selected = procesos.first()

    centros = CentroPoblado.objects.select_related('distrito', 'distrito__provincia').filter(
        partidos__isnull=False
    ).distinct()

    if distrito_id:
        try:
            centros = centros.filter(distrito_id=int(distrito_id))
        except ValueError:
            pass
    if centro_id:
        try:
            centros = centros.filter(pk=int(centro_id))
        except ValueError:
            pass
    if query:
        centros = centros.filter(
            Q(nombre__icontains=query) |
            Q(ubigeo__icontains=query) |
            Q(distrito__nombre__icontains=query) |
            Q(distrito__provincia__nombre__icontains=query)
        )

    centros = list(centros.order_by('distrito__provincia__nombre', 'distrito__nombre', 'nombre'))

    consolidated_list = []
    for cp in centros:
        mesas_cp = cp.mesas.all()
        if proceso_selected:
            mesas_cp = mesas_cp.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso_selected)
        if not mesas_cp.exists():
            continue

        v_validos = 0
        v_blancos = 0
        v_nulos = 0
        v_impugnados = 0
        m_electores = 0
        acta_pdf_url = None
        votos_por_partido = {}

        for m in mesas_cp:
            m_electores += m.electores_habiles
            acta_obj = getattr(m, 'acta', None)
            if acta_obj:
                v_validos += acta_obj.votos_validos
                v_blancos += acta_obj.votos_blancos
                v_nulos += acta_obj.votos_nulos
                v_impugnados += acta_obj.votos_impugnados
                if acta_obj.documento_pdf:
                    acta_pdf_url = acta_obj.documento_pdf.url
                for vp in VotacionPartido.objects.filter(mesa=m):
                    votos_por_partido[vp.partidos_politicos_id] = votos_por_partido.get(vp.partidos_politicos_id, 0) + vp.cantidad

        if cp.documento_padron and cp.documento_padron.archivo:
            acta_pdf_url = cp.documento_padron.archivo.url

        total_votos = v_validos + v_blancos + v_nulos + v_impugnados

        if cp.documento_padron and hasattr(cp.documento_padron, 'cantidad_electores') and cp.documento_padron.cantidad_electores > 0:
            electores_total = cp.documento_padron.cantidad_electores
        else:
            electores_total = m_electores

        pct_validos = f"{round((v_validos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
        pct_blancos = f"{round((v_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
        pct_nulos = f"{round((v_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
        pct_impugnados = f"{round((v_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"

        pct_participacion = f"{round((total_votos / electores_total * 100), 2):.2f}" if electores_total > 0 else "0.00"
        participacion_mayor_50 = (total_votos / electores_total * 100) >= 50.0 if electores_total > 0 else False

        ganador_info = None
        if votos_por_partido:
            top_partido_id = max(votos_por_partido, key=votos_por_partido.get)
            top_votos = votos_por_partido[top_partido_id]
            top_partido = PartidoPolitico.objects.filter(pk=top_partido_id).first()
            if top_partido and top_votos > 0:
                pct = round((top_votos / v_validos * 100), 2) if v_validos > 0 else 0
                ganador_info = {
                    'nombre': top_partido.nombre,
                    'siglas': top_partido.siglas,
                    'logo': top_partido.logo.url if top_partido.logo else None,
                    'votos': top_votos,
                    'porcentaje': pct
                }

        consolidated_list.append({
            'centro': cp,
            'provincia': cp.distrito.provincia.nombre,
            'distrito': cp.distrito.nombre,
            'proceso': proceso_selected,
            'ganador': ganador_info,
            'electores_total': electores_total,
            'votos_validos': v_validos,
            'pct_validos': pct_validos,
            'votos_blancos': v_blancos,
            'pct_blancos': pct_blancos,
            'votos_nulos': v_nulos,
            'pct_nulos': pct_nulos,
            'votos_impugnados': v_impugnados,
            'pct_impugnados': pct_impugnados,
            'total_votos': total_votos,
            'pct_participacion': pct_participacion,
            'participacion_mayor_50': participacion_mayor_50,
            'acta_pdf_url': acta_pdf_url,
        })

    return render(request, 'dashboard/actas_print.html', {
        'all_items': consolidated_list,
        'total_count': len(consolidated_list),
        'proceso_selected': proceso_selected,
        'fecha_impresion': datetime.now(),
    })

def acta_update(request, pk):
    return redirect('actas_list')

def acta_delete(request, pk):
    obj = get_object_or_404(ActaElectoral, pk=pk)
    if request.method == 'POST':
        mesa_cp = obj.mesa.centro_poblado if obj.mesa else None
        mesa_proceso = obj.mesa.proceso if obj.mesa else None
        if obj.documento_pdf:
            try:
                obj.documento_pdf.delete(save=False)
            except Exception as e:
                print("Error deleting PDF file on acta_delete:", e)
        log_audit(request, 'ELIMINACION', 'ActaElectoral', pk, f"Eliminación de acta de mesa {obj.mesa}")
        obj.delete()
        if mesa_cp:
            try:
                auto_consolidar_pdf_centro(mesa_cp, mesa_proceso)
            except Exception as e:
                print("Error auto-consolidating pdf on acta_delete:", e)
        messages.success(request, 'Acta eliminada correctamente.')
    return redirect('actas_list')
