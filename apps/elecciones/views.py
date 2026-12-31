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
from django.db import transaction
from django.db.models import Count, Sum, Q, Subquery, OuterRef, IntegerField, Max
from django.db.models.functions import Cast
from django.template.loader import render_to_string
from django.http import JsonResponse, HttpResponse
from django.urls import reverse
from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral
from apps.territorio.models import Provincia, Distrito, CentroPoblado, Documento, TipoDocumento

class DocumentoFileProxy:
    def __init__(self, wrapper):
        self.wrapper = wrapper

    def save(self, name, content, save=True):
        self.wrapper._pending_file = content
        self.wrapper.nombre = name
        if save:
            self.wrapper.save()

class DocumentoElectoralWrapper:
    def __init__(self, *args, **kwargs):
        self.nombre = kwargs.get('nombre', 'documento.pdf')
        self.tipo = kwargs.get('tipo', 'OTRO')
        self.clave = kwargs.get('clave', '')
        self.cantidad_electores = kwargs.get('cantidad_electores', 0)
        self.archivo = DocumentoFileProxy(self)
        self._pending_file = None
        self._doc_obj = None
        self.pk = None
        self.id = None

    def save(self, *args, **kwargs):
        tipo_nombre = 'Padrón Electoral' if self.tipo == 'PADRON' else ('Acta Electoral General' if self.tipo == 'ACTA_COMPLETA' else 'Documento')
        tipo_doc, _ = TipoDocumento.objects.get_or_create(nombre=tipo_nombre)
        file_to_save = self._pending_file if self._pending_file else None
        if self._doc_obj:
            self._doc_obj.nombre = self.nombre
            if file_to_save:
                self._doc_obj.archivo = file_to_save
            self._doc_obj.tipo_documento = tipo_doc
            self._doc_obj.save()
        else:
            self._doc_obj = Documento.objects.create(
                nombre=self.nombre,
                archivo=file_to_save,
                tipo_documento=tipo_doc
            )
        self.pk = self._doc_obj.pk
        self.id = self._doc_obj.id
        self.archivo = self._doc_obj.archivo

    def delete(self, *args, **kwargs):
        if self._doc_obj:
            self._doc_obj.delete()

    @property
    def url(self):
        return self._doc_obj.archivo.url if self._doc_obj and self._doc_obj.archivo else ''

    @classmethod
    def objects_create(cls, **kwargs):
        inst = cls(**kwargs)
        inst.save()
        return inst

class DocumentoElectoralManager:
    def create(self, **kwargs):
        return DocumentoElectoralWrapper.objects_create(**kwargs)
    def filter(self, *args, **kwargs):
        return Documento.objects.none()

class DocumentoElectoralProxy:
    objects = DocumentoElectoralManager()

    def __new__(cls, *args, **kwargs):
        return DocumentoElectoralWrapper(*args, **kwargs)

DocumentoElectoral = DocumentoElectoralProxy
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista, TipoCargo
from apps.mesas.models import MesaElectoral, Mesa
from apps.actas.models import Votacion, VotacionPartido, get_upload_path_acta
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

def parse_non_negative_int(value, field_label='El valor'):
    if value is None or str(value).strip() == '':
        return 0
    s = str(value).strip()
    if not re.fullmatch(r'\d+', s):
        raise ValueError(f'{field_label} debe ser un número entero mayor o igual a 0 (no se permiten negativos ni decimales).')
    return int(s)

def parse_mesa_number(value):
    s = str(value or '').strip()
    if not s:
        raise ValueError('El número de mesa es obligatorio.')
    if not re.fullmatch(r'\d+', s):
        raise ValueError('El número de mesa debe contener solo números enteros positivos (ej. 001, 002, 003).')
    num_val = int(s)
    if num_val < 1:
        raise ValueError('El número de mesa debe ser un entero mayor a 0 (ej. 001, 002, 003).')
    return f"{num_val:03d}"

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

        # Ensure every selected district has at least one centro poblado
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

