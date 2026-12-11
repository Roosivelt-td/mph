import json
import io
import re
from pypdf import PdfWriter, PdfReader
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils.text import slugify
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum, Q, Subquery, OuterRef, IntegerField, Max
from django.db.models.functions import Cast
from django.template.loader import render_to_string
from django.http import JsonResponse, HttpResponse
from apps.elecciones.models import ProcesoElectoral
from apps.territorio.models import Provincia, Distrito, CentroPoblado, DocumentoElectoral
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista
from apps.mesas.models import MesaElectoral
from apps.actas.models import ActaElectoral, VotoPartidoMesa, get_upload_path_acta
from apps.resultados.models import ConsolidadoCentroPoblado
from apps.auditoria.models import RegistroAuditoria
from django.contrib.auth.models import User, Group
from django.contrib.auth import logout, authenticate, login as auth_login
from django.contrib import messages

def is_valid_name(text):
    if not text:
        return False
    return bool(re.match(r'^[a-zA-ZáéíóúÁÉÍÓÚñÑ\s]+$', text.strip()))

def is_valid_dni(dni):
    if not dni:
        return True
    dni_str = str(dni).strip()
    return dni_str.isdigit() and len(dni_str) == 8

def parse_user_agent(ua_string):
    if not ua_string:
        return "Desconocido"
    so = "Desconocido"
    if "Windows NT 10" in ua_string or "Windows NT 11" in ua_string or "Windows" in ua_string:
        so = "Windows"
    elif "Macintosh" in ua_string or "Mac OS X" in ua_string:
        so = "macOS"
    elif "Android" in ua_string:
        so = "Android"
    elif "iPhone" in ua_string or "iPad" in ua_string:
        so = "iOS"
    elif "Linux" in ua_string:
        so = "Linux"

    navegador = "Navegador web"
    if "Firefox" in ua_string:
        navegador = "Firefox"
    elif "Edg/" in ua_string:
        navegador = "Edge"
    elif "Chrome" in ua_string:
        navegador = "Chrome"
    elif "Safari" in ua_string:
        navegador = "Safari"

    return f"{so} / {navegador}"

def log_audit(request, accion, modelo, objeto_id, detalles):
    try:
        user = request.user if request.user.is_authenticated else None

        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR')

        ua_string = request.META.get('HTTP_USER_AGENT', '')
        navegador_so = parse_user_agent(ua_string)

        RegistroAuditoria.objects.create(
            usuario=user,
            accion=accion,
            modelo=modelo,
            objeto_id=str(objeto_id),
            detalles=detalles,
            direccion_ip=ip,
            navegador_so=navegador_so
        )
    except Exception as e:
        print(f"Audit log error: {e}")

def dashboard_resumen(request):
    procesos = ProcesoElectoral.objects.all().order_by('-fecha_eleccion', '-id')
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
        distritos_qs = selected_proceso.distritos.all().select_related('provincia')
        centros_qs = CentroPoblado.objects.filter(distrito__in=distritos_qs).select_related('distrito')
        mesas_qs = MesaElectoral.objects.filter(proceso=selected_proceso).select_related('acta')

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
                if padron.cantidad_electores > 0:
                    total_electores += padron.cantidad_electores - sum(m.electores_habiles for m in cp.mesas.filter(proceso=selected_proceso))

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
            v_p = VotoPartidoMesa.objects.filter(
                acta__mesa__proceso=selected_proceso,
                partido=p
            ).aggregate(total=Sum('votos'))['total'] or 0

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
            m_d = mesas_qs.filter(centro_poblado__distrito=d)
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
            mesas_cp = list(cp.mesas.filter(proceso=selected_proceso).select_related('acta'))
            v_realizados = sum((m.acta.votos_validos + m.acta.votos_blancos + m.acta.votos_nulos + m.acta.votos_impugnados) for m in mesas_cp if hasattr(m, 'acta') and m.acta)

            electores_cp = sum(m.electores_habiles for m in mesas_cp)
            if padron_cp := getattr(cp, 'documento_padron', None):
                if padron_cp.cantidad_electores > 0:
                    electores_cp = padron_cp.cantidad_electores

            partidos_cp = list(PartidoPolitico.objects.filter(
                Q(proceso=selected_proceso, centro_poblado=cp) |
                Q(integrantes__proceso=selected_proceso, integrantes__centro_poblado=cp)
            ).distinct())

            top_p = None
            top_v = -1
            for party in partidos_cp:
                v_party = VotoPartidoMesa.objects.filter(
                    acta__mesa__centro_poblado=cp,
                    acta__mesa__proceso=selected_proceso,
                    partido=party
                ).aggregate(total=Sum('votos'))['total'] or 0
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

        consolidados = ConsolidadoCentroPoblado.objects.filter(proceso=selected_proceso).select_related('centro_poblado', 'centro_poblado__distrito', 'lista_ganadora')[:10]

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

        # CSS Conic Gradients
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

# --- PROCESOS ELECTORALES (CRUD, Modals, Pagination, Search, Sort & Audit) ---
def procesos_list(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            departamento = request.POST.get('departamento', 'Ayacucho')
            municipalidad_provincial_id = request.POST.get('municipalidad_provincial_id')
            descripcion = request.POST.get('descripcion', '')
            fecha_eleccion = request.POST.get('fecha_eleccion')
            estado = request.POST.get('estado', 'Planificado')

            if nombre and municipalidad_provincial_id and fecha_eleccion:
                provincia = Provincia.objects.get(pk=int(municipalidad_provincial_id))
                proceso = ProcesoElectoral.objects.create(
                    nombre=nombre.strip(),
                    departamento=departamento.strip(),
                    municipalidad_provincial=provincia,
                    descripcion=descripcion.strip(),
                    fecha_eleccion=fecha_eleccion,
                    estado=estado
                )
                log_audit(request, 'CREACION', 'ProcesoElectoral', proceso.id, f"Registro del proceso electoral: {nombre} ({estado})")
                messages.success(request, 'Proceso electoral registrado correctamente.')
            else:
                messages.error(request, 'Complete todos los campos obligatorios del proceso electoral.')
        except Exception as e:
            messages.error(request, f'Error al registrar el proceso electoral: {str(e)}')
        return redirect('procesos_list')

    query = request.GET.get('q', '')
    sort_by = request.GET.get('sort', '-fecha_eleccion')

    procesos = ProcesoElectoral.objects.select_related('municipalidad_provincial').all()
    if query:
        procesos = procesos.filter(nombre__icontains=query) | procesos.filter(departamento__icontains=query) | procesos.filter(estado__icontains=query)

    if sort_by in ['nombre', '-nombre', 'fecha_eleccion', '-fecha_eleccion', 'estado', '-estado']:
        procesos = procesos.order_by(sort_by)
    else:
        procesos = procesos.order_by('-fecha_eleccion')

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
    proceso = resolve_proceso(pk)
    if not proceso:
        proceso = get_object_or_404(ProcesoElectoral, pk=pk) if str(pk).isdigit() else get_object_or_404(ProcesoElectoral, nombre__icontains=str(pk).replace('_', ' '))
    distritos_participantes = proceso.distritos.prefetch_related('centros_poblados').all()
    distritos_disponibles = Distrito.objects.filter(provincia=proceso.municipalidad_provincial)
    return render(request, 'dashboard/proceso_detail.html', {
        'proceso': proceso,
        'distritos': distritos_participantes,
        'distritos_disponibles': distritos_disponibles
    })

def proceso_distritos_assign(request, pk):
    proceso = get_object_or_404(ProcesoElectoral, pk=pk)
    if request.method == 'POST':
        distritos_ids = request.POST.getlist('distritos_ids')
        proceso.distritos.set(distritos_ids)
        proceso.save()
        log_audit(request, 'MODIFICACION', 'ProcesoElectoral', proceso.id, f"Actualización de distritos participantes en proceso: {proceso.nombre}")
        messages.success(request, 'Distritos participantes actualizados correctamente.')
    return redirect('proceso_detail', pk=pk)

def distrito_centros_list(request, proceso_pk, distrito_pk):
    proceso = resolve_proceso(proceso_pk)
    if not proceso:
        proceso = get_object_or_404(ProcesoElectoral, pk=proceso_pk) if str(proceso_pk).isdigit() else get_object_or_404(ProcesoElectoral, nombre__icontains=str(proceso_pk).replace('_', ' '))

    distrito = resolve_distrito(distrito_pk)
    if not distrito:
        distrito = get_object_or_404(Distrito, pk=distrito_pk) if str(distrito_pk).isdigit() else get_object_or_404(Distrito, nombre__icontains=str(distrito_pk).replace('_', ' '))

    centros_disponibles = CentroPoblado.objects.filter(distrito=distrito)
    centros_habilitados = proceso.centros_poblados.filter(distrito=distrito).annotate(
        mesas_count=Count('mesas', filter=Q(mesas__proceso=proceso), distinct=True),
        total_electores=Subquery(
            MesaElectoral.objects.filter(
                centro_poblado=OuterRef('pk'),
                proceso=proceso
            ).values('centro_poblado').annotate(
                total=Sum('electores_habiles')
            ).values('total'),
            output_field=IntegerField()
        ),
        partidos_count=Count('partidos', filter=Q(partidos__proceso=proceso), distinct=True)
    )

    query = request.GET.get('q', '')
    if query:
        centros_habilitados = centros_habilitados.filter(nombre__icontains=query) | centros_habilitados.filter(ubigeo__icontains=query)

    paginator = Paginator(centros_habilitados, 9)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    for cp in page_obj:
        mesas_qs = MesaElectoral.objects.filter(centro_poblado=cp, proceso=proceso).select_related('acta')

        t_electores = 0
        t_validos = 0
        t_blancos = 0
        t_nulos = 0
        t_impugnados = 0

        for m in mesas_qs:
            t_electores += m.electores_habiles or 0
            if hasattr(m, 'acta') and m.acta:
                t_validos += m.acta.votos_validos or 0
                t_blancos += m.acta.votos_blancos or 0
                t_nulos += m.acta.votos_nulos or 0
                t_impugnados += m.acta.votos_impugnados or 0

        if t_electores == 0 and cp.documento_padron:
            t_electores = cp.documento_padron.cantidad_electores or 0

        t_votos = t_validos + t_blancos + t_nulos + t_impugnados
        pct_part = (t_votos / t_electores * 100) if t_electores > 0 else 0

        ganador_info = None
        partidos_list = list(PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=cp) |
            Q(integrantes__proceso=proceso, integrantes__centro_poblado=cp)
        ).distinct())

        if partidos_list and t_votos > 0:
            top_partido = None
            top_votos = -1
            for p in partidos_list:
                v_p = VotoPartidoMesa.objects.filter(
                    acta__mesa__centro_poblado=cp,
                    acta__mesa__proceso=proceso,
                    partido=p
                ).aggregate(total=Sum('votos'))['total'] or 0
                if v_p > top_votos:
                    top_votos = v_p
                    top_partido = p
            if top_partido and top_votos > 0:
                pct_ganador = (top_votos / t_votos * 100) if t_votos > 0 else 0
                ganador_info = {
                    'nombre': top_partido.nombre,
                    'siglas': top_partido.siglas or '',
                    'votos': top_votos,
                    'porcentaje_str': f"{pct_ganador:.2f}"
                }

        partidos_resultados_list = []
        for p in partidos_list:
            v_p = VotoPartidoMesa.objects.filter(
                acta__mesa__centro_poblado=cp,
                acta__mesa__proceso=proceso,
                partido=p
            ).aggregate(total=Sum('votos'))['total'] or 0
            pct_p = (v_p / t_votos * 100) if t_votos > 0 else 0
            partidos_resultados_list.append({
                'id': str(p.id),
                'nombre': p.nombre,
                'siglas': p.siglas or '',
                'logo_url': p.logo.url if p.logo else '',
                'votos': v_p,
                'porcentaje_str': f"{pct_p:.2f}",
                'is_winner': False
            })
        partidos_resultados_list.sort(key=lambda x: x['votos'], reverse=True)

        if partidos_resultados_list and partidos_resultados_list[0]['votos'] > 0:
            partidos_resultados_list[0]['is_winner'] = True

        if cp.bloqueado:
            estado_label = 'Terminada'
            estado_badge_class = 'bg-emerald-100 text-emerald-900 border border-emerald-300 font-extrabold'
            estado_text = 'terminada'
        elif cp.mesas_count > 0 or cp.partidos_count > 0 or t_votos > 0:
            estado_label = 'En proceso'
            estado_badge_class = 'bg-amber-100 text-amber-900 border border-amber-300 font-bold'
            estado_text = 'en proceso'
        else:
            estado_label = 'Habilitada'
            estado_badge_class = 'text-emerald-600 font-medium'
            estado_text = 'habilitada'

        card_class = 'bg-white border-gray-200 shadow-xs hover:shadow-md'

        mesas_actas_list = []
        for m in mesas_qs:
            acta_url = m.acta.documento_pdf.url if (hasattr(m, 'acta') and m.acta and m.acta.documento_pdf) else None
            mesas_actas_list.append({
                'numero_mesa': m.numero_mesa,
                'electores': m.electores_habiles,
                'votos': m.acta.total_votos if (hasattr(m, 'acta') and m.acta) else 0,
                'acta_pdf_url': acta_url
            })

        padron_url = cp.documento_padron.archivo.url if (cp.documento_padron and cp.documento_padron.archivo) else None
        acta_completa_url = cp.documento_acta_completa.archivo.url if (cp.documento_acta_completa and cp.documento_acta_completa.archivo) else None

        cp.calc_electores = t_electores
        cp.calc_total_votos = t_votos
        cp.calc_validos = t_validos
        cp.calc_blancos = t_blancos
        cp.calc_nulos = t_nulos
        cp.calc_impugnados = t_impugnados
        cp.calc_pct_participacion = f"{pct_part:.2f}"
        cp.calc_ganador = ganador_info
        cp.estado_label = estado_label
        cp.estado_badge_class = estado_badge_class
        cp.estado_text = estado_text
        cp.card_class = card_class
        cp.acta_completa_url = acta_completa_url
        cp.padron_url = padron_url

        cp_modal_data = {
            'id': str(cp.id),
            'nombre': cp.nombre,
            'distrito': distrito.nombre,
            'ubigeo': cp.ubigeo or '--',
            'electores': t_electores,
            'total_votos': t_votos,
            'validos': t_validos,
            'blancos': t_blancos,
            'nulos': t_nulos,
            'impugnados': t_impugnados,
            'pct_participacion': f"{pct_part:.2f}",
            'acta_pdf': acta_completa_url or '',
            'padron_pdf': padron_url or '',
            'consolidado_pdf': f"/procesos/{proceso.id}/distrito/{distrito.id}/centros-poblados/{cp.id}/consolidar-pdf/",
            'detail_url': f"/procesos/{proceso.id}/distrito/{distrito.id}/centros-poblados/{cp.id}/",
            'partidos': partidos_resultados_list,
            'mesas': mesas_actas_list
        }
        cp.cp_data_json = json.dumps(cp_modal_data)

    centros_habilitados_ids = list(proceso.centros_poblados.filter(distrito=distrito).values_list('id', flat=True))

    return render(request, 'dashboard/distrito_centros.html', {
        'proceso': proceso,
        'distrito': distrito,
        'page_obj': page_obj,
        'centros_disponibles': centros_disponibles,
        'centros_habilitados_ids': centros_habilitados_ids,
        'query': query
    })

