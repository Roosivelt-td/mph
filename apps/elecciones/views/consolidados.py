from datetime import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum, Q
from django.template.loader import render_to_string
from django.http import JsonResponse
from django.contrib import messages
from django.contrib.auth.models import User, Group

from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral
from apps.territorio.models import Distrito, CentroPoblado
from apps.partidos.models import PartidoPolitico
from apps.actas.models import VotacionPartido
from apps.resultados.models import ConsolidadoCentroPoblado
from apps.auditoria.models import RegistroAuditoria

from .utils import log_audit, assign_user_crud_permissions
from .territorio import resolve_consolidado

def sync_consolidado_centro_poblado(centro, proceso=None):
    if not proceso:
        proceso = NombreProceso.objects.first()

    nombre_proceso_obj = proceso.nombre_proceso if hasattr(proceso, 'nombre_proceso') else (proceso if isinstance(proceso, NombreProceso) else NombreProceso.objects.first())
    if not nombre_proceso_obj:
        return None

    proc_cp, _ = ProcesoCentroPoblado.objects.get_or_create(
        nombre_proceso=nombre_proceso_obj,
        centro_poblado=centro,
        defaults={'nombre': nombre_proceso_obj.nombre, 'fecha': nombre_proceso_obj.fecha}
    )
    proceso_electoral_obj, _ = ProcesoElectoral.objects.get_or_create(
        proceso_centro_poblado=proc_cp
    )

    mesas_cp = centro.mesas.all().filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=nombre_proceso_obj)

    votos_por_partido = {}
    for m in mesas_cp:
        for vp in VotacionPartido.objects.filter(mesa=m):
            votos_por_partido[vp.partidos_politicos_id] = votos_por_partido.get(vp.partidos_politicos_id, 0) + vp.cantidad

    ganador = None
    if votos_por_partido:
        top_partido_id = max(votos_por_partido, key=votos_por_partido.get)
        top_votos = votos_por_partido[top_partido_id]
        if top_votos > 0:
            ganador = PartidoPolitico.objects.filter(pk=top_partido_id).first()

    if not ganador:
        partidos_cp = PartidoPolitico.objects.filter(
            Q(proceso=nombre_proceso_obj, centro_poblado=centro) |
            Q(centro_poblado=centro)
        ).distinct()
        if partidos_cp.count() == 1:
            ganador = partidos_cp.first()

    ConsolidadoCentroPoblado.objects.filter(centro_poblado=centro, proceso__isnull=True).delete()

    duplicates = ConsolidadoCentroPoblado.objects.filter(centro_poblado=centro, proceso=proceso_electoral_obj)
    if duplicates.count() > 1:
        first_obj = duplicates.first()
        duplicates.exclude(pk=first_obj.pk).delete()
        consolidado = first_obj
    else:
        consolidado, created = ConsolidadoCentroPoblado.objects.get_or_create(
            centro_poblado=centro,
            proceso=proceso_electoral_obj,
            defaults={'lista_ganadora': ganador}
        )

    if consolidado.lista_ganadora != ganador:
        consolidado.lista_ganadora = ganador
        consolidado.save()

    return consolidado