# --- PROVINCIAS & DISTRITOS (PostgreSQL CRUD via Modals, Pagination & Sorting) ---
def provincia_create(request):
    if request.method == 'POST':
        try:
            nombre = request.POST.get('nombre')
            departamento = request.POST.get('departamento', 'Ayacucho')
            if nombre and is_valid_name(nombre):
                provincia, created = Provincia.objects.get_or_create(
                    nombre=nombre.strip(),
                    defaults={'nomb_departamento': departamento.strip() if departamento else 'Ayacucho'}
                )
                if created:
                    log_audit(request, 'CREACION', 'Provincia', provincia.id, f"Registro de la provincia: {nombre} ({departamento})")
                    messages.success(request, f'Provincia "{nombre}" registrada correctamente.')
                else:
                    messages.info(request, f'La provincia "{nombre}" ya se encontraba registrada.')

                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({
                        'status': 'success',
                        'id': provincia.id,
                        'nombre': provincia.nombre,
                        'departamento': provincia.departamento
                    })
            else:
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': 'Nombre inválido'}, status=400)
                messages.error(request, 'Ingrese un nombre de provincia válido (solo letras).')
        except Exception as e:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': str(e)}, status=400)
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

                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({
                        'status': 'success',
                        'id': distrito.id,
                        'nombre': distrito.nombre,
                        'provincia_nombre': provincia.nombre,
                        'departamento': provincia.departamento
                    })
            else:
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': 'Datos inválidos'}, status=400)
                messages.error(request, 'Complete un nombre de distrito válido (solo letras) y seleccione la provincia.')
        except Exception as e:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': str(e)}, status=400)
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

                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({
                        'status': 'success',
                        'id': cp.id,
                        'nombre': cp.nombre,
                        'distrito_nombre': distrito.nombre,
                        'provincia_nombre': distrito.provincia.nombre,
                        'ubigeo': cp.ubigeo or '--'
                    })
            else:
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return JsonResponse({'status': 'error', 'message': 'Datos inválidos'}, status=400)
                messages.error(request, 'Complete un nombre de centro poblado válido (solo letras) y el distrito.')
        except Exception as e:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': str(e)}, status=400)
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

    mesas_qs = centro.mesas.all().annotate(mesa_int=Cast('num_mesa', IntegerField())).order_by('mesa_int', 'num_mesa')
    if proceso:
        mesas_qs = mesas_qs.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso)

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

    mesas_qs = centro.mesas.all().annotate(mesa_int=Cast('num_mesa', IntegerField())).order_by('mesa_int', 'num_mesa')
    if proceso:
        mesas_qs = mesas_qs.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso)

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
        return NombreProceso.objects.filter(pk=int(val_str)).first()
    for p in NombreProceso.objects.all():
        p_slug = p.slug_nombre.lower()
        if (p_slug == val_str or
            p_slug.replace('_', '') == val_str.replace('_', '') or
            (f"mph{p.fecha.year}".lower() == val_str if p.fecha else False)):
            return p
    clean_val = val_str.replace('_', ' ').strip()
    words = [w for w in clean_val.split() if len(w) > 2]
    qs = NombreProceso.objects.all()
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

    # 1. Al menos un partido político registrado
    if proceso:
        partidos_qs = PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=centro) |
            Q(centro_poblado__isnull=True, proceso=proceso) |
            Q(centro_poblado=centro)
        ).distinct()
    else:
        partidos_qs = PartidoPolitico.objects.filter(centro_poblado=centro).distinct()

    partidos_list = list(partidos_qs)
    if not partidos_list:
        errors.append("Debe registrar al menos un partido político en el centro poblado.")
    else:
        # 2. En cada partido: 1 alcalde y mínimo 3 a 6 regidores
        for p in partidos_list:
            integrantes = list(p.integrantes.all())
            has_alcalde = any(i.tipo_cargo and 'Alcalde' in i.tipo_cargo.cargo for i in integrantes)
            regidores_count = sum(1 for i in integrantes if i.tipo_cargo and 'Regidor' in i.tipo_cargo.cargo)

            if not has_alcalde:
                errors.append(f"El partido '{p.nombre}' no tiene registrado un Candidato a Alcalde.")
            if not (3 <= regidores_count <= 6):
                errors.append(f"El partido '{p.nombre}' tiene {regidores_count} regidor(es); debe tener un mínimo de 3 y un máximo de 6 regidores.")

    # 3. Padrón electoral registrado
    if not centro.documento_padron or not centro.documento_padron.archivo:
        errors.append("Falta registrar el Padrón Electoral oficial de este centro poblado.")

    # 4. Acta electoral general completa registrada
    if not centro.documento_acta_completa or not centro.documento_acta_completa.archivo:
        errors.append("Falta registrar el Acta Electoral General Completa (CCPP).")

    # 5. Mesas registradas con su acta electoral correspondiente y en orden correlativo (001, 002, 003...)
    mesas_qs = Mesa.objects.filter(
        votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado=centro
    )
    if proceso:
        mesas_qs = mesas_qs.filter(votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso)
    mesas_qs = list(mesas_qs.distinct().prefetch_related('votaciones__documento_acta_individual'))

    if not mesas_qs:
        errors.append("Debe registrar al menos una mesa electoral.")
    else:
        mesa_nums = []
        for m in mesas_qs:
            num_str = str(m.num_mesa).strip()
            if num_str.isdigit():
                mesa_nums.append(int(num_str))

            # Verificar acta de mesa
            votacion = m.votaciones.filter(proceso_electoral__proceso_centro_poblado__centro_poblado=centro).first() if proceso else m.votaciones.first()
            acta_doc = votacion.documento_acta_individual if votacion else None
            if not acta_doc or not acta_doc.archivo:
                errors.append(f"La Mesa N° {m.num_mesa} no tiene registrada su acta electoral individual.")

        if mesa_nums:
            mesa_nums.sort()
            expected = list(range(1, len(mesa_nums) + 1))
            if mesa_nums != expected or mesa_nums[0] != 1:
                errors.append("Las mesas electorales no están en orden correlativo correcto (ej. 001, 002, 003...). Se detectó una discontinuidad o falta el número inicial 001.")

    return errors

