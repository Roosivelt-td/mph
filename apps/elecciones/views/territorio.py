import json
import io
import re
from pypdf import PdfWriter, PdfReader
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils.text import slugify
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.http import Http404
from django.db.models import Count, Sum, Q, IntegerField
from django.db.models.functions import Cast
from django.http import JsonResponse, HttpResponse
from django.urls import reverse
from django.contrib import messages

from apps.elecciones.models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral
from apps.territorio.models import Provincia, Distrito, CentroPoblado, Documento, TipoDocumento
from apps.partidos.models import PartidoPolitico
from apps.listas.models import TipoCargo
from apps.mesas.models import Mesa
from apps.actas.models import VotacionPartido
from apps.resultados.models import ConsolidadoCentroPoblado

from .utils import log_audit, is_valid_name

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

def validate_centro_poblado_completion(centro, proceso=None):
    errors = []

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
        for p in partidos_list:
            integrantes = list(p.integrantes.all())
            has_alcalde = any(i.tipo_cargo and 'Alcalde' in i.tipo_cargo.cargo for i in integrantes)
            regidores_count = sum(1 for i in integrantes if i.tipo_cargo and 'Regidor' in i.tipo_cargo.cargo)

            if not has_alcalde:
                errors.append(f"El partido '{p.nombre}' no tiene registrado un Candidato a Alcalde.")
            if not (3 <= regidores_count <= 6):
                errors.append(f"El partido '{p.nombre}' tiene {regidores_count} regidor(es); debe tener un mínimo de 3 y un máximo de 6 regidores.")

    if not centro.documento_padron or not centro.documento_padron.archivo:
        errors.append("Falta registrar el Padrón Electoral oficial de este centro poblado.")

    if not centro.documento_acta_completa or not centro.documento_acta_completa.archivo:
        errors.append("Falta registrar el Acta Electoral General Completa (CCPP).")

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
                from .consolidados import sync_consolidado_centro_poblado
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
                        doc = Documento(
                            nombre=pdf_name,
                            archivo=pdf_file,
                            tipo_documento=tipo_doc
                        )
                        doc._centro_poblado = centro
                        doc.save()
                        centro.documento_acta_completa = doc
                        log_audit(request, 'CREACION', 'Documento', centro.id, f"Registro de Acta Completa: {pdf_name}")
                        messages.success(request, 'Acta electoral completa registrada correctamente.')

            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success'})
            return redirect(request.META.get('HTTP_REFERER') or 'centro_poblado_detail', pk=pk)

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

                if centro.distrito and centro.distrito.provincia:
                    prov_s = slugify(centro.distrito.provincia.nombre).replace('-', '_').upper()
                    dist_s = slugify(centro.distrito.nombre).replace('-', '_').upper()
                    centro_s = slugify(centro.nombre).replace('-', '_').upper()
                    pass_key = f"documento/{prov_s}/{dist_s}/{centro_s}/padron_electoral/password.txt"
                    try:
                        if default_storage.exists(pass_key):
                            default_storage.delete(pass_key)
                    except Exception as err:
                        print(f"Error deleting password.txt: {err}")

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
                doc = Documento(
                    nombre=pdf_file.name,
                    archivo=pdf_file,
                    tipo_documento=tipo_doc,
                    clave=clave_pdf
                )
                doc._centro_poblado = centro
                doc.save()
                centro.documento_padron = doc
                log_audit(request, 'CREACION', 'Documento', centro.id, f"Registro de Padrón Electoral: {pdf_file.name}")
                messages.success(request, 'Padrón de electores registrado correctamente.')
            else:
                doc = Documento(
                    nombre='padron_electoral.pdf',
                    tipo_documento=tipo_doc,
                    clave=clave_pdf
                )
                doc._centro_poblado = centro
                doc.save()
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
    partidos_resultados = sorted(partidos_resultados, key=lambda x: x['partido'].orden if x['partido'].orden is not None else 0)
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