def consolidado_report(request):
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    query = request.GET.get('q', '')

    centros_bloqueados = CentroPoblado.objects.filter(procesos_centros__bloqueado=True).distinct().select_related('distrito', 'distrito__provincia')
    for cp in centros_bloqueados:
        sync_consolidado_centro_poblado(cp)

    raw_resultados = ConsolidadoCentroPoblado.objects.filter(
        centro_poblado__procesos_centros__bloqueado=True
    ).select_related(
        'proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'lista_ganadora'
    ).order_by('centro_poblado__distrito__nombre', 'centro_poblado__nombre', '-lista_ganadora')

    if proceso_id:
        try:
            raw_resultados = raw_resultados.filter(proceso_id=int(proceso_id))
        except ValueError:
            pass

    if distrito_id:
        try:
            raw_resultados = raw_resultados.filter(centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass

    if query:
        raw_resultados = raw_resultados.filter(
            Q(centro_poblado__nombre__icontains=query) |
            Q(centro_poblado__ubigeo__icontains=query) |
            Q(centro_poblado__distrito__nombre__icontains=query) |
            Q(lista_ganadora__nombre__icontains=query)
        )

    seen_cp = set()
    resultados = []
    for r in raw_resultados:
        cp_id = r.centro_poblado_id
        if cp_id not in seen_cp:
            seen_cp.add(cp_id)
            resultados.append(r)

    paginator = Paginator(resultados, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        html = render_to_string('dashboard/partials/consolidado_table.html', {
            'page_obj': page_obj,
            'resultados': page_obj.object_list,
            'query': query,
            'selected_proceso_id': int(proceso_id) if proceso_id else '',
            'selected_distrito_id': int(distrito_id) if distrito_id else '',
        }, request=request)
        return JsonResponse({
            'status': 'success',
            'html': html,
            'count': page_obj.paginator.count,
        })

    procesos = NombreProceso.objects.all()
    distritos_all = Distrito.objects.select_related('provincia').all()

    return render(request, 'dashboard/consolidado.html', {
        'page_obj': page_obj,
        'resultados': page_obj.object_list,
        'query': query,
        'procesos': procesos,
        'distritos_all': distritos_all,
        'selected_proceso_id': int(proceso_id) if proceso_id else '',
        'selected_distrito_id': int(distrito_id) if distrito_id else '',
    })

def consolidado_report_print(request):
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    query = request.GET.get('q', '')

    centros_bloqueados = CentroPoblado.objects.filter(procesos_centros__bloqueado=True).distinct().select_related('distrito', 'distrito__provincia')
    for cp in centros_bloqueados:
        p_cp = cp.procesos_centros.filter(bloqueado=True).first()
        proc_obj = p_cp.nombre_proceso if p_cp else None
        sync_consolidado_centro_poblado(cp, proc_obj)

    raw_resultados = ConsolidadoCentroPoblado.objects.filter(
        centro_poblado__procesos_centros__bloqueado=True
    ).select_related(
        'proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'lista_ganadora'
    ).order_by('centro_poblado__distrito__nombre', 'centro_poblado__nombre', '-lista_ganadora')

    if proceso_id:
        try:
            raw_resultados = raw_resultados.filter(proceso_id=int(proceso_id))
        except ValueError:
            pass

    if distrito_id:
        try:
            raw_resultados = raw_resultados.filter(centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass

    if query:
        raw_resultados = raw_resultados.filter(
            Q(centro_poblado__nombre__icontains=query) |
            Q(centro_poblado__ubigeo__icontains=query) |
            Q(centro_poblado__distrito__nombre__icontains=query) |
            Q(lista_ganadora__nombre__icontains=query)
        )

    seen_cp = set()
    resultados = []
    for r in raw_resultados:
        cp_id = r.centro_poblado_id
        if cp_id not in seen_cp:
            seen_cp.add(cp_id)
            cp = r.centro_poblado
            proc_electoral = r.proceso

            mesas_cp = cp.mesas.all()
            if proc_electoral:
                mesas_cp = mesas_cp.filter(votaciones__proceso_electoral=proc_electoral)

            total_electores = sum(m.electores_habiles for m in mesas_cp)
            if total_electores == 0 and cp.documento_padron and hasattr(cp.documento_padron, 'cantidad_electores') and cp.documento_padron.cantidad_electores > 0:
                total_electores = cp.documento_padron.cantidad_electores

            total_votos = 0
            for m in mesas_cp:
                v_val = VotacionPartido.objects.filter(mesa=m).aggregate(t=Sum('cantidad'))['t'] or 0
                vot = m.votaciones.filter(proceso_electoral=proc_electoral).first() if proc_electoral else m.votaciones.first()
                b = vot.voto_blanco if vot else 0
                n = vot.voto_nulo if vot else 0
                i = vot.voto_impugnado if vot else 0
                total_votos += v_val + b + n + i

            pct_part = round((total_votos / total_electores * 100), 2) if total_electores > 0 else 0.0

            r.calc_total_electores = total_electores if total_electores > 0 else '---'
            r.calc_total_votos = total_votos if total_votos > 0 else 0
            r.calc_pct_participacion = f"{pct_part:.2f}"

            resultados.append(r)

    proceso_selected = NombreProceso.objects.filter(pk=int(proceso_id)).first() if proceso_id and str(proceso_id).isdigit() else None

    return render(request, 'dashboard/consolidado_report_print.html', {
        'resultados': resultados,
        'total_count': len(resultados),
        'proceso_selected': proceso_selected,
        'fecha_impresion': datetime.now(),
    })

def consolidado_detail_report(request, pk):
    consolidado = resolve_consolidado(pk)
    if not consolidado:
        consolidado = get_object_or_404(
            ConsolidadoCentroPoblado.objects.select_related(
                'proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'lista_ganadora'
            ),
            pk=pk if str(pk).isdigit() else 0
        )
    centro = consolidado.centro_poblado
    proceso_electoral = consolidado.proceso
    proceso = proceso_electoral.proceso_centro_poblado.nombre_proceso if (proceso_electoral and proceso_electoral.proceso_centro_poblado) else NombreProceso.objects.first()

    if not centro.bloqueado:
        messages.warning(
            request,
            f'El informe consolidado de "{centro.nombre}" estará disponible una vez activada la casilla "🔒 Bloquear contenido (Proceso Finalizado)".'
        )
        if proceso and centro.distrito:
            return redirect('proceso_distrito_centro_detail', proceso_pk=proceso.id, distrito_pk=centro.distrito.id, pk=centro.id)
        return redirect('consolidado_report')

    mesas_qs = centro.mesas.all().filter(votaciones__proceso_electoral=proceso_electoral).order_by('num_mesa')

    partidos = list(PartidoPolitico.objects.filter(
        Q(proceso=proceso, centro_poblado=centro) |
        Q(centro_poblado=centro) |
        Q(votaciones_partidos__mesa__votaciones__proceso_electoral=proceso_electoral)
    ).distinct().prefetch_related('integrantes').order_by('id'))

    total_validos = sum(m.acta.votos_validos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_blancos = sum(m.acta.votos_blancos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_nulos = sum(m.acta.votos_nulos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_impugnados = sum(m.acta.votos_impugnados for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_votos = total_validos + total_blancos + total_nulos + total_impugnados

    pct_validos = f"{round((total_validos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_blancos = f"{round((total_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_nulos = f"{round((total_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_impugnados = f"{round((total_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    total_electores = sum(m.electores_habiles for m in mesas_qs)

    if cp_padron := getattr(centro, 'documento_padron', None):
        if hasattr(cp_padron, 'cantidad_electores') and cp_padron.cantidad_electores > 0:
            total_electores = cp_padron.cantidad_electores

    partidos_resultados = []
    for p in partidos:
        votos_p = VotacionPartido.objects.filter(
            mesa__votaciones__proceso_electoral=proceso_electoral,
            partidos_politicos=p
        ).aggregate(total=Sum('cantidad'))['total'] or 0

        porcentaje = (votos_p / total_votos * 100) if total_votos > 0 else 0
        integrantes = list(p.integrantes.all())

        partidos_resultados.append({
            'partido': p,
            'votos': votos_p,
            'porcentaje': round(porcentaje, 2),
            'porcentaje_str': f"{round(porcentaje, 2):.2f}",
            'integrantes': integrantes
        })

    pct_participacion = f"{round((total_votos / total_electores * 100), 2):.2f}" if total_electores > 0 else "0.00"

    mesas_list = list(mesas_qs)
    partidos_filas = []
    for p_res in partidos_resultados:
        p_obj = p_res['partido']
        votos_por_mesa = []
        for m in mesas_list:
            v_p = 0
            vp_obj = VotacionPartido.objects.filter(mesa=m, partidos_politicos=p_obj).first()
            if vp_obj:
                v_p = vp_obj.cantidad
            votos_por_mesa.append(v_p)

        partidos_filas.append({
            'partido': p_obj,
            'votos_mesas': votos_por_mesa,
            'total_partido': p_res['votos'],
            'porcentaje_str': p_res['porcentaje_str']
        })

    validos_mesas = []
    totales_mesas = []
    for m in mesas_list:
        v_val = VotacionPartido.objects.filter(mesa=m).aggregate(t=Sum('cantidad'))['t'] or 0
        b = m.acta.votos_blancos if (hasattr(m, 'acta') and m.acta) else 0
        n = m.acta.votos_nulos if (hasattr(m, 'acta') and m.acta) else 0
        i = m.acta.votos_impugnados if (hasattr(m, 'acta') and m.acta) else 0
        tot = v_val + b + n + i
        validos_mesas.append(v_val)
        totales_mesas.append(tot)

    blancos_mesas = [m.acta.votos_blancos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    nulos_mesas = [m.acta.votos_nulos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    impugnados_mesas = [m.acta.votos_impugnados if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]

    padron_doc = centro.documento_padron or centro.documentos_adicionales.filter(tipo='PADRON').first()

    return render(request, 'dashboard/consolidado_detail.html', {
        'consolidado': consolidado,
        'centro': centro,
        'proceso': proceso,
        'padron_doc': padron_doc,
        'mesas': mesas_list,
        'partidos_resultados': partidos_resultados,
        'partidos_filas': partidos_filas,
        'blancos_mesas': blancos_mesas,
        'nulos_mesas': nulos_mesas,
        'impugnados_mesas': impugnados_mesas,
        'validos_mesas': validos_mesas,
        'totales_mesas': totales_mesas,
        'total_validos': total_validos,
        'total_blancos': total_blancos,
        'total_nulos': total_nulos,
        'total_impugnados': total_impugnados,
        'total_votos': total_votos,
        'total_electores': total_electores,
        'pct_validos': pct_validos,
        'pct_blancos': pct_blancos,
        'pct_nulos': pct_nulos,
        'pct_impugnados': pct_impugnados,
        'pct_participacion': pct_participacion,
    })

def consolidado_detail_print(request, pk):
    consolidado = resolve_consolidado(pk)
    if not consolidado:
        consolidado = get_object_or_404(
            ConsolidadoCentroPoblado.objects.select_related(
                'proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'lista_ganadora'
            ),
            pk=pk if str(pk).isdigit() else 0
        )
    centro = consolidado.centro_poblado
    proceso_electoral = consolidado.proceso
    proceso = proceso_electoral.proceso_centro_poblado.nombre_proceso if (proceso_electoral and proceso_electoral.proceso_centro_poblado) else NombreProceso.objects.first()

    mesas_qs = centro.mesas.all().filter(votaciones__proceso_electoral=proceso_electoral).order_by('num_mesa')

    partidos = list(PartidoPolitico.objects.filter(
        Q(proceso=proceso, centro_poblado=centro) |
        Q(centro_poblado=centro) |
        Q(votaciones_partidos__mesa__votaciones__proceso_electoral=proceso_electoral)
    ).distinct().prefetch_related('integrantes').order_by('id'))

    total_validos = sum(m.acta.votos_validos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_blancos = sum(m.acta.votos_blancos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_nulos = sum(m.acta.votos_nulos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_impugnados = sum(m.acta.votos_impugnados for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_votos = total_validos + total_blancos + total_nulos + total_impugnados

    pct_validos = f"{round((total_validos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_blancos = f"{round((total_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_nulos = f"{round((total_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_impugnados = f"{round((total_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    total_electores = sum(m.electores_habiles for m in mesas_qs)

    if cp_padron := getattr(centro, 'documento_padron', None):
        if hasattr(cp_padron, 'cantidad_electores') and cp_padron.cantidad_electores > 0:
            total_electores = cp_padron.cantidad_electores

    partidos_resultados = []
    for p in partidos:
        votos_p = VotacionPartido.objects.filter(
            mesa__votaciones__proceso_electoral=proceso_electoral,
            partidos_politicos=p
        ).aggregate(total=Sum('cantidad'))['total'] or 0

        porcentaje = (votos_p / total_votos * 100) if total_votos > 0 else 0
        integrantes = list(p.integrantes.all())

        partidos_resultados.append({
            'partido': p,
            'votos': votos_p,
            'porcentaje': round(porcentaje, 2),
            'porcentaje_str': f"{round(porcentaje, 2):.2f}",
            'integrantes': integrantes
        })

    pct_participacion = f"{round((total_votos / total_electores * 100), 2):.2f}" if total_electores > 0 else "0.00"

    mesas_list = list(mesas_qs)
    partidos_filas = []
    for p_res in partidos_resultados:
        p_obj = p_res['partido']
        votos_por_mesa = []
        for m in mesas_list:
            v_p = 0
            vp_obj = VotacionPartido.objects.filter(mesa=m, partidos_politicos=p_obj).first()
            if vp_obj:
                v_p = vp_obj.cantidad
            votos_por_mesa.append(v_p)

        partidos_filas.append({
            'partido': p_obj,
            'votos_mesas': votos_por_mesa,
            'total_partido': p_res['votos'],
            'porcentaje_str': p_res['porcentaje_str']
        })

    validos_mesas = []
    totales_mesas = []
    for m in mesas_list:
        v_val = VotacionPartido.objects.filter(mesa=m).aggregate(t=Sum('cantidad'))['t'] or 0
        b = m.acta.votos_blancos if (hasattr(m, 'acta') and m.acta) else 0
        n = m.acta.votos_nulos if (hasattr(m, 'acta') and m.acta) else 0
        i = m.acta.votos_impugnados if (hasattr(m, 'acta') and m.acta) else 0
        tot = v_val + b + n + i
        validos_mesas.append(v_val)
        totales_mesas.append(tot)

    blancos_mesas = [m.acta.votos_blancos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    nulos_mesas = [m.acta.votos_nulos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    impugnados_mesas = [m.acta.votos_impugnados if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]

    return render(request, 'dashboard/consolidado_print.html', {
        'consolidado': consolidado,
        'centro': centro,
        'proceso': proceso,
        'mesas': mesas_list,
        'partidos_resultados': partidos_resultados,
        'partidos_filas': partidos_filas,
        'blancos_mesas': blancos_mesas,
        'nulos_mesas': nulos_mesas,
        'impugnados_mesas': impugnados_mesas,
        'validos_mesas': validos_mesas,
        'totales_mesas': totales_mesas,
        'total_validos': total_validos,
        'total_blancos': total_blancos,
        'total_nulos': total_nulos,
        'total_impugnados': total_impugnados,
        'total_votos': total_votos,
        'total_electores': total_electores,
        'pct_validos': pct_validos,
        'pct_blancos': pct_blancos,
        'pct_nulos': pct_nulos,
        'pct_impugnados': pct_impugnados,
        'pct_participacion': pct_participacion,
        'fecha_impresion': datetime.now(),
    })

def consolidado_update(request, pk):
    return redirect('consolidado_report')

def consolidado_delete(request, pk):
    obj = get_object_or_404(ConsolidadoCentroPoblado, pk=pk)
    if request.method == 'POST':
        log_audit(request, 'ELIMINACION', 'ConsolidadoCentroPoblado', pk, f"Eliminación de consolidado {obj.centro_poblado}")
        obj.delete()
        messages.success(request, 'Consolidado eliminado correctamente.')
    return redirect('consolidado_report')

def declarar_ganador_oficial(request, consolidado_id):
    if request.method == 'POST':
        consolidado = resolve_consolidado(consolidado_id)
        if not consolidado:
            consolidado = get_object_or_404(ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'proceso'), pk=consolidado_id if str(consolidado_id).isdigit() else 0)
        partido_id = request.POST.get('partido_id')
        num_resolucion = request.POST.get('resolucion_numero', '').strip()

        if partido_id:
            partido = get_object_or_404(PartidoPolitico, pk=int(partido_id))
            consolidado.lista_ganadora = partido
            consolidado.ganador_confirmado_oficial = True
            if num_resolucion:
                consolidado.resolucion_numero = num_resolucion
            consolidado.save()

            centro = consolidado.centro_poblado
            centro.bloqueado = True
            centro.save()

            log_audit(
                request, 'MODIFICACION', 'ConsolidadoCentroPoblado', consolidado.id,
                f"Declaración de Ganador Oficial por Resolución ONPE/MPH para {centro.nombre}: {partido.nombre} (Res. N° {num_resolucion or '---'})"
            )
            messages.success(request, f'Se declaró e inscribió oficialmente a "{partido.nombre}" como Ganador Definitivo por Resolución de Alcaldía / Homologación ONPE.')

        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('consolidado_detail_report', pk=consolidado.id)
    return redirect('consolidado_report')

def usuarios_list(request):
    if not request.user.is_superuser:
        raise PermissionDenied("Solo el superadministrador puede acceder a la gestión de usuarios y permisos.")

    if request.method == 'POST':
        admin_password = request.POST.get('admin_password', '').strip()
        is_valid_pwd = request.user.check_password(admin_password) if request.user.has_usable_password() else (admin_password == request.user.username)
        if not is_valid_pwd:
            messages.error(request, 'Contraseña de administrador incorrecta. Operación cancelada por seguridad.')
            return redirect('usuarios_list')

        action = request.POST.get('action_type', 'create_user')
        if action == 'create_user':
            username = request.POST.get('username', '').strip()
            email = request.POST.get('email', '').strip()
            password = request.POST.get('password', '').strip()
            can_add = request.POST.get('can_add') == 'on' or request.POST.get('can_add') == 'true'
            can_change = request.POST.get('can_change') == 'on' or request.POST.get('can_change') == 'true'
            can_delete = request.POST.get('can_delete') == 'on' or request.POST.get('can_delete') == 'true'
            can_view = request.POST.get('can_view') == 'on' or request.POST.get('can_view') == 'true'

            if username and password:
                if User.objects.filter(username=username).exists():
                    messages.error(request, f'El usuario "{username}" ya existe.')
                else:
                    user = User.objects.create_user(username=username, email=email, password=password)
                    assign_user_crud_permissions(user, can_add, can_change, can_delete, can_view)

                    permisos_str = []
                    if can_add: permisos_str.append("Registrar")
                    if can_change: permisos_str.append("Editar")
                    if can_delete: permisos_str.append("Eliminar")
                    if can_view: permisos_str.append("Ver")
                    permisos_desc = ", ".join(permisos_str) if permisos_str else "Ninguno"

                    log_audit(request, 'CREACION', 'User', user.id, f"Registro del usuario autorizado: {username} (Permisos asignados: {permisos_desc})")
                    messages.success(request, f'Usuario "{username}" registrado con autorizaciones CRUD personalizadas.')
            else:
                messages.error(request, 'Ingrese el nombre de usuario y la contraseña.')
        return redirect('usuarios_list')

    users = list(User.objects.filter(is_superuser=False).order_by('username'))

    c_total = RegistroAuditoria.objects.filter(accion='CREACION').count()
    user_c_list = []
    for u in users:
        cnt = RegistroAuditoria.objects.filter(usuario=u, accion='CREACION').count()
        pct = round(cnt / c_total * 100, 1) if c_total > 0 else 0.0
        user_c_list.append({'user': u, 'cnt': cnt, 'pct': pct})

    m_total = RegistroAuditoria.objects.filter(accion='MODIFICACION').count()
    user_m_list = []
    for u in users:
        cnt = RegistroAuditoria.objects.filter(usuario=u, accion='MODIFICACION').count()
        pct = round(cnt / m_total * 100, 1) if m_total > 0 else 0.0
        user_m_list.append({'user': u, 'cnt': cnt, 'pct': pct})

    e_total = RegistroAuditoria.objects.filter(accion='ELIMINACION').count()
    user_e_list = []
    for u in users:
        cnt = RegistroAuditoria.objects.filter(usuario=u, accion='ELIMINACION').count()
        pct = round(cnt / e_total * 100, 1) if e_total > 0 else 0.0
        user_e_list.append({'user': u, 'cnt': cnt, 'pct': pct})

    usuarios_actividad = []
    for u in users:
        u_c = RegistroAuditoria.objects.filter(usuario=u, accion='CREACION').count()
        u_m = RegistroAuditoria.objects.filter(usuario=u, accion='MODIFICACION').count()
        u_e = RegistroAuditoria.objects.filter(usuario=u, accion='ELIMINACION').count()

        perms = u.user_permissions.values_list('codename', flat=True)
        can_add = u.is_superuser or any('add_' in p for p in perms) or u.is_staff
        can_change = u.is_superuser or any('change_' in p for p in perms) or u.is_staff
        can_delete = u.is_superuser or any('delete_' in p for p in perms)
        can_view = True

        movimientos = RegistroAuditoria.objects.filter(usuario=u).order_by('-fecha_creacion')

        usuarios_actividad.append({
            'usuario': u,
            'can_add': can_add,
            'can_change': can_change,
            'can_delete': can_delete,
            'can_view': can_view,
            'creaciones': u_c,
            'modificaciones': u_m,
            'eliminaciones': u_e,
            'total_acciones': u_c + u_m + u_e,
            'movimientos': movimientos,
        })

    return render(request, 'dashboard/usuarios.html', {
        'usuarios_actividad': usuarios_actividad,
        'c_total': c_total,
        'm_total': m_total,
        'e_total': e_total,
        'user_c_list': user_c_list,
        'user_m_list': user_m_list,
        'user_e_list': user_e_list,
    })

def usuario_update(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied("Solo el superadministrador puede modificar usuarios y permisos.")
    user = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        admin_password = request.POST.get('admin_password', '').strip()
        is_valid_pwd = request.user.check_password(admin_password) if request.user.has_usable_password() else (admin_password == request.user.username)
        if not is_valid_pwd:
            messages.error(request, 'Contraseña de administrador incorrecta. Operación cancelada por seguridad.')
            return redirect('usuarios_list')

        username = request.POST.get('username', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '').strip()

        can_add = request.POST.get('can_add') == 'on' or request.POST.get('can_add') == 'true'
        can_change = request.POST.get('can_change') == 'on' or request.POST.get('can_change') == 'true'
        can_delete = request.POST.get('can_delete') == 'on' or request.POST.get('can_delete') == 'true'
        can_view = request.POST.get('can_view') == 'on' or request.POST.get('can_view') == 'true'

        if username:
            user.username = username
            user.email = email
            if password:
                user.set_password(password)
            user.save()
            assign_user_crud_permissions(user, can_add, can_change, can_delete, can_view)
            log_audit(request, 'MODIFICACION', 'User', user.id, f"Actualización de datos y permisos del usuario: {username}")
            messages.success(request, f'Autorizaciones del usuario "{username}" actualizadas correctamente.')
        else:
            messages.error(request, 'El nombre de usuario es obligatorio.')
    return redirect('usuarios_list')

def usuario_delete(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied("Solo el superadministrador puede eliminar usuarios.")
    user = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        admin_password = request.POST.get('admin_password', '').strip()
        is_valid_pwd = request.user.check_password(admin_password) if request.user.has_usable_password() else (admin_password == request.user.username)
        if not is_valid_pwd:
            messages.error(request, 'Contraseña de administrador incorrecta. Operación cancelada por seguridad.')
            return redirect('usuarios_list')

        if user == request.user:
            messages.error(request, 'No puedes eliminar tu propia cuenta de usuario activa.')
        else:
            uname = user.username
            user.delete()
            log_audit(request, 'ELIMINACION', 'User', pk, f"Baja / eliminación del usuario: {uname}")
            messages.success(request, f'Usuario "{uname}" eliminado correctamente.')
    return redirect('usuarios_list')

def grupo_update(request, pk):
    group = get_object_or_404(Group, pk=pk)
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            group.name = name
            group.save()
            log_audit(request, 'MODIFICACION', 'Group', group.id, f"Actualización de grupo: {name}")
            messages.success(request, f'Grupo "{name}" actualizado correctamente.')
        else:
            messages.error(request, 'El nombre del grupo es obligatorio.')
    return redirect('usuarios_list')

def grupo_delete(request, pk):
    group = get_object_or_404(Group, pk=pk)
    if request.method == 'POST':
        gname = group.name
        group.delete()
        log_audit(request, 'ELIMINACION', 'Group', pk, f"Eliminación de grupo: {gname}")
        messages.success(request, f'Grupo "{gname}" eliminado correctamente.')
    return redirect('usuarios_list')