def centro_poblado_detail(request, pk, proceso_pk=None, distrito_pk=None):
    distrito = resolve_distrito(distrito_pk) if distrito_pk else None
    centro = resolve_centro(pk, distrito=distrito)
    if not centro:
        centro = get_object_or_404(CentroPoblado, pk=int(pk)) if str(pk).isdigit() else get_object_or_404(CentroPoblado, nombre__icontains=str(pk).replace('_', ' '))

    proceso = resolve_proceso(proceso_pk) if proceso_pk else None
    if not proceso and request.POST and request.POST.get('proceso_id'):
        proceso = NombreProceso.objects.filter(pk=int(request.POST.get('proceso_id'))).first()
    if not proceso and centro.distrito:
        proceso = NombreProceso.objects.filter(provincia=centro.distrito.provincia).first() or NombreProceso.objects.first()
    if not proceso:
        proceso = NombreProceso.objects.first()

    if request.method == 'POST':
        if 'action_toggle_bloqueo' in request.POST:
            bloqueado_val = (
                request.POST.get('bloqueo') in ['true', '1', 'True', True] or
                request.POST.get('bloqueado') in ['true', '1', 'True', True]
            )
            check_only = request.POST.get('bloqueo_check_only') == '1'
            proceso = resolve_proceso(proceso_pk) if proceso_pk else None
            if not proceso and request.POST.get('proceso_id'):
                proceso = ProcesoElectoral.objects.filter(pk=int(request.POST.get('proceso_id'))).first()
            if not proceso:
                proceso = ProcesoElectoral.objects.filter(distritos=centro.distrito).first() or ProcesoElectoral.objects.first()

            proceso_nombre_obj = proceso.nombre_proceso if hasattr(proceso, 'nombre_proceso') else (proceso if isinstance(proceso, NombreProceso) else NombreProceso.objects.first())
            if proceso_nombre_obj:
                ProcesoCentroPoblado.objects.get_or_create(
                    nombre_proceso=proceso_nombre_obj,
                    centro_poblado=centro,
                    defaults={'nombre': proceso_nombre_obj.nombre, 'fecha': proceso_nombre_obj.fecha}
                )

            errors = validate_centro_poblado_completion(centro, proceso)
            if check_only:
                return JsonResponse({'status': 'success', 'errors': errors})

            if bloqueado_val:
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
                    if doc and doc.archivo:
                        try:
                            doc.archivo.delete(save=False)
                        except Exception as e:
                            print("Error deleting acta completa archivo:", e)
                    if doc:
                        doc.delete()
                    log_audit(request, 'ELIMINACION', 'Documento', centro.id, f"Eliminación de Acta Completa para {centro.nombre}")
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
                    tipo_doc, _ = TipoDocumento.objects.get_or_create(nombre='Acta Electoral General')
                    if centro.documento_acta_completa:
                        doc = centro.documento_acta_completa
                        if doc.archivo:
                            try:
                                doc.archivo.delete(save=False)
                            except Exception as e:
                                print("Error deleting old acta completa pdf:", e)
                        doc.archivo = pdf_file
                        doc.nombre = pdf_name
                        doc.tipo_documento = tipo_doc
                        doc.save()
                        log_audit(request, 'MODIFICACION', 'Documento', centro.id, f"Actualización de Acta Completa para {centro.nombre}")
                        messages.success(request, 'Acta electoral completa actualizada correctamente.')
                    else:
                        doc = Documento.objects.create(
                            nombre=pdf_name,
                            archivo=pdf_file,
                            tipo_documento=tipo_doc
                        )
                        centro.documento_acta_completa = doc
                        log_audit(request, 'CREACION', 'Documento', centro.id, f"Registro de Acta Completa: {pdf_name}")
                        messages.success(request, 'Acta electoral completa registrada correctamente.')

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success'})
            return redirect(request.META.get('HTTP_REFERER') or 'centro_poblado_detail', pk=pk)

    # Handle Padrón upload / update / delete via POST
    if request.method == 'POST' and ('action_padron' in request.POST or 'action_padron_delete' in request.POST):
        if 'action_padron_delete' in request.POST or request.POST.get('action_padron') == 'delete':
            if centro.documento_padron:
                doc = centro.documento_padron
                centro.documento_padron = None
                if doc and doc.archivo:
                    try:
                        doc.archivo.delete(save=False)
                    except Exception as e:
                        print("Error deleting padron archivo:", e)
                if doc:
                    doc.delete()
                log_audit(request, 'ELIMINACION', 'Documento', centro.id, f"Eliminación de Padrón Electoral para {centro.nombre}")
                messages.success(request, 'Padrón electoral eliminado correctamente.')
        else:
            pdf_file = request.FILES.get('pdf_file')
            clave_pdf = request.POST.get('pdf_password', '').strip()
            electores_padron_str = request.POST.get('electores_padron', '0').strip()
            electores_padron = max(0, int(electores_padron_str)) if electores_padron_str.isdigit() else 0

            proc_cp = ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado=centro).first() if proceso else ProcesoCentroPoblado.objects.filter(centro_poblado=centro).first()
            pe_obj = ProcesoElectoral.objects.filter(proceso_centro_poblado=proc_cp).first() if proc_cp else None
            mesas_qs = Mesa.objects.filter(
                votaciones__proceso_electoral=pe_obj
            ).distinct() if pe_obj else Mesa.objects.none()

            electores_habiles_sum = 0
            for m in mesas_qs:
                vot = m.votaciones.filter(proceso_electoral=pe_obj).first() if pe_obj else m.votaciones.first()
                electores_habiles_sum += (vot.cantidad_votantes if vot else 300)
            centro.cantidad_padron = electores_habiles_sum
            centro.save()

            tipo_doc, _ = TipoDocumento.objects.get_or_create(nombre='Padrón Electoral')

            if centro.documento_padron:
                doc = centro.documento_padron
                if pdf_file:
                    if doc.archivo:
                        try:
                            doc.archivo.delete(save=False)
                        except Exception as e:
                            print("Error deleting old padron pdf:", e)
                    doc.archivo = pdf_file
                    doc.nombre = pdf_file.name
                doc.tipo_documento = tipo_doc
                if clave_pdf:
                    doc.clave = clave_pdf
                doc.save()
                log_audit(request, 'MODIFICACION', 'Documento', centro.id, f"Actualización de Padrón Electoral para {centro.nombre}")
                messages.success(request, 'Padrón de electores actualizado correctamente.')
            elif pdf_file:
                doc = Documento.objects.create(
                    nombre=pdf_file.name,
                    archivo=pdf_file,
                    tipo_documento=tipo_doc,
                    clave=clave_pdf
                )
                centro.documento_padron = doc
                log_audit(request, 'CREACION', 'Documento', centro.id, f"Registro de Padrón Electoral: {pdf_file.name}")
                messages.success(request, 'Padrón de electores registrado correctamente.')
            else:
                doc = Documento.objects.create(
                    nombre='padron_electoral.pdf',
                    tipo_documento=tipo_doc,
                    clave=clave_pdf
                )
                centro.documento_padron = doc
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
                doc = Documento.objects.filter(pk=doc_id).first()
                if doc:
                    doc_nombre = doc.nombre
                    doc.delete()
                    log_audit(request, 'ELIMINACION', 'Documento', centro.id, f"Eliminación de Documento: {doc_nombre}. Motivo: {motivo}")
                    messages.success(request, f'Documento "{doc_nombre}" eliminado correctamente.')
        elif 'action_editar_documento' in request.POST:
            doc_id = request.POST.get('documento_id')
            if doc_id:
                doc = Documento.objects.filter(pk=doc_id).first()
                if doc:
                    nombre_doc = request.POST.get('nombre_documento', '').strip()
                    tipo_nombre = request.POST.get('tipo_documento', 'Documento Adicional').strip()
                    pdf_file = request.FILES.get('archivo_pdf')

                    if nombre_doc:
                        doc.nombre = nombre_doc
                    tipo_doc_obj, _ = TipoDocumento.objects.get_or_create(nombre=tipo_nombre or 'Documento Adicional')
                    doc.tipo_documento = tipo_doc_obj
                    if pdf_file:
                        doc._centro_poblado = centro
                        doc.archivo = pdf_file
                    doc.save()
                    log_audit(request, 'MODIFICACION', 'Documento', centro.id, f"Actualización de Documento: {doc.nombre}")
                    messages.success(request, f'Documento "{doc.nombre}" actualizado correctamente.')
        else:
            nombre_doc = request.POST.get('nombre_documento', '').strip()
            tipo_nombre = request.POST.get('tipo_documento', 'Documento Adicional').strip()
            pdf_file = request.FILES.get('archivo_pdf')

            if pdf_file or nombre_doc:
                final_nombre = nombre_doc or (pdf_file.name if pdf_file else 'Documento Sin Nombre')
                tipo_doc_obj, _ = TipoDocumento.objects.get_or_create(nombre=tipo_nombre or 'Documento Adicional')
                doc = Documento(
                    nombre=final_nombre,
                    archivo=pdf_file,
                    tipo_documento=tipo_doc_obj
                )
                doc._centro_poblado = centro
                doc.save()
                log_audit(request, 'CREACION', 'Documento', centro.id, f"Registro de Documento: {final_nombre}")
                messages.success(request, f'Documento "{final_nombre}" registrado correctamente.')

                if tipo_nombre == 'PADRON' and not centro.documento_padron:
                    centro.documento_padron = doc
                    centro.save()
                elif tipo_nombre == 'ACTA_COMPLETA' and not centro.documento_acta_completa:
                    centro.documento_acta_completa = doc
                    centro.save()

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
                proceso = NombreProceso.objects.filter(pk=int(p_param)).first()
            except ValueError:
                pass

    if not proceso:
        proceso = ProcesoCentroPoblado.objects.filter(centro_poblado__distrito=centro.distrito).first().nombre_proceso if ProcesoCentroPoblado.objects.filter(centro_poblado__distrito=centro.distrito).exists() else NombreProceso.objects.first()

    # Control de acceso: Verificar si el distrito del centro poblado está activo en el proceso electoral
    if proceso and not ProcesoCentroPoblado.objects.filter(nombre_proceso=proceso, centro_poblado__distrito=centro.distrito).exists():
        messages.error(request, f'Acceso denegado: El centro poblado "{centro.nombre}" ({centro.distrito.nombre}) no está activo para el proceso electoral seleccionado.')
        return redirect('procesos_list')

    mesas_qs = Mesa.objects.filter(
        votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado=centro,
        votaciones__proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso
    ).distinct().prefetch_related('votaciones__documento_acta_individual', 'votaciones_partidos__partidos_politicos') if proceso else Mesa.objects.none()

    padron_registrado = False
    if proceso:
        partidos = list(PartidoPolitico.objects.filter(
            Q(proceso=proceso, centro_poblado=centro) |
            Q(centro_poblado__isnull=True, proceso=proceso) |
            Q(centro_poblado=centro)
        ).distinct().order_by('orden', 'id'))
    else:
        partidos = list(PartidoPolitico.objects.filter(centro_poblado=centro).distinct().order_by('orden', 'id'))

    mesas_data = []
    for m in mesas_qs:
        votacion = m.votaciones.filter(proceso_electoral__proceso_centro_poblado__nombre_proceso=proceso).first() if proceso else m.votaciones.first()
        acta_pdf = votacion.documento_acta_individual.archivo.url if (votacion and votacion.documento_acta_individual and votacion.documento_acta_individual.archivo) else ''

        votos_blancos = votacion.voto_blanco if votacion else 0
        votos_nulos = votacion.voto_nulo if votacion else 0
        votos_impugnados = votacion.voto_impugnado if votacion else 0

        votos_partidos_dict = {}
        votos_validos = 0
        if votacion:
            for vp in votacion.mesa.votaciones_partidos.all():
                votos_partidos_dict[str(vp.partidos_politicos_id)] = vp.cantidad
                votos_validos += vp.cantidad

        electores_habiles_val = votacion.cantidad_votantes if votacion else 0
        total_votos_mesa = votos_validos + votos_blancos + votos_nulos + votos_impugnados

        mesas_data.append({
            'id': m.id,
            'numero_mesa': m.num_mesa,
            'electores_habiles': electores_habiles_val,
            'acta': votacion,
            'votos_validos': votos_validos,
            'votos_blancos': votos_blancos,
            'votos_nulos': votos_nulos,
            'votos_impugnados': votos_impugnados,
            'total_votos': total_votos_mesa,
            'votos_partidos': votos_partidos_dict,
            'votos_partidos_json': json.dumps(votos_partidos_dict),
            'acta_pdf_url': acta_pdf
        })

    mesas_data.sort(key=lambda m: (
        int(re.sub(r'\D', '', str(m['numero_mesa']))) if re.sub(r'\D', '', str(m['numero_mesa'])) else 0,
        str(m['numero_mesa'])
    ))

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

    partidos_resultados = []
    for p in partidos:
        votos_p = VotacionPartido.objects.filter(
            partidos_politicos=p
        ).aggregate(total=Sum('cantidad'))['total'] or 0

        porcentaje = (votos_p / total_votos * 100) if total_votos > 0 else 0
        porcentaje_val = round(porcentaje, 2)

        integrantes = list(p.integrantes.all())
        real_integrantes = [i for i in integrantes if i.nombre and i.nombre.strip()]

        alcalde_obj = next((i for i in real_integrantes if i.tipo_cargo and 'Alcalde' in i.tipo_cargo.cargo), real_integrantes[0] if real_integrantes else None)
        alcalde_nombre = alcalde_obj.nombre if alcalde_obj else None
        regidores_objs = [i for i in real_integrantes if i != alcalde_obj]

        expediente_doc = p.expediente_pdf.url if p.expediente_pdf else None

        tipo_cargos_dict = {tc.id: tc.cargo for tc in TipoCargo.objects.all()}

        integrantes_json_list = []
        for i in real_integrantes:
            cargo_id = i.tipo_cargo.id if i.tipo_cargo else ''
            cargo_name = tipo_cargos_dict.get(cargo_id, 'Regidor')
            integrantes_json_list.append({
                'cargo': cargo_id,
                'cargo_nombre': cargo_name,
                'nombres_apellidos': i.nombre,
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
            'integrantes': [i.nombre for i in regidores_objs],
            'integrantes_json': json.dumps(integrantes_json_list),
            'expediente_pdf': expediente_doc
        })

    ganador = max(partidos_resultados, key=lambda x: x['votos']) if (partidos_resultados and any(x['votos'] > 0 for x in partidos_resultados)) else None
    max_votos = max((res['votos'] for res in partidos_resultados), default=0)
    for res in partidos_resultados:
        rel = (res['votos'] / max_votos * 100) if max_votos > 0 else 0.0
        res['porcentaje_relativo'] = f"{rel:.2f}"
    partidos_resultados = sorted(partidos_resultados, key=lambda x: x['votos'], reverse=True)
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
        votacion = m.get('acta')
        acta_doc = getattr(votacion, 'documento_acta_individual', None) if votacion else None
        acta_pdf_url = acta_doc.archivo.url if (acta_doc and acta_doc.archivo) else ''
        mesas_map[str(m['id'])] = {
            'id': str(m['id']),
            'numero_mesa': str(m['numero_mesa']),
            'electores_habiles': m['electores_habiles'],
            'votos_validos': m['votos_validos'],
            'votos_blancos': m['votos_blancos'],
            'votos_nulos': m['votos_nulos'],
            'votos_impugnados': m['votos_impugnados'],
            'total_votos': m['total_votos'],
            'votos_partidos': m['votos_partidos'],
            'acta_pdf': acta_pdf_url
        }

    cp_slug = slugify(centro.nombre).replace('-', '_').lower()
    padron_id = centro.documento_padron.pk if (centro.documento_padron and hasattr(centro.documento_padron, 'pk')) else None
    acta_completa_id = centro.documento_acta_completa.pk if (centro.documento_acta_completa and hasattr(centro.documento_acta_completa, 'pk')) else None

    documentos_qs = Documento.objects.filter(archivo__icontains=f"/{cp_slug}/")
    if padron_id:
        documentos_qs = documentos_qs.exclude(pk=padron_id)
    if acta_completa_id:
        documentos_qs = documentos_qs.exclude(pk=acta_completa_id)

    documentos_qs = documentos_qs.exclude(
        Q(nombre__istartswith='Acta Mesa') |
        Q(tipo_documento__nombre__icontains='Acta Electoral Individual') |
        Q(tipo_documento__nombre__icontains='Mesa')
    )

    documentos_registrados = list(documentos_qs.distinct().order_by('-fecha_creacion'))

    proc_cp, _ = ProcesoCentroPoblado.objects.get_or_create(
        nombre_proceso=proceso,
        centro_poblado=centro,
        defaults={'nombre': proceso.nombre, 'fecha': proceso.fecha}
    )
    proceso_electoral_obj, _ = ProcesoElectoral.objects.get_or_create(
        proceso_centro_poblado=proc_cp
    )

    consolidado_obj = ConsolidadoCentroPoblado.objects.filter(centro_poblado=centro, proceso=proceso_electoral_obj).first()
    if not consolidado_obj:
        consolidado_obj = ConsolidadoCentroPoblado.objects.create(
            centro_poblado=centro,
            proceso=proceso_electoral_obj,
            observaciones=f'Consolidado automático de {centro.nombre}'
        )

    completion_errors = validate_centro_poblado_completion(centro, proceso)

    all_mesas_db = Mesa.objects.all()
    registered_mesa_numbers = set(
        f"{int(str(m['numero_mesa']).strip()):03d}" if str(m['numero_mesa']).strip().isdigit() else str(m['numero_mesa']).strip()
        for m in mesas_data
    )
    mesas_disponibles = sorted(
        {
            f"{int(str(m.num_mesa).strip()):03d}"
            for m in all_mesas_db
            if str(m.num_mesa).strip().isdigit() and int(str(m.num_mesa).strip()) >= 1 and f"{int(str(m.num_mesa).strip()):03d}" not in registered_mesa_numbers
        },
        key=lambda x: int(x)
    )

    padron_password = ''
    if centro.documento_padron and centro.documento_padron.clave:
        padron_password = centro.documento_padron.clave
    elif centro.distrito and centro.distrito.provincia:
        prov_s = slugify(centro.distrito.provincia.nombre).replace('-', '_').upper()
        dist_s = slugify(centro.distrito.nombre).replace('-', '_').upper()
        centro_s = slugify(centro.nombre).replace('-', '_').upper()
        pass_key = f"documento/{prov_s}/{dist_s}/{centro_s}/padron_electoral/password.txt"
        try:
            if default_storage.exists(pass_key):
                with default_storage.open(pass_key, 'r') as f:
                    content = f.read()
                    padron_password = content.decode('utf-8').strip() if isinstance(content, bytes) else str(content).strip()
        except Exception as e:
            print("Error reading password.txt:", e)

    return render(request, 'dashboard/centro_poblado_detail.html', {
        'centro': centro,
        'proceso': proceso,
        'centro_bloqueado': proc_cp.bloqueado,
        'consolidado': consolidado_obj,
        'mesas': mesas_data,
        'mesas_disponibles': mesas_disponibles,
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
        'partidos_map': partidos_map,
        'mesas_map': mesas_map,
        'mesas_map_json': json.dumps(mesas_map),
        'pct_participacion': pct_participacion,
        'participacion_mayor_50': participacion_mayor_50,
        'documentos_registrados': documentos_registrados,
        'completion_errors': completion_errors,
        'padron_password': padron_password,
        'tipos_cargo': TipoCargo.objects.all().order_by('id'),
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

import json

# --- PARTIDOS POLITICOS (PostgreSQL CRUD via Modals, Pagination & Sorting) ---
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
            print("DEBUG INTEGRANTES RAW:", integrantes_raw)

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
            print("DEBUG INTEGRANTES RAW:", integrantes_raw)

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
            print("DEBUG INTEGRANTES UPDATE RAW:", integrantes_raw)

            if integrantes_raw is not None and integrantes_raw != '':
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

        # Ajustar cantidad_votantes en cada Votacion afectada por los votos de este partido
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

# --- LISTAS ---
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

# --- MESAS ---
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
                import base64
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
                # Ensure ProcesoCentroPoblado and ProcesoElectoral exist
                proc_cp, _ = ProcesoCentroPoblado.objects.get_or_create(
                    nombre_proceso=proceso_nombre,
                    centro_poblado=centro,
                    defaults={'nombre': proceso_nombre.nombre if proceso_nombre else 'Proceso', 'fecha': proceso_nombre.fecha if proceso_nombre else '2026-01-01'}
                )
                proceso_electoral_obj, _ = ProcesoElectoral.objects.get_or_create(
                    proceso_centro_poblado=proc_cp
                )

                # Check if this mesa number is already registered for this centro poblado and proceso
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

                # Create Mesa
                mesa = Mesa.objects.create(num_mesa=numero_mesa_fmt)

                # Save optional acta document in documentos table if uploaded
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

                # Create Votacion record (mesa acta summary)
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

                # Save party votes in VotacionPartido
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
                import base64
                try:
                    imgstr = acta_pdf_base64.split(';base64,')[-1]
                    filename = request.POST.get('acta_pdf_filename') or f"acta_{numero_mesa_fmt}.pdf"
                    if '.' not in filename:
                        filename = f"{filename}.pdf"
                    acta_pdf = ContentFile(base64.b64decode(imgstr), name=filename)
                except Exception as e:
                    print("Error decoding base64 PDF in mesa_update:", e)

            # Sum party votes (automatically calculated on backend)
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

# --- ACTAS ---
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

        if cp.documento_padron and cp.documento_padron.archivo:
            acta_pdf_url = cp.documento_padron.archivo.url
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
    from datetime import datetime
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

# --- CONSOLIDADO (SÓLO LECTURA/VISTA: Muestra ÚNICAMENTE los centros poblados que el usuario marcó manualmente con el check Proceso Finalizado / bloqueado=True) ---
def consolidado_report(request):
    proceso_id = request.GET.get('proceso_id', '')
    distrito_id = request.GET.get('distrito_id', '')
    query = request.GET.get('q', '')

    # Sincronizar únicamente los centros poblados que fueron marcados manualmente como bloqueado=True
    centros_bloqueados = CentroPoblado.objects.filter(procesos_centros__bloqueado=True).distinct().select_related('distrito', 'distrito__provincia')
    for cp in centros_bloqueados:
        sync_consolidado_centro_poblado(cp)

    # Filtrar ConsolidadoCentroPoblado EXCLUSIVAMENTE para centros poblados con bloqueado=True (check manual activo)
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

    # Deduplicar por centro_poblado para que nunca aparezca 2 veces el mismo centro poblado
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
    from datetime import datetime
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

    # Verificar si el check "Proceso Finalizado" (centro.bloqueado) está activado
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
    from datetime import datetime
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
