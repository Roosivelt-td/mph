import json
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.db.models import Count, Sum, Q
from django.contrib.auth.models import User, Group
from django.contrib.auth import logout, authenticate, login as auth_login, update_session_auth_hash
from django.contrib import messages

from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral
from apps.territorio.models import Provincia, Distrito, CentroPoblado, Documento, TipoDocumento
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista, TipoCargo
from apps.mesas.models import MesaElectoral, Mesa
from apps.actas.models import Votacion, VotacionPartido, ActaElectoral
from apps.resultados.models import ConsolidadoCentroPoblado
from apps.auditoria.models import RegistroAuditoria

from .utils import log_audit, assign_user_crud_permissions

def prueba_view(request):
    return render(request, 'prueba.html')

def dashboard_resumen(request):
    procesos = NombreProceso.objects.all().order_by('-fecha', '-id')
    proceso_id = request.GET.get('proceso_id')

    selected_proceso = None
    if proceso_id:
        try:
            selected_proceso = procesos.filter(pk=int(proceso_id)).first()
        except ValueError:
            pass

    if not selected_proceso and procesos.exists():
        selected_proceso = procesos.first()

    if selected_proceso:
        distritos_qs = Distrito.objects.filter(centros_poblados__procesos_centros__nombre_proceso=selected_proceso).distinct().select_related('provincia')
        centros_qs = CentroPoblado.objects.filter(distrito__in=distritos_qs).select_related('distrito')
        mesas_qs = MesaElectoral.objects.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=selected_proceso).distinct()

        total_centros = centros_qs.count()
        total_mesas = mesas_qs.count()

        actas_cargadas = sum(1 for m in mesas_qs if hasattr(m, 'acta') and m.acta and m.acta.documento_pdf)
        pct_actas = round((actas_cargadas / total_mesas * 100), 2) if total_mesas > 0 else 0.0

        total_validos = sum(m.acta.votos_validos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
        total_blancos = sum(m.acta.votos_blancos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
        total_nulos = sum(m.acta.votos_nulos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
        total_impugnados = sum(m.acta.votos_impugnados for m in mesas_qs if hasattr(m, 'acta') and m.acta)
        total_votos = total_validos + total_blancos + total_nulos + total_impugnados

        total_electores = sum(m.electores_habiles for m in mesas_qs)
        for cp in centros_qs:
            if padron := getattr(cp, 'documento_padron', None):
                if hasattr(padron, 'cantidad_electores') and padron.cantidad_electores > 0:
                    total_electores += padron.cantidad_electores - sum(m.electores_habiles for m in cp.mesas.all())

        pct_participacion = round((total_votos / total_electores * 100), 2) if total_electores > 0 else 0.0
        pct_validos = round((total_validos / total_votos * 100), 2) if total_votos > 0 else 0.0
        pct_blancos = round((total_blancos / total_votos * 100), 2) if total_votos > 0 else 0.0
        pct_nulos = round((total_nulos / total_votos * 100), 2) if total_votos > 0 else 0.0
        pct_impugnados = round((total_impugnados / total_votos * 100), 2) if total_votos > 0 else 0.0

        finalizados_count = sum(1 for cp in centros_qs if cp.bloqueado)
        pct_finalizados = round((finalizados_count / total_centros * 100), 1) if total_centros > 0 else 0.0

        partidos_qs = PartidoPolitico.objects.filter(proceso=selected_proceso).distinct()
        partidos_ranking = []
        for p in partidos_qs:
            v_p = VotacionPartido.objects.filter(
                mesa__votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=selected_proceso,
                partidos_politicos=p
            ).aggregate(total=Sum('cantidad'))['total'] or 0

            pct_p = round((v_p / total_votos * 100), 2) if total_votos > 0 else 0.0
            partidos_ranking.append({
                'partido': p,
                'votos': v_p,
                'porcentaje': pct_p,
                'porcentaje_str': f"{pct_p:.2f}"
            })

        partidos_ranking = sorted(partidos_ranking, key=lambda x: x['votos'], reverse=True)

        distritos_info = []
        distritos_validos_list = []
        distritos_blancos_nulos_list = []
        for d in distritos_qs:
            c_d = centros_qs.filter(distrito=d)
            m_d = mesas_qs.filter(votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado__distrito=d)
            actas_d = sum(1 for m in m_d if hasattr(m, 'acta') and m.acta and m.acta.documento_pdf)
            v_val = sum(m.acta.votos_validos for m in m_d if hasattr(m, 'acta') and m.acta)
            v_bn = sum((m.acta.votos_blancos + m.acta.votos_nulos) for m in m_d if hasattr(m, 'acta') and m.acta)
            distritos_validos_list.append(v_val)
            distritos_blancos_nulos_list.append(v_bn)

            distritos_info.append({
                'distrito': d,
                'total_centros': c_d.count(),
                'total_mesas': m_d.count(),
                'actas_cargadas': actas_d,
                'pct_avance': round((actas_d / m_d.count() * 100), 1) if m_d.count() > 0 else 0.0
            })

        top_ganadores_ranking = []
        for cp in centros_qs:
            mesas_cp = list(cp.mesas.all().filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=selected_proceso))
            v_realizados = sum((m.acta.votos_validos + m.acta.votos_blancos + m.acta.votos_nulos + m.acta.votos_impugnados) for m in mesas_cp if hasattr(m, 'acta') and m.acta)

            electores_cp = sum(m.electores_habiles for m in mesas_cp)
            if padron_cp := getattr(cp, 'documento_padron', None):
                if hasattr(padron_cp, 'cantidad_electores') and padron_cp.cantidad_electores > 0:
                    electores_cp = padron_cp.cantidad_electores

            partidos_cp = list(PartidoPolitico.objects.filter(
                Q(proceso=selected_proceso, centro_poblado=cp) |
                Q(centro_poblado=cp)
            ).distinct())

            top_p = None
            top_v = -1
            for party in partidos_cp:
                v_party = VotacionPartido.objects.filter(
                    mesa__votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado=cp,
                    mesa__votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=selected_proceso,
                    partidos_politicos=party
                ).aggregate(total=Sum('cantidad'))['total'] or 0
                if v_party > top_v:
                    top_v = v_party
                    top_p = party

            if top_p and top_v > 0 and v_realizados > 0:
                pct_ganador = round((top_v / v_realizados * 100), 2)
                top_ganadores_ranking.append({
                    'centro_poblado': cp,
                    'distrito': cp.distrito,
                    'partido': top_p,
                    'electores': electores_cp if electores_cp > 0 else '---',
                    'votos_realizados': v_realizados,
                    'votos_gano': top_v,
                    'porcentaje': pct_ganador,
                    'porcentaje_str': f"{pct_ganador:.2f}"
                })

        top_ganadores_ranking = sorted(top_ganadores_ranking, key=lambda x: x['porcentaje'], reverse=True)[:10]

        consolidados = ConsolidadoCentroPoblado.objects.filter(proceso__proceso_centro_poblado__nombre_proceso=selected_proceso).select_related('centro_poblado', 'centro_poblado__distrito', 'lista_ganadora')[:10]

        partidos_names_json = json.dumps([p['partido'].nombre for p in partidos_ranking])
        partidos_votos_json = json.dumps([p['votos'] for p in partidos_ranking])
        distritos_names_json = json.dumps([d['distrito'].nombre for d in distritos_info])
        distritos_avance_json = json.dumps([d['pct_avance'] for d in distritos_info])
        distritos_validos_json = json.dumps(distritos_validos_list)
        distritos_blancos_nulos_json = json.dumps(distritos_blancos_nulos_list)

        gauge_dashoffset = str(round(125.66 - (125.66 * float(pct_actas) / 100.0), 2))

        val_f = float(pct_validos)
        bl_f = float(pct_blancos)
        nu_f = float(pct_nulos)

        p1 = round(val_f, 2)
        p2 = round(val_f + bl_f, 2)
        p3 = round(val_f + bl_f + nu_f, 2)
        conic_gradient_css = f"conic-gradient(#10b981 0% {p1}%, #f59e0b {p1}% {p2}%, #ef4444 {p2}% {p3}%, #a855f7 {p3}% 100%)"

        pct_actas_half = round(float(pct_actas) / 2.0, 2)
        gauge_conic_css = f"conic-gradient(from 270deg, #2563eb 0% {pct_actas_half}%, #e2e8f0 {pct_actas_half}% 50%, transparent 50% 100%)"

    else:
        total_centros = 0
        total_mesas = 0
        actas_cargadas = 0
        pct_actas = 0.0
        total_votos = 0
        total_electores = 0
        total_validos = 0
        total_blancos = 0
        total_nulos = 0
        total_impugnados = 0
        pct_participacion = 0.0
        pct_validos = 0.0
        pct_blancos = 0.0
        pct_nulos = 0.0
        pct_impugnados = 0.0
        finalizados_count = 0
        pct_finalizados = 0.0
        gauge_dashoffset = "125.66"
        conic_gradient_css = "conic-gradient(#e2e8f0 0% 100%)"
        gauge_conic_css = "conic-gradient(from 270deg, #e2e8f0 0% 50%, transparent 50% 100%)"
        partidos_ranking = []
        top_ganadores_ranking = []
        distritos_info = []
        consolidados = []
        partidos_names_json = '[]'
        partidos_votos_json = '[]'
        distritos_names_json = '[]'
        distritos_avance_json = '[]'
        distritos_validos_json = '[]'
        distritos_blancos_nulos_json = '[]'

    return render(request, 'dashboard/resumen.html', {
        'procesos': procesos,
        'selected_proceso': selected_proceso,
        'total_centros': total_centros,
        'total_mesas': total_mesas,
        'actas_cargadas': actas_cargadas,
        'pct_actas': pct_actas,
        'gauge_dashoffset': gauge_dashoffset,
        'conic_gradient_css': conic_gradient_css,
        'gauge_conic_css': gauge_conic_css,
        'total_votos': total_votos,
        'total_electores': total_electores,
        'total_validos': total_validos,
        'total_blancos': total_blancos,
        'total_nulos': total_nulos,
        'total_impugnados': total_impugnados,
        'pct_participacion': pct_participacion,
        'pct_validos': pct_validos,
        'pct_blancos': pct_blancos,
        'pct_nulos': pct_nulos,
        'pct_impugnados': pct_impugnados,
        'finalizados_count': finalizados_count,
        'pct_finalizados': pct_finalizados,
        'partidos_ranking': partidos_ranking,
        'top_ganadores_ranking': top_ganadores_ranking,
        'distritos_info': distritos_info,
        'consolidados': consolidados,
        'partidos_names_json': partidos_names_json,
        'partidos_votos_json': partidos_votos_json,
        'distritos_names_json': distritos_names_json,
        'distritos_avance_json': distritos_avance_json,
        'distritos_validos_json': distritos_validos_json,
        'distritos_blancos_nulos_json': distritos_blancos_nulos_json,
        'ultimas_auditorias': RegistroAuditoria.objects.all().select_related('usuario').order_by('-fecha_creacion')[:5],
    })

def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard_resumen')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            auth_login(request, user)
            messages.success(request, f"¡Bienvenido, {user.username}! Sesión iniciada correctamente.")
            next_url = request.GET.get('next', 'dashboard_resumen')
            return redirect(next_url)
        else:
            messages.error(request, "Credenciales incorrectas o usuario inactivo. Por favor, verifique sus datos.")

    return render(request, 'dashboard/login.html')

def custom_logout(request):
    logout(request)
    messages.info(request, "Has cerrado sesión correctamente.")
    return redirect('login')

def auditoria_list(request):
    query = request.GET.get('q', '')
    user_id = request.GET.get('usuario_id', '') or request.GET.get('usuario', '')

    registros = RegistroAuditoria.objects.select_related('usuario').all()

    if user_id:
        if str(user_id).isdigit():
            registros = registros.filter(usuario_id=int(user_id))
        else:
            registros = registros.filter(usuario__username__icontains=user_id)

    if query:
        registros = registros.filter(modelo__icontains=query) | registros.filter(detalles__icontains=query) | registros.filter(accion__icontains=query)

    paginator = Paginator(registros, 15)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    for r in page_obj:
        obj_id = r.objeto_id
        modelo = r.modelo
        entidad_fmt = modelo
        if obj_id and str(obj_id).isdigit():
            pk_val = int(obj_id)
            if modelo == 'CentroPoblado':
                cp = CentroPoblado.objects.filter(pk=pk_val).first()
                if cp: entidad_fmt = f"CentroPoblado ({cp.nombre})"
            elif modelo == 'Distrito':
                d = Distrito.objects.filter(pk=pk_val).first()
                if d: entidad_fmt = f"Distrito ({d.nombre})"
            elif modelo == 'Provincia':
                p = Provincia.objects.filter(pk=pk_val).first()
                if p: entidad_fmt = f"Provincia ({p.nombre})"
            elif modelo == 'ProcesoElectoral':
                pr = ProcesoElectoral.objects.filter(pk=pk_val).first()
                if pr:
                    pr_nombre = pr.proceso_centro_poblado.nombre if (pr.proceso_centro_poblado and hasattr(pr.proceso_centro_poblado, 'nombre')) else f"Proceso #{pr.id}"
                    entidad_fmt = f"ProcesoElectoral ({pr_nombre})"
            elif modelo == 'PartidoPolitico':
                pt = PartidoPolitico.objects.filter(pk=pk_val).first()
                if pt: entidad_fmt = f"PartidoPolitico ({pt.nombre})"
            elif modelo == 'MesaElectoral':
                m = MesaElectoral.objects.select_related('centro_poblado').filter(pk=pk_val).first()
                if m: entidad_fmt = f"MesaElectoral (Mesa N° {m.numero_mesa} - {m.centro_poblado.nombre})"
            elif modelo == 'ActaElectoral':
                acta = ActaElectoral.objects.select_related('mesa', 'mesa__centro_poblado').filter(pk=pk_val).first()
                if acta: entidad_fmt = f"ActaElectoral (Mesa N° {acta.mesa.numero_mesa} - {acta.mesa.centro_poblado.nombre})"
            elif modelo in ['ResolucionAlcaldia', 'ReporteOCROS', 'ConsolidadoCentroPoblado']:
                c = ConsolidadoCentroPoblado.objects.select_related('centro_poblado').filter(pk=pk_val).first()
                if c: entidad_fmt = f"{modelo} ({c.centro_poblado.nombre})"
            elif modelo == 'User':
                u = User.objects.filter(pk=pk_val).first()
                if u: entidad_fmt = f"Usuario ({u.username})"
            elif modelo == 'Group':
                g = Group.objects.filter(pk=pk_val).first()
                if g: entidad_fmt = f"Grupo ({g.name})"
        elif obj_id and not str(obj_id).isdigit():
            entidad_fmt = f"{modelo} ({obj_id})"

        r.entidad_nombre = entidad_fmt

    usuarios_all = User.objects.all()

    return render(request, 'dashboard/auditoria.html', {
        'page_obj': page_obj,
        'query': query,
        'selected_usuario_id': user_id,
        'usuarios_all': usuarios_all
    })

def perfil_usuario(request):
    if not request.user.is_authenticated:
        return redirect('login')
    user = request.user
    if request.method == 'POST' and user:
        username = request.POST.get('username', '').strip()
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '').strip()

        if username:
            if User.objects.filter(username=username).exclude(pk=user.pk).exists():
                messages.error(request, f'El nombre de usuario "{username}" ya está registrado en otra cuenta.')
            else:
                user.username = username
                user.email = email
                if password:
                    user.set_password(password)
                    update_session_auth_hash(request, user)
                user.save()

                log_audit(request, 'MODIFICACION', 'User', user.id, f"Actualización de Perfil de usuario: {username}")
                messages.success(request, 'Su perfil de usuario y contraseña han sido actualizados correctamente.')
                return redirect('perfil_usuario')

    movimientos_propios = RegistroAuditoria.objects.filter(usuario=user).order_by('-fecha_creacion')[:5] if user else []
    c_count = RegistroAuditoria.objects.filter(usuario=user, accion='CREACION').count() if user else 0
    m_count = RegistroAuditoria.objects.filter(usuario=user, accion='MODIFICACION').count() if user else 0
    e_count = RegistroAuditoria.objects.filter(usuario=user, accion='ELIMINACION').count() if user else 0

    perms = user.user_permissions.values_list('codename', flat=True) if user else []
    can_add = user.is_superuser or any('add_' in p for p in perms) or user.is_staff if user else True
    can_change = user.is_superuser or any('change_' in p for p in perms) or user.is_staff if user else True
    can_delete = user.is_superuser or any('delete_' in p for p in perms) if user else False
    can_view = True

    return render(request, 'dashboard/perfil_usuario.html', {
        'user_obj': user,
        'movimientos_propios': movimientos_propios,
        'c_count': c_count,
        'm_count': m_count,
        'e_count': e_count,
        'can_add': can_add,
        'can_change': can_change,
        'can_delete': can_delete,
        'can_view': can_view,
    })

def custom_404(request, exception):
    return render(request, '404.html', status=404)

def custom_403(request, exception):
    return render(request, '403.html', status=403)

def custom_500(request):
    return render(request, '500.html', status=500)