def proceso_centros_assign(request, proceso_pk, distrito_pk):
    proceso = get_object_or_404(ProcesoElectoral, pk=proceso_pk)
    distrito = get_object_or_404(Distrito, pk=distrito_pk)
    if request.method == 'POST':
        centros_ids = request.POST.getlist('centros_ids')
        centros_del_distrito = list(CentroPoblado.objects.filter(distrito=distrito).values_list('id', flat=True))
        proceso.centros_poblados.remove(*centros_del_distrito)
        if centros_ids:
            proceso.centros_poblados.add(*[int(cid) for cid in centros_ids])
        proceso.save()
        log_audit(request, 'MODIFICACION', 'ProcesoElectoral', proceso.id, f"Actualización de centros poblados participantes en distrito {distrito.nombre} para proceso: {proceso.nombre}")
        messages.success(request, f'Centros poblados habilitados correctamente para el distrito de {distrito.nombre}.')
    return redirect('distrito_centros_list', proceso_pk=proceso_pk, distrito_pk=distrito_pk)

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

# --- PROVINCIAS & DISTRITOS (PostgreSQL CRUD via Modals, Pagination & Sorting) ---
def provincia_create(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            departamento = request.POST.get('departamento', 'Ayacucho')
            if nombre and is_valid_name(nombre):
                provincia, created = Provincia.objects.get_or_create(
                    nombre=nombre.strip(),
                    defaults={'departamento': departamento.strip() if departamento else 'Ayacucho'}
                )
                if created:
                    log_audit(request, 'CREACION', 'Provincia', provincia.id, f"Registro de la provincia: {nombre} ({departamento})")
                    messages.success(request, f'Provincia "{nombre}" registrada correctamente.')
                else:
                    messages.info(request, f'La provincia "{nombre}" ya se encontraba registrada.')
            else:
                messages.error(request, 'Ingrese un nombre de provincia válido (solo letras).')
        except Exception as e:
            messages.error(request, f'Error al registrar la provincia: {str(e)}')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('distritos_list')

def distritos_list(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            provincia_id = request.POST.get('provincia_id')
            if nombre and is_valid_name(nombre) and provincia_id:
                provincia = Provincia.objects.get(pk=int(provincia_id))
                distrito = Distrito.objects.create(provincia=provincia, nombre=nombre.strip())
                log_audit(request, 'CREACION', 'Distrito', distrito.id, f"Registro del distrito: {nombre} ({provincia.nombre})")
                messages.success(request, 'Distrito registrado correctamente.')
            else:
                messages.error(request, 'Complete un nombre de distrito válido (solo letras) y seleccione la provincia.')
        except Exception as e:
            messages.error(request, f'Error al registrar el distrito: {str(e)}')
        return redirect('distritos_list')

    query = request.GET.get('q', '')
    sort_by = request.GET.get('sort', 'nombre')

    distritos = Distrito.objects.select_related('provincia').all()
    if query:
        distritos = distritos.filter(nombre__icontains=query) | distritos.filter(provincia__nombre__icontains=query)

    if sort_by in ['nombre', '-nombre', 'provincia__nombre', '-provincia__nombre']:
        distritos = distritos.order_by(sort_by)
    else:
        distritos = distritos.order_by('nombre')

    paginator = Paginator(distritos, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    provincias = Provincia.objects.all()
    return render(request, 'dashboard/distritos.html', {
        'page_obj': page_obj,
        'provincias': provincias,
        'query': query,
        'sort': sort_by
    })

def distrito_update(request, pk):
    if request.method == 'POST':
        try:
            distrito = Distrito.objects.get(pk=pk)
            nombre = request.POST.get('nombre')
            provincia_id = request.POST.get('provincia_id')
            if nombre and is_valid_name(nombre) and provincia_id:
                provincia = Provincia.objects.get(pk=int(provincia_id))
                distrito.nombre = nombre.strip()
                distrito.provincia = provincia
                distrito.save()
                log_audit(request, 'MODIFICACION', 'Distrito', distrito.id, f"Actualización del distrito: {nombre}")
                messages.success(request, 'Distrito actualizado correctamente.')
            else:
                messages.error(request, 'Complete un nombre de distrito válido (solo letras) y seleccione la provincia.')
        except Exception as e:
            messages.error(request, f'Error al actualizar el distrito: {str(e)}')
    return redirect('distritos_list')

def distrito_delete(request, pk):
    if request.method == 'POST':
        try:
            distrito = Distrito.objects.get(pk=pk)
            nombre = distrito.nombre
            cp_count = distrito.centros_poblados.count()

            # Protective check: Require deleting associated Centros Poblados first
            if cp_count > 0:
                messages.error(
                    request,
                    f'No se puede eliminar el distrito "{nombre}" porque aún tiene {cp_count} centro(s) poblado(s) registrado(s). '
                    f'Primero debe eliminar los centros poblados pertenecientes a este distrito.'
                )
            else:
                distrito.delete()
                log_audit(request, 'ELIMINACION', 'Distrito', pk, f"Eliminación del distrito: {nombre}")
                messages.success(request, f'Distrito "{nombre}" eliminado correctamente.')
        except Exception as e:
            messages.error(request, f'Error al eliminar el distrito: {str(e)}')
    return redirect('distritos_list')

# --- CENTROS POBLADOS (PostgreSQL CRUD via Modals, Pagination, Sorting & District Filter) ---
def centros_poblados_list(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            distrito_id = request.POST.get('distrito_id')
            ubigeo = request.POST.get('ubigeo', '')
            if nombre and is_valid_name(nombre) and distrito_id:
                distrito = Distrito.objects.get(pk=int(distrito_id))
                cp = CentroPoblado.objects.create(distrito=distrito, nombre=nombre.strip(), ubigeo=ubigeo.strip())
                log_audit(request, 'CREACION', 'CentroPoblado', cp.id, f"Registro del centro poblado: {nombre} (Distrito: {distrito.nombre})")
                messages.success(request, 'Centro poblado registrado correctamente.')
            else:
                messages.error(request, 'Complete un nombre de centro poblado válido (solo letras) y el distrito.')
        except Exception as e:
            messages.error(request, f'Error al registrar el centro poblado: {str(e)}')
        return redirect('centros_poblados_list')

    query = request.GET.get('q', '')
    distrito_filter = request.GET.get('distrito', '')
    sort_by = request.GET.get('sort', 'nombre')

    centros = CentroPoblado.objects.select_related('distrito', 'distrito__provincia').all()
    if query:
        centros = centros.filter(nombre__icontains=query) | centros.filter(ubigeo__icontains=query)
    if distrito_filter:
        centros = centros.filter(distrito_id=distrito_filter)

    if sort_by in ['nombre', '-nombre', 'distrito__nombre', '-distrito__nombre', 'ubigeo', '-ubigeo']:
        centros = centros.order_by(sort_by)
    else:
        centros = centros.order_by('nombre')

    paginator = Paginator(centros, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    distritos = Distrito.objects.select_related('provincia').all()
    provincias = Provincia.objects.all()
    return render(request, 'dashboard/centros_poblados.html', {
        'page_obj': page_obj,
        'distritos': distritos,
        'provincias': provincias,
        'query': query,
        'distrito_filter': distrito_filter,
        'sort': sort_by
    })

def auto_consolidar_pdf_centro(centro, proceso=None):
    if not proceso:
        proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()

    mesas_qs = MesaElectoral.objects.filter(centro_poblado=centro).select_related('acta').annotate(mesa_int=Cast('numero_mesa', IntegerField())).order_by('mesa_int', 'numero_mesa')
    if proceso:
        mesas_qs = mesas_qs.filter(proceso=proceso)

    pdf_merger = PdfWriter()
    added_count = 0

    if centro.documento_padron and centro.documento_padron.archivo:
        try:
            centro.documento_padron.archivo.open('rb')
            padron_bytes = centro.documento_padron.archivo.read()
            pdf_reader = PdfReader(io.BytesIO(padron_bytes))
            pdf_merger.append(pdf_reader)
            added_count += 1
        except Exception as err:
            print(f"Error reading padron pdf: {err}")

    for m in mesas_qs:
        acta_obj = getattr(m, 'acta', None)
        if acta_obj and acta_obj.documento_pdf:
            try:
                acta_obj.documento_pdf.open('rb')
                acta_bytes = acta_obj.documento_pdf.read()
                pdf_reader = PdfReader(io.BytesIO(acta_bytes))
                pdf_merger.append(pdf_reader)
                added_count += 1
            except Exception as err:
                print(f"Error reading mesa {m.numero_mesa} pdf: {err}")

    if added_count > 0:
        output_stream = io.BytesIO()
        pdf_merger.write(output_stream)
        output_stream.seek(0)
        merged_bytes = output_stream.getvalue()

        prov_slug = slugify(centro.distrito.provincia.nombre).replace('-', '_').upper() if (centro.distrito and centro.distrito.provincia) else 'PROVINCIA'
        dist_slug = slugify(centro.distrito.nombre).replace('-', '_').upper() if centro.distrito else 'DISTRITO'
        centro_slug = slugify(centro.nombre).replace('-', '_').upper()
        filename = f"{dist_slug}-{centro_slug}-acta_consolidada.pdf"
        target_path = f"documento/{prov_slug}/{dist_slug}/{centro_slug}/acta/{filename}"

        try:
            if default_storage.exists(target_path):
                default_storage.delete(target_path)
            default_storage.save(target_path, ContentFile(merged_bytes))
        except Exception as err:
            print(f"Error saving consolidated pdf: {err}")

def centro_poblado_consolidar_pdf(request, pk, proceso_pk=None, distrito_pk=None):
    centro = get_object_or_404(CentroPoblado, pk=pk)

    proceso = None
    if proceso_pk:
        proceso = ProcesoElectoral.objects.filter(pk=proceso_pk).first()
    if not proceso:
        proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()

    mesas_qs = MesaElectoral.objects.filter(centro_poblado=centro).select_related('acta').annotate(mesa_int=Cast('numero_mesa', IntegerField())).order_by('mesa_int', 'numero_mesa')
    if proceso:
        mesas_qs = mesas_qs.filter(proceso=proceso)

    pdf_merger = PdfWriter()
    added_count = 0

    if centro.documento_padron and centro.documento_padron.archivo:
        try:
            centro.documento_padron.archivo.open('rb')
            padron_bytes = centro.documento_padron.archivo.read()
            pdf_reader = PdfReader(io.BytesIO(padron_bytes))
            pdf_merger.append(pdf_reader)
            added_count += 1
        except Exception as err:
            print(f"Error appending padron pdf: {err}")

    for m in mesas_qs:
        acta_obj = getattr(m, 'acta', None)
        if acta_obj and acta_obj.documento_pdf:
            try:
                acta_obj.documento_pdf.open('rb')
                acta_bytes = acta_obj.documento_pdf.read()
                pdf_reader = PdfReader(io.BytesIO(acta_bytes))
                pdf_merger.append(pdf_reader)
                added_count += 1
            except Exception as err:
                print(f"Error appending mesa {m.numero_mesa} pdf: {err}")

    if added_count == 0:
        messages.error(request, 'No se encontraron archivos PDF de actas o padrón para consolidar en este centro poblado.')
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('centro_poblado_detail', pk=pk)

    output_stream = io.BytesIO()
    pdf_merger.write(output_stream)
    output_stream.seek(0)
    merged_bytes = output_stream.getvalue()

    prov_slug = slugify(centro.distrito.provincia.nombre).replace('-', '_').upper() if (centro.distrito and centro.distrito.provincia) else 'PROVINCIA'
    dist_slug = slugify(centro.distrito.nombre).replace('-', '_').upper() if centro.distrito else 'DISTRITO'
    centro_slug = slugify(centro.nombre).replace('-', '_').upper()
    filename = f"{dist_slug}-{centro_slug}-acta_consolidada.pdf"
    target_path = f"documento/{prov_slug}/{dist_slug}/{centro_slug}/acta/{filename}"

    try:
        if default_storage.exists(target_path):
            default_storage.delete(target_path)
        default_storage.save(target_path, ContentFile(merged_bytes))
    except Exception as err:
        print(f"Error saving consolidated pdf: {err}")

    log_audit(request, 'MODIFICACION', 'CentroPoblado', centro.id, f"Consolidación de PDFs de Actas: {filename}")

    if request.GET.get('download') == '1':
        response = HttpResponse(merged_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    response = HttpResponse(merged_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response

def resolve_proceso(val):
    if not val:
        return None
    val_str = str(val).strip().lower()
    if val_str.isdigit():
        return ProcesoElectoral.objects.filter(pk=int(val_str)).first()
    for p in ProcesoElectoral.objects.all():
        p_slug = p.slug_nombre.lower()
        if (p_slug == val_str or
            p_slug.replace('_', '') == val_str.replace('_', '') or
            (f"mph{p.fecha_eleccion.year}".lower() == val_str if p.fecha_eleccion else False)):
            return p
    clean_val = val_str.replace('_', ' ').strip()
    words = [w for w in clean_val.split() if len(w) > 2]
    qs = ProcesoElectoral.objects.all()
    for w in words:
        qs = qs.filter(nombre__icontains=w)
    return qs.first()

def resolve_distrito(val, provincia=None):
    if not val:
        return None
    val_str = str(val).strip()
    if val_str.isdigit():
        return Distrito.objects.filter(pk=int(val_str)).first()
    qs = Distrito.objects.all()
    if provincia:
        qs = qs.filter(provincia=provincia)
    for d in qs:
        if d.slug_nombre == val_str or d.slug_nombre.replace('_', '') == val_str.replace('_', ''):
            return d
    clean_val = val_str.replace('_', ' ').strip()
    return qs.filter(Q(nombre__iexact=clean_val) | Q(nombre__icontains=clean_val)).first()

def resolve_centro(val, distrito=None):
    if not val:
        return None
    val_str = str(val).strip()
    if val_str.isdigit():
        return CentroPoblado.objects.filter(pk=int(val_str)).first()
    qs = CentroPoblado.objects.all()
    if distrito:
        qs = qs.filter(distrito=distrito)
    for cp in qs:
        if cp.slug_nombre == val_str or cp.slug_nombre.replace('_', '') == val_str.replace('_', ''):
            return cp
    clean_val = val_str.replace('_', ' ').strip()
    return qs.filter(Q(nombre__iexact=clean_val) | Q(nombre__icontains=clean_val)).first()

def resolve_consolidado(val):
    if not val:
        return None
    val_str = str(val).strip()
    if val_str.isdigit():
        return ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora').filter(pk=int(val_str)).first()
    for c in ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora').all():
        if c.slug_nombre == val_str or c.slug_nombre.replace('_', '') == val_str.replace('_', ''):
            return c
    parts = [p.replace('_', ' ').strip() for p in val_str.split('_') if p.strip()]
    if len(parts) >= 2:
        dist_name = parts[0]
        cp_name = " ".join(parts[1:])
        res = ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora').filter(
            Q(centro_poblado__distrito__nombre__icontains=dist_name) & Q(centro_poblado__nombre__icontains=cp_name)
        ).first()
        if res: return res
    clean_val = val_str.replace('_', ' ').strip()
    return ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora').filter(
        Q(centro_poblado__nombre__iexact=clean_val) | Q(centro_poblado__nombre__icontains=clean_val)
    ).first()
    parts = [p.replace('_', ' ').strip() for p in val_str.split('_') if p.strip()]
    if len(parts) >= 2:
        dist_name = parts[0]
        cp_name = " ".join(parts[1:])
        res = ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora').filter(
            Q(centro_poblado__distrito__nombre__icontains=dist_name) & Q(centro_poblado__nombre__icontains=cp_name)
        ).first()
        if res: return res
    clean_val = val_str.replace('_', ' ').strip()
    return ConsolidadoCentroPoblado.objects.select_related('centro_poblado', 'centro_poblado__distrito', 'proceso', 'lista_ganadora').filter(
        Q(centro_poblado__nombre__iexact=clean_val) | Q(centro_poblado__nombre__icontains=clean_val)
    ).first()

def validate_centro_poblado_completion(centro, proceso=None):
    errors = []

    # 1. Padrón Electoral PDF
    if not centro.documento_padron or not centro.documento_padron.archivo:
        errors.append("Falta adjuntar el archivo PDF del Padrón Electoral del centro poblado.")

    # 2. Al menos 1 mesa registrada
    mesas_qs = MesaElectoral.objects.filter(centro_poblado=centro)
    if proceso:
        mesas_qs = mesas_qs.filter(proceso=proceso)
    if mesas_qs.count() == 0:
        errors.append("Debe registrar al menos 1 mesa electoral para este centro poblado.")
    else:
        # 3. PDF de Actas de mesa para cada mesa registrada
        for mesa in mesas_qs:
            if not hasattr(mesa, 'acta') or not mesa.acta or not mesa.acta.documento_pdf:
                errors.append(f"La Mesa N° {mesa.numero_mesa} no tiene registrado su archivo PDF de Acta de Mesa.")

    # 4. Al menos 1 candidato real registrado
    total_candidatos = IntegranteLista.objects.filter(centro_poblado=centro).exclude(
        nombres_apellidos__isnull=True
    ).exclude(nombres_apellidos__exact='')
    if proceso:
        total_candidatos = total_candidatos.filter(proceso=proceso)
    if total_candidatos.count() == 0:
        errors.append("Debe registrar al menos un candidato en el centro poblado.")

    # 5. Partidos políticos con candidatos (1 alcalde + mínimo 2 regidores)
    partidos_qs = PartidoPolitico.objects.filter(
        Q(proceso=proceso, centro_poblado=centro) |
        Q(integrantes__proceso=proceso, integrantes__centro_poblado=centro)
    ).distinct() if proceso else PartidoPolitico.objects.filter(centro_poblado=centro).distinct()

    if partidos_qs.count() == 0:
        errors.append("Debe registrar al menos un partido político con un candidato a Alcalde y mínimo 2 Regidores.")
    else:
        for partido in partidos_qs:
            integrantes_partido = IntegranteLista.objects.filter(
                centro_poblado=centro, partido=partido
            ).exclude(nombres_apellidos__isnull=True).exclude(nombres_apellidos__exact='')
            if proceso:
                integrantes_partido = integrantes_partido.filter(proceso=proceso)
            tiene_alcalde = integrantes_partido.filter(cargo__icontains='Alcalde').exists()
            regidores_count = integrantes_partido.filter(cargo__icontains='Regidor').count()

            if not tiene_alcalde:
                errors.append(f"El partido '{partido.nombre}' no tiene registrado un candidato a Alcalde.")
            if regidores_count < 2:
                errors.append(f"El partido '{partido.nombre}' tiene {regidores_count} regidor(es) registrado(s) (Se requiere un mínimo de 2 regidores).")

    return errors

def centro_poblado_detail(request, pk, proceso_pk=None, distrito_pk=None):
    distrito = resolve_distrito(distrito_pk) if distrito_pk else None
    centro = resolve_centro(pk, distrito=distrito)
    if not centro:
        centro = get_object_or_404(CentroPoblado, pk=int(pk)) if str(pk).isdigit() else get_object_or_404(CentroPoblado, nombre__icontains=str(pk).replace('_', ' '))

    if request.method == 'POST':
        if 'action_toggle_bloqueo' in request.POST:
            bloqueado_val = request.POST.get('bloqueado') == 'true'
            proceso = resolve_proceso(proceso_pk) if proceso_pk else None
            if not proceso and request.POST.get('proceso_id'):
                proceso = ProcesoElectoral.objects.filter(pk=int(request.POST.get('proceso_id'))).first()
            if not proceso:
                proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()

            if bloqueado_val:
                errors = validate_centro_poblado_completion(centro, proceso)
                if errors:
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'errors': errors}, status=400)
                    for err in errors:
                        messages.error(request, err)
                    return redirect('centro_poblado_detail', pk=pk)

            centro.bloqueado = bloqueado_val
            centro.save()
            if bloqueado_val:
                sync_consolidado_centro_poblado(centro, proceso)
            log_audit(request, 'MODIFICACION', 'CentroPoblado', centro.id, f"Cambio de estado de bloqueo a {bloqueado_val} para {centro.nombre}")
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'bloqueado': bloqueado_val})
            return redirect('centro_poblado_detail', pk=pk)

        if centro.bloqueado:
            messages.error(request, 'Este centro poblado se encuentra bloqueado. No se permiten modificaciones ni eliminaciones.')
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': 'Centro poblado bloqueado.'}, status=400)
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'centro_poblado_detail', pk=pk)

        if 'action_acta_completa' in request.POST or 'action_acta_completa_delete' in request.POST:
            if 'action_acta_completa_delete' in request.POST or request.POST.get('action_acta_completa') == 'delete':
                if centro.documento_acta_completa:
                    doc = centro.documento_acta_completa
                    centro.documento_acta_completa = None
                    centro.save()
                    if doc.archivo:
                        try:
                            doc.archivo.delete(save=False)
                        except Exception as e:
                            print("Error deleting acta completa archivo:", e)
                    doc.delete()
                    log_audit(request, 'ELIMINACION', 'DocumentoElectoral', centro.id, f"Eliminación de Acta Completa para {centro.nombre}")
                    messages.success(request, 'Acta electoral completa eliminada correctamente.')
            else:
                pdf_file = request.FILES.get('acta_completa_pdf')
                pdf_base64 = request.POST.get('acta_completa_pdf_base64')
                if not pdf_file and pdf_base64:
                    import base64
                    try:
                        imgstr = pdf_base64.split(';base64,')[-1]
                        filename = request.POST.get('acta_completa_pdf_filename') or f"acta_completa_{centro.slug_nombre}.pdf"
                        if '.' not in filename:
                            filename = f"{filename}.pdf"
                        pdf_file = ContentFile(base64.b64decode(imgstr), name=filename)
                    except Exception as e:
                        print("Error decoding base64 PDF selector file in action_acta_completa:", e)

                if pdf_file:
                    pdf_name = getattr(pdf_file, 'name', 'acta_completa.pdf')
                    if centro.documento_acta_completa:
                        if centro.documento_acta_completa.archivo:
                            try:
                                centro.documento_acta_completa.archivo.delete(save=False)
                            except Exception as e:
                                print("Error deleting old acta completa pdf:", e)
                        centro.documento_acta_completa._centro_poblado = centro
                        centro.documento_acta_completa.archivo = pdf_file
                        centro.documento_acta_completa.nombre = pdf_name
                        centro.documento_acta_completa.save()
                        log_audit(request, 'MODIFICACION', 'CentroPoblado', centro.id, f"Actualización de Acta Completa PDF para {centro.nombre}")
                        messages.success(request, 'Acta electoral completa actualizada correctamente.')
                    else:
                        doc = DocumentoElectoral(
                            nombre=pdf_name,
                            tipo='ACTA_COMPLETA'
                        )
                        doc._centro_poblado = centro
                        doc.archivo.save(pdf_name, pdf_file, save=False)
                        doc.save()
                        centro.documento_acta_completa = doc
                        centro.save()
                        log_audit(request, 'CREACION', 'CentroPoblado', centro.id, f"Registro de Acta Completa PDF: {pdf_name}")
                        messages.success(request, 'Acta electoral completa registrada correctamente.')

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success'})
            else:
                referer = request.META.get('HTTP_REFERER')
                if referer:
                    return redirect(referer)
                if proceso_pk and distrito_pk:
                    return redirect('proceso_distrito_centro_detail', proceso_pk=proceso_pk, distrito_pk=distrito_pk, pk=pk)
                return redirect('centro_poblado_detail', pk=pk)

    # Handle Padrón upload / update / delete via POST
    if request.method == 'POST' and ('action_padron' in request.POST or 'action_padron_delete' in request.POST):
        if 'action_padron_delete' in request.POST or request.POST.get('action_padron') == 'delete':
            if centro.documento_padron:
                doc = centro.documento_padron
                centro.documento_padron = None
                centro.save()
                if doc.archivo:
                    try:
                        doc.archivo.delete(save=False)
                    except Exception as e:
                        print("Error deleting padron archivo:", e)
                doc.delete()
                log_audit(request, 'ELIMINACION', 'DocumentoElectoral', centro.id, f"Eliminación de Padrón Electoral para {centro.nombre}")
                messages.success(request, 'Padrón electoral eliminado correctamente.')
        else:
            pdf_file = request.FILES.get('pdf_file')
            clave_pdf = request.POST.get('pdf_password', '').strip()
            electores_padron_str = request.POST.get('electores_padron', '0').strip()
            electores_padron = max(0, int(electores_padron_str)) if electores_padron_str.isdigit() else 0

            if centro.documento_padron:
                if pdf_file:
                    if centro.documento_padron.archivo:
                        try:
                            centro.documento_padron.archivo.delete(save=False)
                        except Exception as e:
                            print("Error deleting old padron pdf:", e)
                    centro.documento_padron._centro_poblado = centro
                    centro.documento_padron.archivo = pdf_file
                    centro.documento_padron.nombre = pdf_file.name
                centro.documento_padron.clave = clave_pdf
                if electores_padron_str.isdigit():
                    centro.documento_padron.cantidad_electores = electores_padron
                centro.documento_padron.save()
                log_audit(request, 'MODIFICACION', 'CentroPoblado', centro.id, f"Actualización de Padrón Electoral PDF para {centro.nombre}")
                messages.success(request, 'Padrón de electores actualizado correctamente.')
            elif pdf_file:
                doc = DocumentoElectoral(
                    nombre=pdf_file.name,
                    tipo='PADRON',
                    clave=clave_pdf,
                    cantidad_electores=electores_padron
                )
                doc._centro_poblado = centro
                doc.archivo.save(pdf_file.name, pdf_file, save=False)
                doc.save()
                centro.documento_padron = doc
                centro.save()
                log_audit(request, 'CREACION', 'CentroPoblado', centro.id, f"Registro de Padrón Electoral PDF: {pdf_file.name} (Electores: {electores_padron})")
                messages.success(request, 'Padrón de electores registrado correctamente.')
            elif electores_padron or clave_pdf:
                doc = DocumentoElectoral.objects.create(
                    nombre='padron_electoral.pdf',
                    tipo='PADRON',
                    clave=clave_pdf,
                    cantidad_electores=electores_padron
                )
                centro.documento_padron = doc
                centro.save()
                messages.success(request, 'Padrón de electores registrado correctamente.')

            if clave_pdf and centro.distrito and centro.distrito.provincia:
                prov_s = slugify(centro.distrito.provincia.nombre).replace('-', '_').upper()
                dist_s = slugify(centro.distrito.nombre).replace('-', '_').upper()
                centro_s = slugify(centro.nombre).replace('-', '_').upper()
                pass_key = f"documento/{prov_s}/{dist_s}/{centro_s}/padron_electoral/password.txt"
                try:
                    if default_storage.exists(pass_key):
                        default_storage.delete(pass_key)
                    default_storage.save(pass_key, ContentFile(clave_pdf.encode('utf-8')))
                except Exception as err:
                    print(f"Error saving password.txt: {err}")

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            pass
        else:
            referer = request.META.get('HTTP_REFERER')
            if referer:
                return redirect(referer)
            if proceso_pk and distrito_pk:
                return redirect('proceso_distrito_centro_detail', proceso_pk=proceso_pk, distrito_pk=distrito_pk, pk=pk)
            return redirect('centro_poblado_detail', pk=pk)

    # Handle Generic Document registration / deletion via POST
    if request.method == 'POST' and ('action_registrar_documento' in request.POST or 'action_eliminar_documento' in request.POST or 'action_editar_documento' in request.POST):
        if centro.bloqueado:
            messages.error(request, 'Este centro poblado se encuentra bloqueado. No se permiten modificaciones.')
        elif 'action_eliminar_documento' in request.POST:
            doc_id = request.POST.get('documento_id')
            motivo = request.POST.get('motivo_eliminacion', '').strip()
            if doc_id:
                doc = DocumentoElectoral.objects.filter(pk=doc_id).first()
                if doc:
                    doc_nombre = doc.nombre
                    if doc.archivo:
                        try:
                            doc.archivo.delete(save=False)
                        except Exception as e:
                            print("Error deleting archivo:", e)
                    doc.delete()
                    log_audit(request, 'ELIMINACION', 'DocumentoElectoral', centro.id, f"Eliminación de Documento Electoral: {doc_nombre}. Motivo: {motivo}")
                    messages.success(request, f'Documento electoral "{doc_nombre}" eliminado correctamente.')
        elif 'action_editar_documento' in request.POST:
            doc_id = request.POST.get('documento_id')
            if doc_id:
                doc = DocumentoElectoral.objects.filter(pk=doc_id).first()
                if doc:
                    nombre_doc = request.POST.get('nombre_documento', '').strip()
                    tipo_doc = request.POST.get('tipo_documento', 'OTRO').strip()
                    pdf_file = request.FILES.get('archivo_pdf')
                    clave_pdf = request.POST.get('clave_pdf', '').strip()
                    electores_str = request.POST.get('cantidad_electores', '0').strip()
                    electores = int(electores_str) if electores_str.isdigit() else 0
                    descripcion = request.POST.get('descripcion', '').strip()

                    if nombre_doc:
                        doc.nombre = nombre_doc
                    doc.tipo = tipo_doc
                    if clave_pdf:
                        doc.clave = clave_pdf
                    doc.cantidad_electores = electores
                    doc.descripcion = descripcion
                    if pdf_file:
                        if doc.archivo:
                            try:
                                doc.archivo.delete(save=False)
                            except Exception as e:
                                print("Error deleting old file:", e)
                        doc._centro_poblado = centro
                        doc.archivo.save(pdf_file.name, pdf_file, save=False)
                    doc.save()
                    log_audit(request, 'MODIFICACION', 'DocumentoElectoral', centro.id, f"Actualización de Documento Electoral ({tipo_doc}): {doc.nombre}")
                    messages.success(request, f'Documento electoral "{doc.nombre}" actualizado correctamente.')
        else:
            nombre_doc = request.POST.get('nombre_documento', '').strip()
            tipo_doc = request.POST.get('tipo_documento', 'OTRO').strip()
            pdf_file = request.FILES.get('archivo_pdf')
            clave_pdf = request.POST.get('clave_pdf', '').strip()
            electores_str = request.POST.get('cantidad_electores', '0').strip()
            electores = int(electores_str) if electores_str.isdigit() else 0
            descripcion = request.POST.get('descripcion', '').strip()

            if pdf_file or nombre_doc:
                final_nombre = nombre_doc or (pdf_file.name if pdf_file else 'Documento Sin Nombre')
                doc = DocumentoElectoral(
                    centro_poblado=centro,
                    nombre=final_nombre,
                    tipo=tipo_doc,
                    clave=clave_pdf,
                    cantidad_electores=electores,
                    descripcion=descripcion
                )
                doc._centro_poblado = centro
                if pdf_file:
                    doc.archivo.save(pdf_file.name, pdf_file, save=False)
                doc.save()

                if tipo_doc == 'PADRON' and not centro.documento_padron:
                    centro.documento_padron = doc
                    centro.save()
                elif tipo_doc == 'ACTA_COMPLETA' and not centro.documento_acta_completa:
                    centro.documento_acta_completa = doc
                    centro.save()

                log_audit(request, 'CREACION', 'DocumentoElectoral', centro.id, f"Registro de Documento Electoral ({tipo_doc}): {final_nombre}")
                messages.success(request, f'Documento electoral "{final_nombre}" registrado correctamente.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'status': 'success'})
        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('centro_poblado_detail', pk=pk)

    # Determine process
    proceso = None
    if proceso_pk:
        proceso = resolve_proceso(proceso_pk)

    if not proceso:
        p_param = request.GET.get('proceso_id')
        if p_param:
            try:
                proceso = ProcesoElectoral.objects.filter(pk=int(p_param)).first()
            except ValueError:
                pass

    if not proceso:
        proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()

    # Control de acceso: Verificar si el distrito del centro poblado está activo en el proceso electoral
    if proceso and not proceso.distritos.filter(id=centro.distrito.id).exists():
        messages.error(request, f'Acceso denegado: El centro poblado "{centro.nombre}" ({centro.distrito.nombre}) no está activo para el proceso electoral seleccionado.')
        return redirect('procesos_list')

    mesas_qs = MesaElectoral.objects.filter(centro_poblado=centro).prefetch_related('acta').annotate(mesa_int=Cast('numero_mesa', IntegerField())).order_by('mesa_int', 'numero_mesa')
    if proceso:
        mesas_qs = mesas_qs.filter(proceso=proceso)

    # Check padrón state
    padron_param = request.GET.get('padron', None)
    if padron_param == 'false':
        padron_registrado = False
    elif padron_param == 'true':
        padron_registrado = True
    else:
        padron_registrado = (centro.documento_padron is not None) or mesas_qs.exists()

    if proceso:
        partidos = list(PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=centro) |
            Q(integrantes__proceso=proceso, integrantes__centro_poblado=centro)
        ).distinct().order_by('orden', 'id'))
    else:
        partidos = []

    mesas_data = []
    for m in mesas_qs:
        acta = getattr(m, 'acta', None)
        votos_partidos_dict = {}
        if acta:
            for vp in acta.votos_partidos.select_related('partido').all():
                votos_partidos_dict[str(vp.partido_id)] = vp.votos

        mesas_data.append({
            'id': m.id,
            'numero_mesa': m.numero_mesa,
            'electores_habiles': m.electores_habiles,
            'acta': acta,
            'votos_validos': acta.votos_validos if acta else 0,
            'votos_blancos': acta.votos_blancos if acta else 0,
            'votos_nulos': acta.votos_nulos if acta else 0,
            'votos_impugnados': acta.votos_impugnados if acta else 0,
            'total_votos': acta.total_votos if acta else 0,
            'votos_partidos': votos_partidos_dict,
            'votos_partidos_json': json.dumps(votos_partidos_dict),
        })

    total_electores = sum(m['electores_habiles'] for m in mesas_data)
    total_validos = sum(m['votos_validos'] for m in mesas_data)
    total_blancos = sum(m['votos_blancos'] for m in mesas_data)
    total_nulos = sum(m['votos_nulos'] for m in mesas_data)
    total_impugnados = sum(m['votos_impugnados'] for m in mesas_data)
    total_votos = total_validos + total_blancos + total_nulos + total_impugnados

    pct_validos = f"{round((total_validos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_blancos = f"{round((total_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_nulos = f"{round((total_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_impugnados = f"{round((total_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"

    for m in mesas_data:
        m_electores = m['electores_habiles']
        m_votos = m['total_votos']
        m['pct_votaron'] = f"{round((m_votos / m_electores * 100), 2):.2f}" if m_electores > 0 else "0.00"

    partidos_resultados = []
    for p in partidos:
        votos_p = VotoPartidoMesa.objects.filter(
            acta__mesa__centro_poblado=centro,
            acta__mesa__proceso=proceso,
            partido=p
        ).aggregate(total=Sum('votos'))['total'] or 0

        porcentaje = (votos_p / total_votos * 100) if total_votos > 0 else 0
        porcentaje_val = round(porcentaje, 2)

        integrantes = list(p.integrantes.filter(proceso=proceso, centro_poblado=centro))
        real_integrantes = [i for i in integrantes if i.nombres_apellidos and i.nombres_apellidos.strip()]

        alcalde_obj = next((i for i in real_integrantes if 'Alcalde' in (i.cargo or '')), real_integrantes[0] if real_integrantes else None)
        alcalde_nombre = alcalde_obj.nombres_apellidos if alcalde_obj else None
        regidores_objs = [i for i in real_integrantes if i != alcalde_obj]

        expediente_doc = None
        for i in integrantes:
            if i.expediente_pdf:
                expediente_doc = i.expediente_pdf.url
                break

        integrantes_json_list = []
        for i in real_integrantes:
            integrantes_json_list.append({
                'cargo': i.cargo or 'Regidor',
                'nombres_apellidos': i.nombres_apellidos,
                'apellido_paterno': i.apellido_paterno or '',
                'apellido_materno': i.apellido_materno or '',
                'nombres': i.nombres or '',
                'dni': i.dni or ''
            })

        partidos_resultados.append({
            'partido': p,
            'votos': votos_p,
            'porcentaje': porcentaje_val,
            'porcentaje_str': f"{porcentaje_val:.2f}",
            'alcalde': alcalde_nombre,
            'integrantes': [i.nombres_apellidos for i in regidores_objs],
            'integrantes_json': json.dumps(integrantes_json_list),
            'expediente_pdf': expediente_doc
        })

    ganador = max(partidos_resultados, key=lambda x: x['votos']) if (partidos_resultados and any(x['votos'] > 0 for x in partidos_resultados)) else None
    gano_menos_50 = ganador and float(ganador['porcentaje']) < 50.0
    participacion_val = (total_votos / total_electores * 100) if total_electores > 0 else 0
    participacion_mayor_50 = participacion_val >= 50.0
    pct_participacion = f"{round(participacion_val, 2):.2f}"

    partidos_map = {}
    for res in partidos_resultados:
        p = res['partido']
        logo_url = p.logo.url if p.logo else ''
        partidos_map[str(p.id)] = {
            'id': str(p.id),
            'nombre': p.nombre,
            'siglas': p.siglas or '',
            'alcalde': res['alcalde'] or '',
            'regidores': ','.join(res['integrantes']),
            'integrantes_json': json.loads(res['integrantes_json']),
            'expediente_pdf': res['expediente_pdf'] or '',
            'logo': logo_url,
            'is_winner': bool(ganador and ganador['partido'].id == p.id)
        }

    mesas_map = {}
    for m in mesas_data:
        acta = m.get('acta')
        acta_pdf_url = acta.documento_pdf.url if acta and acta.documento_pdf else ''
        mesas_map[str(m['id'])] = {
            'id': str(m['id']),
            'numero_mesa': str(m['numero_mesa']),
            'electores_habiles': m['electores_habiles'],
            'votos_validos': m['votos_validos'],
            'votos_blancos': m['votos_blancos'],
            'votos_nulos': m['votos_nulos'],
            'votos_impugnados': m['votos_impugnados'],
            'votos_partidos': m['votos_partidos'],
            'acta_pdf': acta_pdf_url
        }

    documentos_registrados = DocumentoElectoral.objects.filter(
        Q(centro_poblado=centro) |
        Q(centros_poblados_padron=centro) |
        Q(centros_poblados_acta_completa=centro)
    ).distinct().order_by('-fecha_creacion')

    consolidado_obj = ConsolidadoCentroPoblado.objects.filter(centro_poblado=centro, proceso=proceso).first()
    if not consolidado_obj and proceso:
        consolidado_obj, _ = ConsolidadoCentroPoblado.objects.get_or_create(
            centro_poblado=centro,
            proceso=proceso,
            defaults={'observaciones': f'Consolidado automático de {centro.nombre}'}
        )

    completion_errors = validate_centro_poblado_completion(centro, proceso)

    return render(request, 'dashboard/centro_poblado_detail.html', {
        'centro': centro,
        'proceso': proceso,
        'consolidado': consolidado_obj,
        'mesas': mesas_data,
        'total_electores': total_electores,
        'total_validos': total_validos,
        'total_blancos': total_blancos,
        'total_nulos': total_nulos,
        'total_impugnados': total_impugnados,
        'total_votos': total_votos,
        'pct_validos': pct_validos,
        'pct_blancos': pct_blancos,
        'pct_nulos': pct_nulos,
        'pct_impugnados': pct_impugnados,
        'partidos_resultados': partidos_resultados,
        'ganador': ganador,
        'gano_menos_50': gano_menos_50,
        'partidos': partidos,
        'padron_registrado': padron_registrado,
        'partidos_map_json': json.dumps(partidos_map),
        'mesas_map_json': json.dumps(mesas_map),
        'pct_participacion': pct_participacion,
        'participacion_mayor_50': participacion_mayor_50,
        'documentos_registrados': documentos_registrados,
        'completion_errors': completion_errors,
    })

def centro_poblado_update(request, pk):
    if request.method == 'POST':
        try:
            cp = CentroPoblado.objects.get(pk=pk) if str(pk).isdigit() else resolve_centro(pk)
            nombre = request.POST.get('nombre')
            distrito_id = request.POST.get('distrito_id')
            ubigeo = request.POST.get('ubigeo', '')
            motivo = request.POST.get('motivo_edicion', '').strip()
            if nombre and is_valid_name(nombre) and distrito_id:
                distrito = Distrito.objects.get(pk=int(distrito_id))
                cp.nombre = nombre.strip()
                cp.distrito = distrito
                cp.ubigeo = ubigeo.strip()
                cp.save()
                log_audit(request, 'MODIFICACION', 'CentroPoblado', cp.id, f"Actualización del centro poblado: {nombre}. Motivo: {motivo or 'No especificado'}")
                messages.success(request, 'Centro poblado actualizado correctamente.')
            else:
                messages.error(request, 'Complete un nombre de centro poblado válido (solo letras) y seleccione el distrito.')
        except Exception as e:
            messages.error(request, f'Error al actualizar el centro poblado: {str(e)}')
    return redirect('centros_poblados_list')

def centro_poblado_delete(request, pk):
    if request.method == 'POST':
        try:
            cp = CentroPoblado.objects.get(pk=pk) if str(pk).isdigit() else resolve_centro(pk)
            nombre = cp.nombre
            motivo = request.POST.get('motivo_eliminacion', '').strip()
            cp.delete()
            log_audit(request, 'ELIMINACION', 'CentroPoblado', pk, f"Eliminación del centro poblado: {nombre}. Motivo: {motivo or 'No especificado'}")
            messages.success(request, 'Centro poblado eliminado correctamente.')
        except Exception as e:
            messages.error(request, f'Error al eliminar el centro poblado: {str(e)}')
    return redirect('centros_poblados_list')

# --- AUDITORÍA (Dedicated view so logs are never shown during data entry) ---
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

    # Formatear el nombre legible de la entidad en lugar de mostrar IDs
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
                if pr: entidad_fmt = f"ProcesoElectoral ({pr.nombre})"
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

import json

# --- PARTIDOS POLITICOS (PostgreSQL CRUD via Modals, Pagination & Sorting) ---
def partidos_list(request):
    if request.method == 'POST':
        nombre = request.POST.get('nombre')
        siglas = request.POST.get('siglas', '')
        descripcion = request.POST.get('descripcion', '')
        logo_file = request.FILES.get('logo', None)
        expediente_file = request.FILES.get('expediente_pdf', None)
        centro_id = request.POST.get('centro_id', '')
        proceso_id = request.POST.get('proceso_id', '')
        integrantes_raw = request.POST.get('integrantes_json', '')

        # Validation: Require ProcesoElectoral to exist before registering political parties
        if centro_id or 'centros-poblados' in request.META.get('HTTP_REFERER', ''):
            proceso_exists = ProcesoElectoral.objects.exists()
            if not proceso_exists:
                messages.error(
                    request,
                    'No se puede registrar un partido político porque no existe un proceso electoral registrado. '
                    'Primero debe registrar un Proceso Electoral para este territorio.'
                )
                referer = request.META.get('HTTP_REFERER')
                return redirect(referer or 'partidos_list')

        if nombre:
            if centro_id:
                centro_obj = get_object_or_404(CentroPoblado, pk=int(centro_id))
                if centro_obj.bloqueado:
                    msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten nuevos registros.'
                    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                        return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                    messages.error(request, msg_err)
                    referer = request.META.get('HTTP_REFERER')
                    return redirect(referer or 'partidos_list')
                if proceso_id:
                    proceso = get_object_or_404(ProcesoElectoral, pk=int(proceso_id))
                else:
                    proceso = ProcesoElectoral.objects.filter(distritos=centro_obj.distrito).first() or ProcesoElectoral.objects.first()
            elif proceso_id:
                proceso = get_object_or_404(ProcesoElectoral, pk=int(proceso_id))
                centro_obj = None
            else:
                centro_obj = None
                proceso = ProcesoElectoral.objects.first()

            max_orden = PartidoPolitico.objects.filter(centro_poblado=centro_obj, proceso=proceso).aggregate(max_o=Max('orden'))['max_o']
            next_orden = (max_orden + 1) if max_orden is not None else 0

            partido = PartidoPolitico.objects.create(
                proceso=proceso,
                centro_poblado=centro_obj,
                nombre=nombre.strip(),
                siglas=siglas.strip() if siglas else '',
                descripcion=descripcion.strip() if descripcion else '',
                logo=logo_file,
                expediente_pdf=expediente_file,
                orden=next_orden
            )

            if proceso and centro_obj:
                has_created_integrante = False
                if integrantes_raw:
                    try:
                        integrantes_data = json.loads(integrantes_raw)
                        for item in integrantes_data:
                            ap_pat = item.get('apellido_paterno', '').strip()
                            ap_mat = item.get('apellido_materno', '').strip()
                            noms = item.get('nombres', '').strip()
                            dni_val = item.get('dni', '').strip()

                            if ap_pat and not is_valid_name(ap_pat):
                                continue
                            if ap_mat and not is_valid_name(ap_mat):
                                continue
                            if noms and not is_valid_name(noms):
                                continue
                            if dni_val and not is_valid_dni(dni_val):
                                dni_val = ''

                            apellidos = f"{ap_pat} {ap_mat}".strip()
                            if apellidos and noms:
                                full_name = f"{apellidos}, {noms}"
                            elif apellidos:
                                full_name = apellidos
                            elif noms:
                                full_name = noms
                            else:
                                full_name = item.get('nombres_apellidos', '').strip()
                            cargo_val = item.get('cargo', 'Regidor')

                            if full_name:
                                i_obj = IntegranteLista.objects.create(
                                    proceso=proceso,
                                    centro_poblado=centro_obj,
                                    partido=partido,
                                    nombres_apellidos=full_name,
                                    apellido_paterno=ap_pat,
                                    apellido_materno=ap_mat,
                                    nombres=noms,
                                    dni=dni_val,
                                    cargo=cargo_val
                                )
                                if expediente_file:
                                    i_obj.expediente_pdf = expediente_file
                                    i_obj.save()
                                has_created_integrante = True
                    except Exception as err:
                        print(f"Error parsing integrantes JSON: {err}")

                candidato_alcalde = request.POST.get('candidato_alcalde', '')
                if candidato_alcalde:
                    i_obj = IntegranteLista.objects.create(
                        proceso=proceso,
                        centro_poblado=centro_obj,
                        partido=partido,
                        cargo='Candidato a Alcalde',
                        nombres_apellidos=candidato_alcalde.strip()
                    )
                    if expediente_file:
                        i_obj.expediente_pdf = expediente_file
                        i_obj.save()
                    has_created_integrante = True

                if not has_created_integrante and not IntegranteLista.objects.filter(proceso=proceso, centro_poblado=centro_obj, partido=partido).exists():
                    i_obj = IntegranteLista.objects.create(
                        proceso=proceso,
                        centro_poblado=centro_obj,
                        partido=partido,
                        cargo='Registrado',
                        nombres_apellidos=''
                    )
                    if expediente_file:
                        i_obj.expediente_pdf = expediente_file
                        i_obj.save()

            log_audit(request, 'CREACION', 'PartidoPolitico', partido.id, f"Registro del partido: {nombre} ({siglas}) para el proceso electoral.")
            messages.success(request, f'Partido político "{nombre}" registrado correctamente.')
        else:
            messages.error(request, 'Ingrese el nombre del partido político.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            if centro_obj:
                return centro_poblado_detail(request, pk=centro_obj.id, proceso_pk=proceso.id if proceso else None)
            return JsonResponse({'status': 'success', 'message': f'Partido político "{nombre}" registrado correctamente.'})

        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('partidos_list')

    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')
    sort_by = request.GET.get('sort', 'nombre')

    procesos = ProcesoElectoral.objects.all()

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
        partidos = partidos.filter(Q(nombre__icontains=query) | Q(siglas__icontains=query))

    if sort_by in ['nombre', '-nombre', 'siglas', '-siglas']:
        partidos = partidos.order_by(sort_by)
    else:
        partidos = partidos.order_by('id')

    total_count = partidos.count()
    expedientes_count = partidos.filter(expediente_pdf__isnull=False).exclude(expediente_pdf='').count()
    candidatos_count = IntegranteLista.objects.filter(partido__in=partidos).count()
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
        nombre = request.POST.get('nombre')
        siglas = request.POST.get('siglas', '')
        logo_file = request.FILES.get('logo', None)
        expediente_file = request.FILES.get('expediente_pdf', None)
        centro_id = request.POST.get('centro_id', '')
        proceso_id = request.POST.get('proceso_id', '')
        integrantes_raw = request.POST.get('integrantes_json', None)
        candidato_alcalde = request.POST.get('candidato_alcalde', '')

        if nombre:
            if proceso_id:
                proceso = get_object_or_404(ProcesoElectoral, pk=int(proceso_id))
            elif centro_id:
                centro_obj = get_object_or_404(CentroPoblado, pk=int(centro_id))
                proceso = ProcesoElectoral.objects.filter(distritos=centro_obj.distrito).first() or ProcesoElectoral.objects.first()
            else:
                proceso = obj.proceso or ProcesoElectoral.objects.first()

            if centro_id:
                centro_obj = get_object_or_404(CentroPoblado, pk=int(centro_id))
            else:
                centro_obj = obj.centro_poblado

            if centro_obj and centro_obj.bloqueado:
                msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten modificaciones.'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                messages.error(request, msg_err)
                referer = request.META.get('HTTP_REFERER')
                return redirect(referer or 'partidos_list')

            obj.nombre = nombre.strip()
            obj.siglas = siglas.strip() if siglas else ''
            if logo_file:
                if obj.logo:
                    try:
                        obj.logo.delete(save=False)
                    except Exception as e:
                        print("Error deleting old logo file:", e)
                obj.logo = logo_file
            if expediente_file:
                if obj.expediente_pdf:
                    try:
                        obj.expediente_pdf.delete(save=False)
                    except Exception as e:
                        print("Error deleting old expediente_pdf file:", e)
                obj.expediente_pdf = expediente_file

            obj.proceso = proceso
            obj.centro_poblado = centro_obj
            obj.save()

            if proceso and centro_obj:
                has_created_integrante = False
                target_expediente = expediente_file if expediente_file else obj.expediente_pdf

                if integrantes_raw is not None:
                    try:
                        integrantes_data = json.loads(integrantes_raw)
                        IntegranteLista.objects.filter(proceso=proceso, centro_poblado=centro_obj, partido=obj).delete()

                        for item in integrantes_data:
                            ap_pat = item.get('apellido_paterno', '').strip()
                            ap_mat = item.get('apellido_materno', '').strip()
                            noms = item.get('nombres', '').strip()
                            dni_val = item.get('dni', '').strip()

                            if ap_pat and not is_valid_name(ap_pat):
                                continue
                            if ap_mat and not is_valid_name(ap_mat):
                                continue
                            if noms and not is_valid_name(noms):
                                continue
                            if dni_val and not is_valid_dni(dni_val):
                                dni_val = ''

                            apellidos = f"{ap_pat} {ap_mat}".strip()
                            if apellidos and noms:
                                full_name = f"{apellidos}, {noms}"
                            elif apellidos:
                                full_name = apellidos
                            elif noms:
                                full_name = noms
                            else:
                                full_name = item.get('nombres_apellidos', '').strip()
                            cargo_val = item.get('cargo', 'Regidor')

                            if full_name:
                                i_obj = IntegranteLista.objects.create(
                                    proceso=proceso,
                                    centro_poblado=centro_obj,
                                    partido=obj,
                                    nombres_apellidos=full_name,
                                    apellido_paterno=ap_pat,
                                    apellido_materno=ap_mat,
                                    nombres=noms,
                                    dni=dni_val,
                                    cargo=cargo_val,
                                    expediente_pdf=target_expediente
                                )
                                has_created_integrante = True
                    except Exception as err:
                        print(f"Error parsing integrantes JSON: {err}")

                elif candidato_alcalde:
                    alcalde_obj = IntegranteLista.objects.filter(proceso=proceso, centro_poblado=centro_obj, partido=obj, cargo__icontains='Alcalde').first()
                    if alcalde_obj:
                        alcalde_obj.nombres_apellidos = candidato_alcalde.strip()
                        if target_expediente:
                            alcalde_obj.expediente_pdf = target_expediente
                        alcalde_obj.save()
                        has_created_integrante = True
                    else:
                        i_obj = IntegranteLista.objects.create(
                            proceso=proceso,
                            centro_poblado=centro_obj,
                            partido=obj,
                            cargo='Candidato a Alcalde',
                            nombres_apellidos=candidato_alcalde.strip(),
                            expediente_pdf=target_expediente
                        )
                        has_created_integrante = True

                if not has_created_integrante and not IntegranteLista.objects.filter(proceso=proceso, centro_poblado=centro_obj, partido=obj).exists():
                    i_obj = IntegranteLista.objects.create(
                        proceso=proceso,
                        centro_poblado=centro_obj,
                        partido=obj,
                        cargo='Registrado',
                        nombres_apellidos='',
                        expediente_pdf=target_expediente
                    )

                if target_expediente:
                    for i in IntegranteLista.objects.filter(proceso=proceso, centro_poblado=centro_obj, partido=obj):
                        if not i.expediente_pdf:
                            i.expediente_pdf = target_expediente
                            i.save()

                if expediente_file and not integrantes_raw and not candidato_alcalde:
                        for i in IntegranteLista.objects.filter(proceso=proceso, centro_poblado=centro_obj, partido=obj):
                            i.expediente_pdf = expediente_file
                            i.save()

            log_audit(request, 'MODIFICACION', 'PartidoPolitico', obj.id, f"Actualización del partido: {obj.nombre}")
            messages.success(request, 'Partido político actualizado correctamente.')
        else:
            messages.error(request, 'Ingrese el nombre del partido político.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            if centro_obj:
                return centro_poblado_detail(request, pk=centro_obj.id, proceso_pk=proceso.id if proceso else None)
            return JsonResponse({'status': 'success', 'message': 'Partido político actualizado correctamente.'})

        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
    return redirect('partidos_list')

def partido_delete(request, pk):
    obj = get_object_or_404(PartidoPolitico, pk=pk)
    if request.method == 'POST':
        nombre = obj.nombre
        centro_id_post = request.POST.get('centro_id')
        centro_obj = obj.centro_poblado or (CentroPoblado.objects.filter(pk=int(centro_id_post)).first() if centro_id_post and centro_id_post.isdigit() else None)
        proceso_obj = obj.proceso

        if centro_obj and centro_obj.bloqueado:
            msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten eliminaciones.'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
            messages.error(request, msg_err)
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'partidos_list')

        if obj.logo:
            try:
                obj.logo.delete(save=False)
            except Exception as e:
                print("Error deleting logo on partido_delete:", e)

        if obj.expediente_pdf:
            try:
                obj.expediente_pdf.delete(save=False)
            except Exception as e:
                print("Error deleting expediente_pdf on partido_delete:", e)

        # Delete files and records of all linked integrantes
        for i in IntegranteLista.objects.filter(partido=obj):
            if i.expediente_pdf:
                try:
                    i.expediente_pdf.delete(save=False)
                except Exception as e:
                    print("Error deleting integrante expediente_pdf:", e)
            i.delete()

        # Delete the political party itself
        obj.delete()

        # Recalculate votes for all mesas/actas in this centro poblado / process
        if centro_obj:
            for mesa in MesaElectoral.objects.filter(centro_poblado=centro_obj, proceso=proceso_obj):
                if hasattr(mesa, 'acta') and mesa.acta:
                    acta = mesa.acta
                    sum_votos = sum(vp.votos for vp in acta.votos_partidos.all())
                    acta.votos_validos = sum_votos
                    acta.total_votos = sum_votos + acta.votos_blancos + acta.votos_nulos + acta.votos_impugnados
                    acta.save()

        log_audit(request, 'ELIMINACION', 'PartidoPolitico', pk, f"Eliminación del partido político '{nombre}' y todos sus integrantes")
        messages.success(request, f'El partido político "{nombre}" y todos sus integrantes fueron eliminados correctamente.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            if centro_obj:
                return centro_poblado_detail(request, pk=centro_obj.id, proceso_pk=proceso_obj.id if proceso_obj else None)
            return JsonResponse({'status': 'success', 'message': f'El partido político "{nombre}" y todos sus integrantes fueron eliminados correctamente.'})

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

# --- LISTAS ---
def listas_list(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    provincia_id = request.GET.get('provincia_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    integrantes = IntegranteLista.objects.select_related(
        'proceso', 'partido', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia'
    ).all()

    procesos = ProcesoElectoral.objects.all()
    provincias = Provincia.objects.prefetch_related('distritos__centros_poblados').all()

    if proceso_id:
        try:
            integrantes = integrantes.filter(proceso_id=int(proceso_id))
        except ValueError:
            pass
    if provincia_id:
        try:
            integrantes = integrantes.filter(centro_poblado__distrito__provincia_id=int(provincia_id))
        except ValueError:
            pass
    if distrito_id:
        try:
            integrantes = integrantes.filter(centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass
    if centro_id:
        try:
            integrantes = integrantes.filter(centro_poblado_id=int(centro_id))
        except ValueError:
            pass
    if query:
        integrantes = integrantes.filter(
            Q(nombres_apellidos__icontains=query) |
            Q(dni__icontains=query) |
            Q(cargo__icontains=query)
        )

    total_count = integrantes.count()
    alcaldes_count = integrantes.filter(cargo__icontains='alcalde').count()
    regidores_count = max(0, total_count - alcaldes_count)

    paginator = Paginator(integrantes.order_by('partido__nombre', 'cargo'), 10)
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

# --- MESAS ---
def mesas_list(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    mesas = MesaElectoral.objects.select_related(
        'proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'acta'
    ).all()

    procesos = ProcesoElectoral.objects.all()

    selected_proceso_id = ''
    if proceso_id:
        try:
            selected_proceso_id = int(proceso_id)
            mesas = mesas.filter(proceso_id=selected_proceso_id)
        except ValueError:
            pass

    if distrito_id:
        try:
            mesas = mesas.filter(centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass

    if centro_id:
        try:
            mesas = mesas.filter(centro_poblado_id=int(centro_id))
        except ValueError:
            pass

    if query:
        mesas = mesas.filter(
            Q(numero_mesa__icontains=query) |
            Q(centro_poblado__nombre__icontains=query) |
            Q(centro_poblado__ubigeo__icontains=query) |
            Q(centro_poblado__distrito__nombre__icontains=query)
        )

    mesas = mesas.annotate(mesa_int=Cast('numero_mesa', IntegerField())).order_by('centro_poblado__nombre', 'mesa_int', 'numero_mesa')

    total_count = mesas.count()
    registradas_count = mesas.filter(acta__documento_pdf__isnull=False).exclude(acta__documento_pdf='').count()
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
        centro_id = request.POST.get('centro_id')
        proceso_id = request.POST.get('proceso_id')
        numero_mesa = request.POST.get('numero_mesa', '').strip()
        electores_habiles = int(request.POST.get('electores_habiles') or 0)
        observacion = request.POST.get('observacion', '').strip()

        votos_validos = int(request.POST.get('votos_validos') or 0)
        votos_blancos = int(request.POST.get('votos_blancos') or 0)
        votos_nulos = int(request.POST.get('votos_nulos') or 0)
        votos_impugnados = int(request.POST.get('votos_impugnados') or 0)
        acta_pdf = request.FILES.get('acta_pdf')
        acta_pdf_base64 = request.POST.get('acta_pdf_base64')
        if not acta_pdf and acta_pdf_base64:
            import base64
            try:
                imgstr = acta_pdf_base64.split(';base64,')[-1]
                filename = request.POST.get('acta_pdf_filename') or "acta_mesa.pdf"
                if '.' not in filename:
                    filename = f"{filename}.pdf"
                acta_pdf = ContentFile(base64.b64decode(imgstr), name=filename)
            except Exception as e:
                print("Error decoding base64 PDF selector file in mesa_create:", e)

        if not numero_mesa:
            messages.error(request, 'El número de mesa es obligatorio.')
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        centro = get_object_or_404(CentroPoblado, pk=int(centro_id)) if centro_id else None
        if centro and centro.bloqueado:
            msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten nuevos registros.'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
            messages.error(request, msg_err)
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        if proceso_id:
            proceso = get_object_or_404(ProcesoElectoral, pk=int(proceso_id))
        elif centro:
            proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()
        else:
            proceso = ProcesoElectoral.objects.first()

        if not proceso:
            messages.error(request, 'No existe un proceso electoral registrado para crear la mesa.')
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        # Check if political parties exist for this centro poblado
        partidos_registrados = list(PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=centro) |
            Q(integrantes__proceso=proceso, integrantes__centro_poblado=centro)
        ).distinct()) if centro else []

        if centro and not partidos_registrados:
            messages.error(request, 'No se puede registrar una mesa electoral porque no hay partidos políticos registrados para este centro poblado. Registre al menos un partido político primero.')
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        # Format numero_mesa as 3-digit zero-padded string (max 3 digits)
        num_clean = re.sub(r'[^0-9]', '', str(numero_mesa))[:3]
        if num_clean:
            numero_mesa_fmt = f"{int(num_clean):03d}"
        else:
            numero_mesa_fmt = "001"

        # Compute party votes before creating records
        has_party_votes = any(f'votos_partido_{p.id}' in request.POST for p in partidos_registrados)
        sum_votos_partidos = 0
        party_votes_to_create = []
        for p in partidos_registrados:
            v_key = f'votos_partido_{p.id}'
            if v_key in request.POST:
                v_cant = int(request.POST.get(v_key) or 0)
                party_votes_to_create.append((p, v_cant))
                sum_votos_partidos += v_cant

        if has_party_votes and (sum_votos_partidos > 0 or votos_validos == 0):
            votos_validos = sum_votos_partidos

        # Validation: Total votes cannot exceed electores habiles
        total_votos_final = votos_validos + votos_blancos + votos_nulos + votos_impugnados
        if electores_habiles > 0 and total_votos_final > electores_habiles:
            msg_err = f'Error de validación: La suma total de votos ({total_votos_final}) supera a los Electores Hábiles en Mesa ({electores_habiles}).'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
            messages.error(request, msg_err)
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        mesa = MesaElectoral.objects.create(
            proceso=proceso,
            centro_poblado=centro,
            numero_mesa=numero_mesa_fmt,
            electores_habiles=electores_habiles
        )

        acta = ActaElectoral.objects.create(
            mesa=mesa,
            votos_validos=votos_validos,
            votos_blancos=votos_blancos,
            votos_nulos=votos_nulos,
            votos_impugnados=votos_impugnados,
            total_votos=total_votos_final,
            observaciones=observacion,
        )

        for p, v_cant in party_votes_to_create:
            VotoPartidoMesa.objects.create(acta=acta, partido=p, votos=v_cant)

        if acta_pdf:
            pdf_name = getattr(acta_pdf, 'name', None) or f"acta-{numero_mesa_fmt}.pdf"
            if '.' not in pdf_name:
                pdf_name = f"{pdf_name}.pdf"
            expected_path = get_upload_path_acta(acta, pdf_name)
            if default_storage.exists(expected_path):
                try:
                    default_storage.delete(expected_path)
                except Exception as e:
                    print("Error removing existing file at expected_path:", e)
            acta.documento_pdf.save(pdf_name, acta_pdf, save=True)

            if centro:
                try:
                    auto_consolidar_pdf_centro(centro, proceso)
                except Exception as e:
                    print("Error auto-consolidating pdf on mesa_create:", e)

        log_audit(request, 'CREACION', 'MesaElectoral', mesa.id, f"Creación de mesa N° {numero_mesa_fmt}")
        messages.success(request, f'Mesa N° {numero_mesa_fmt} registrada correctamente.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            if centro:
                return centro_poblado_detail(request, pk=centro.id, proceso_pk=proceso.id if proceso else None)
            return JsonResponse({'status': 'success', 'message': f'Mesa N° {numero_mesa_fmt} registrada correctamente.'})

        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('mesas_list')
    return redirect('mesas_list')

def mesa_update(request, pk):
    mesa = get_object_or_404(MesaElectoral, pk=pk)
    if request.method == 'POST':
        if mesa.centro_poblado and mesa.centro_poblado.bloqueado:
            msg_err = 'Este centro poblado se encuentra bloqueado. No se permiten modificaciones.'
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
            messages.error(request, msg_err)
            referer = request.META.get('HTTP_REFERER')
            return redirect(referer or 'mesas_list')

        proceso_id = request.POST.get('proceso_id')
        if proceso_id:
            mesa.proceso_id = int(proceso_id)

        numero_mesa = request.POST.get('numero_mesa', '').strip()
        electores_habiles = int(request.POST.get('electores_habiles') or 0)
        observacion = request.POST.get('observacion', '').strip()

        votos_validos = int(request.POST.get('votos_validos') or 0)
        votos_blancos = int(request.POST.get('votos_blancos') or 0)
        votos_nulos = int(request.POST.get('votos_nulos') or 0)
        votos_impugnados = int(request.POST.get('votos_impugnados') or 0)
        acta_pdf = request.FILES.get('acta_pdf')
        acta_pdf_base64 = request.POST.get('acta_pdf_base64')
        if not acta_pdf and acta_pdf_base64:
            import base64
            try:
                imgstr = acta_pdf_base64.split(';base64,')[-1]
                filename = request.POST.get('acta_pdf_filename') or f"acta_{mesa.numero_mesa}.pdf"
                if '.' not in filename:
                    filename = f"{filename}.pdf"
                acta_pdf = ContentFile(base64.b64decode(imgstr), name=filename)
            except Exception as e:
                print("Error decoding base64 PDF selector file in mesa_update:", e)

        if numero_mesa:
            num_clean = re.sub(r'[^0-9]', '', str(numero_mesa))[:3]
            if num_clean:
                numero_mesa_fmt = f"{int(num_clean):03d}"
            else:
                numero_mesa_fmt = "001"

            partidos_registrados = list(PartidoPolitico.objects.filter(
                Q(proceso=mesa.proceso, centro_poblado=mesa.centro_poblado) |
                Q(integrantes__proceso=mesa.proceso, integrantes__centro_poblado=mesa.centro_poblado)
            ).distinct()) if mesa.centro_poblado else []

            has_party_votes = any(f'votos_partido_{p.id}' in request.POST for p in partidos_registrados)
            sum_votos_partidos = 0
            for p in partidos_registrados:
                v_key = f'votos_partido_{p.id}'
                if v_key in request.POST:
                    sum_votos_partidos += int(request.POST.get(v_key) or 0)

            if has_party_votes and (sum_votos_partidos > 0 or votos_validos == 0):
                votos_validos = sum_votos_partidos

            total_votos_final = votos_validos + votos_blancos + votos_nulos + votos_impugnados
            if electores_habiles > 0 and total_votos_final > electores_habiles:
                msg_err = f'Error de validación: La suma total de votos ({total_votos_final}) supera a los Electores Hábiles en Mesa ({electores_habiles}).'
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': msg_err}, status=400)
                messages.error(request, msg_err)
                referer = request.META.get('HTTP_REFERER')
                return redirect(referer or 'mesas_list')

            mesa.numero_mesa = numero_mesa_fmt
            mesa.electores_habiles = electores_habiles
            mesa.save()

            acta, created = ActaElectoral.objects.get_or_create(mesa=mesa)
            acta.observaciones = observacion

            if has_party_votes:
                for p in partidos_registrados:
                    v_key = f'votos_partido_{p.id}'
                    if v_key in request.POST:
                        v_cant = int(request.POST.get(v_key) or 0)
                        VotoPartidoMesa.objects.update_or_create(acta=acta, partido=p, defaults={'votos': v_cant})

            acta.votos_validos = votos_validos
            acta.votos_blancos = votos_blancos
            acta.votos_nulos = votos_nulos
            acta.votos_impugnados = votos_impugnados
            acta.total_votos = total_votos_final
            if acta_pdf:
                if acta.documento_pdf:
                    try:
                        acta.documento_pdf.delete(save=False)
                    except Exception as e:
                        print("Error deleting old acta_pdf file:", e)
                pdf_name = getattr(acta_pdf, 'name', None) or f"acta-{numero_mesa_fmt}.pdf"
                if '.' not in pdf_name:
                    pdf_name = f"{pdf_name}.pdf"
                expected_path = get_upload_path_acta(acta, pdf_name)
                if default_storage.exists(expected_path):
                    try:
                        default_storage.delete(expected_path)
                    except Exception as e:
                        print("Error removing existing file at expected_path:", e)
                acta.documento_pdf.save(pdf_name, acta_pdf, save=False)
            acta.save()

            if mesa.centro_poblado:
                try:
                    auto_consolidar_pdf_centro(mesa.centro_poblado, mesa.proceso)
                except Exception as e:
                    print("Error auto-consolidating pdf on mesa_update:", e)

            log_audit(request, 'MODIFICACION', 'MesaElectoral', mesa.id, f"Actualización de mesa N° {mesa.numero_mesa}")
            messages.success(request, f'Mesa N° {mesa.numero_mesa} actualizada correctamente.')
        else:
            messages.error(request, 'Ingrese el número de mesa.')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            if mesa.centro_poblado:
                return centro_poblado_detail(request, pk=mesa.centro_poblado.id, proceso_pk=mesa.proceso.id if mesa.proceso else None)
            return JsonResponse({'status': 'success', 'message': f'Mesa N° {mesa.numero_mesa} actualizada correctamente.'})

        referer = request.META.get('HTTP_REFERER')
        if referer:
            return redirect(referer)
        return redirect('mesas_list')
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

# --- ACTAS ---
def actas_list(request):
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    procesos = ProcesoElectoral.objects.all()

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

    centros = CentroPoblado.objects.select_related('distrito', 'distrito__provincia', 'documento_padron').all()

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

    centros = centros.order_by('distrito__provincia__nombre', 'distrito__nombre', 'nombre')

    consolidated_list = []
    for cp in centros:
        mesas_cp = MesaElectoral.objects.filter(centro_poblado=cp).select_related('acta').prefetch_related('acta__votos_partidos', 'acta__votos_partidos__partido')
        if proceso_selected:
            mesas_cp = mesas_cp.filter(proceso=proceso_selected)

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
                for vp in acta_obj.votos_partidos.all():
                    votos_por_partido[vp.partido_id] = votos_por_partido.get(vp.partido_id, 0) + vp.votos

        if cp.documento_padron and cp.documento_padron.archivo:
            acta_pdf_url = cp.documento_padron.archivo.url
        elif not acta_pdf_url and mesas_cp.exists():
            if proceso_selected and cp.distrito:
                acta_pdf_url = f"/procesos/{proceso_selected.id}/distrito/{cp.distrito.id}/centros-poblados/{cp.id}/consolidar-pdf/"
            else:
                acta_pdf_url = f"/territorio/centros-poblados/{cp.id}/consolidar-pdf/"

        total_votos = v_validos + v_blancos + v_nulos + v_impugnados

        if cp.documento_padron and cp.documento_padron.cantidad_electores > 0:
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
    from datetime import datetime
    query = request.GET.get('q', '')
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    centro_id = request.GET.get('centro_id', '')

    procesos = ProcesoElectoral.objects.all()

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

    centros = CentroPoblado.objects.select_related('distrito', 'distrito__provincia', 'documento_padron').all()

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

    centros = centros.order_by('distrito__provincia__nombre', 'distrito__nombre', 'nombre')

    consolidated_list = []
    for cp in centros:
        mesas_cp = MesaElectoral.objects.filter(centro_poblado=cp).select_related('acta').prefetch_related('acta__votos_partidos', 'acta__votos_partidos__partido')
        if proceso_selected:
            mesas_cp = mesas_cp.filter(proceso=proceso_selected)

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
                for vp in acta_obj.votos_partidos.all():
                    votos_por_partido[vp.partido_id] = votos_por_partido.get(vp.partido_id, 0) + vp.votos

        if cp.documento_padron and cp.documento_padron.archivo:
            acta_pdf_url = cp.documento_padron.archivo.url

        total_votos = v_validos + v_blancos + v_nulos + v_impugnados

        if cp.documento_padron and cp.documento_padron.cantidad_electores > 0:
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

def sync_consolidado_centro_poblado(centro, proceso=None):
    if not proceso:
        proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()
    if not proceso:
        return None

    mesas_cp = MesaElectoral.objects.filter(centro_poblado=centro, proceso=proceso).select_related('acta').prefetch_related('acta__votos_partidos')

    votos_por_partido = {}
    for m in mesas_cp:
        acta_obj = getattr(m, 'acta', None)
        if acta_obj:
            for vp in acta_obj.votos_partidos.all():
                votos_por_partido[vp.partido_id] = votos_por_partido.get(vp.partido_id, 0) + vp.votos

    ganador = None
    if votos_por_partido:
        top_partido_id = max(votos_por_partido, key=votos_por_partido.get)
        top_votos = votos_por_partido[top_partido_id]
        if top_votos > 0:
            ganador = PartidoPolitico.objects.filter(pk=top_partido_id).first()

    if not ganador:
        partidos_cp = PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=centro) |
            Q(integrantes__proceso=proceso, integrantes__centro_poblado=centro)
        ).distinct()
        if partidos_cp.count() == 1:
            ganador = partidos_cp.first()

    consolidado, created = ConsolidadoCentroPoblado.objects.get_or_create(
        centro_poblado=centro,
        proceso=proceso,
        defaults={'lista_ganadora': ganador}
    )
    if consolidado.lista_ganadora != ganador:
        consolidado.lista_ganadora = ganador
        consolidado.save()

    return consolidado

# --- CONSOLIDADO (SÓLO LECTURA/VISTA: Muestra ÚNICAMENTE los centros poblados que el usuario marcó manualmente con el check Proceso Finalizado / bloqueado=True) ---
def consolidado_report(request):
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    query = request.GET.get('q', '')

    # Sincronizar únicamente los centros poblados que fueron marcados manualmente como bloqueado=True
    centros_bloqueados = CentroPoblado.objects.filter(bloqueado=True).select_related('distrito', 'distrito__provincia')
    for cp in centros_bloqueados:
        sync_consolidado_centro_poblado(cp)

    # Filtrar ConsolidadoCentroPoblado EXCLUSIVAMENTE para centros poblados con bloqueado=True (check manual activo)
    resultados = ConsolidadoCentroPoblado.objects.filter(
        centro_poblado__bloqueado=True
    ).select_related(
        'proceso', 'centro_poblado', 'centro_poblado__distrito', 'centro_poblado__distrito__provincia', 'lista_ganadora'
    ).order_by('centro_poblado__distrito__nombre', 'centro_poblado__nombre')

    if proceso_id:
        try:
            resultados = resultados.filter(proceso_id=int(proceso_id))
        except ValueError:
            pass

    if distrito_id:
        try:
            resultados = resultados.filter(centro_poblado__distrito_id=int(distrito_id))
        except ValueError:
            pass

    if query:
        resultados = resultados.filter(
            Q(centro_poblado__nombre__icontains=query) |
            Q(centro_poblado__ubigeo__icontains=query) |
            Q(centro_poblado__distrito__nombre__icontains=query) |
            Q(lista_ganadora__nombre__icontains=query)
        )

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

    procesos = ProcesoElectoral.objects.all()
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
    proceso = consolidado.proceso

    # Verificar si el check "Proceso Finalizado" (centro.bloqueado) está activado
    if not centro.bloqueado:
        messages.warning(
            request,
            f'El informe consolidado de "{centro.nombre}" estará disponible una vez activada la casilla "🔒 Bloquear contenido (Proceso Finalizado)".'
        )
        if proceso and centro.distrito:
            return redirect('proceso_distrito_centro_detail', proceso_pk=proceso.id, distrito_pk=centro.distrito.id, pk=centro.id)
        return redirect('consolidado_report')

    mesas_qs = MesaElectoral.objects.filter(centro_poblado=centro, proceso=proceso).select_related('acta').prefetch_related('acta__votos_partidos', 'acta__votos_partidos__partido').order_by('numero_mesa')

    partidos = list(PartidoPolitico.objects.filter(
        Q(proceso=proceso, centro_poblado=centro) |
        Q(integrantes__proceso=proceso, integrantes__centro_poblado=centro) |
        Q(votos_mesas__acta__mesa__centro_poblado=centro, votos_mesas__acta__mesa__proceso=proceso)
    ).distinct().prefetch_related('integrantes').order_by('id'))

    total_validos = sum(m.acta.votos_validos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_blancos = sum(m.acta.votos_blancos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_nulos = sum(m.acta.votos_nulos for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_impugnados = sum(m.acta.votos_impugnados for m in mesas_qs if hasattr(m, 'acta') and m.acta)
    total_votos = total_validos + total_blancos + total_nulos + total_impugnados
    total_electores = sum(m.electores_habiles for m in mesas_qs)

    if cp_padron := getattr(centro, 'documento_padron', None):
        if cp_padron.cantidad_electores > 0:
            total_electores = cp_padron.cantidad_electores

    partidos_resultados = []
    for p in partidos:
        votos_p = VotoPartidoMesa.objects.filter(
            acta__mesa__centro_poblado=centro,
            acta__mesa__proceso=proceso,
            partido=p
        ).aggregate(total=Sum('votos'))['total'] or 0

        porcentaje = (votos_p / total_votos * 100) if total_votos > 0 else 0
        integrantes = list(p.integrantes.filter(proceso=proceso, centro_poblado=centro))

        partidos_resultados.append({
            'partido': p,
            'votos': votos_p,
            'porcentaje': round(porcentaje, 2),
            'porcentaje_str': f"{round(porcentaje, 2):.2f}",
            'integrantes': integrantes
        })

    pct_validos = f"{round((total_validos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_blancos = f"{round((total_blancos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_nulos = f"{round((total_nulos / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_impugnados = f"{round((total_impugnados / total_votos * 100), 2):.2f}" if total_votos > 0 else "0.00"
    pct_participacion = f"{round((total_votos / total_electores * 100), 2):.2f}" if total_electores > 0 else "0.00"

    # Construir la matriz de cruce de datos para la Sección 3 (Mesas vs Partidos y Categorías)
    mesas_list = list(mesas_qs)
    partidos_filas = []
    for p_res in partidos_resultados:
        p_obj = p_res['partido']
        votos_por_mesa = []
        for m in mesas_list:
            v_p = 0
            if hasattr(m, 'acta') and m.acta:
                v_p = VotoPartidoMesa.objects.filter(acta=m.acta, partido=p_obj).aggregate(t=Sum('votos'))['t'] or 0
            votos_por_mesa.append(v_p)

        partidos_filas.append({
            'partido': p_obj,
            'votos_mesas': votos_por_mesa,
            'total_partido': p_res['votos'],
            'porcentaje_str': p_res['porcentaje_str']
        })

    blancos_mesas = [m.acta.votos_blancos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    nulos_mesas = [m.acta.votos_nulos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    impugnados_mesas = [m.acta.votos_impugnados if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    validos_mesas = [m.acta.votos_validos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]
    totales_mesas = [m.acta.total_votos if (hasattr(m, 'acta') and m.acta) else 0 for m in mesas_list]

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
    """
    Inscribe y confirma oficialmente a la lista seleccionada/líder como Ganador Definitivo por Resolución (ONPE / MPH),
    incluso si obtuvo menos del 50% de votos válidos, declarándola oficial sin requerir segunda vuelta.
    """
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

            # Marcar el centro poblado como finalizado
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

def assign_user_crud_permissions(user, can_add, can_change, can_delete, can_view):
    from django.contrib.auth.models import Permission
    user.user_permissions.clear()
    codenames = []
    if can_add:
        codenames.extend(['add_centropoblado', 'add_procesoelectoral', 'add_partidopolitico', 'add_integrantelista', 'add_mesaelectoral', 'add_actaelectoral', 'add_documentoelectoral'])
    if can_change:
        codenames.extend(['change_centropoblado', 'change_procesoelectoral', 'change_partidopolitico', 'change_integrantelista', 'change_mesaelectoral', 'change_actaelectoral', 'change_documentoelectoral', 'change_consolidadocentropoblado'])
    if can_delete:
        codenames.extend(['delete_centropoblado', 'delete_procesoelectoral', 'delete_partidopolitico', 'delete_integrantelista', 'delete_mesaelectoral', 'delete_actaelectoral', 'delete_documentoelectoral', 'delete_consolidadocentropoblado'])
    if can_view:
        codenames.extend(['view_centropoblado', 'view_procesoelectoral', 'view_partidopolitico', 'view_integrantelista', 'view_mesaelectoral', 'view_actaelectoral', 'view_documentoelectoral', 'view_consolidadocentropoblado'])

    perms = Permission.objects.filter(codename__in=codenames)
    user.user_permissions.set(perms)
    user.is_staff = can_add or can_change or can_delete
    user.save()

# --- USUARIOS Y ANALÍTICA DE ACTIVIDAD DE AUDITORÍA POR OPERACIÓN CRUD ---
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

    # 1. Chart 1: Creaciones (Registros) por usuario
    c_total = RegistroAuditoria.objects.filter(accion='CREACION').count()
    user_c_list = []
    for u in users:
        cnt = RegistroAuditoria.objects.filter(usuario=u, accion='CREACION').count()
        pct = round(cnt / c_total * 100, 1) if c_total > 0 else 0.0
        user_c_list.append({'user': u, 'cnt': cnt, 'pct': pct})

    # 2. Chart 2: Modificaciones (Ediciones) por usuario
    m_total = RegistroAuditoria.objects.filter(accion='MODIFICACION').count()
    user_m_list = []
    for u in users:
        cnt = RegistroAuditoria.objects.filter(usuario=u, accion='MODIFICACION').count()
        pct = round(cnt / m_total * 100, 1) if m_total > 0 else 0.0
        user_m_list.append({'user': u, 'cnt': cnt, 'pct': pct})

    # 3. Chart 3: Eliminaciones (Borrado) por usuario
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

        usuarios_actividad.append({
            'usuario': u,
            'can_add': can_add,
            'can_change': can_change,
            'can_delete': can_delete,
            'can_view': can_view,
            'creaciones': u_c,
            'modificaciones': u_m,
            'eliminaciones': u_e,
            'total_acciones': u_c + u_m + u_e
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

def perfil_usuario(request):
    """
    Vista dedicada de Configuración de Perfil para el usuario actualmente autenticado.
    Permite actualizar su nombre de usuario, correo electrónico, contraseña y ver sus permisos y auditoría personal.
    """
    user = request.user if request.user.is_authenticated else User.objects.first()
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
                    from django.contrib.auth import update_session_auth_hash
                    update_session_auth_hash(request, user)
                user.save()

                log_audit(request, 'MODIFICACION', 'User', user.id, f"Actualización de Perfil de usuario: {username}")
                messages.success(request, 'Su perfil de usuario y contraseña han sido actualizados correctamente.')
                return redirect('perfil_usuario')

    # Actividad propia en auditoría (Últimas 5 actividades)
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

# --- CUSTOM ERROR PAGES ---
def custom_404(request, exception):
    return render(request, '404.html', status=404)

def custom_403(request, exception):
    return render(request, '403.html', status=403)

def custom_500(request):
    return render(request, '500.html', status=500)
