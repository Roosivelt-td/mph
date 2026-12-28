from django.db import models
from django.utils.text import slugify

def hierarchical_upload_path(instance, filename):
    prov = "huamanga"
    dist = "distrito"
    cpub = "centro_poblado"
    partido_name = "partido_general"

    model_name = instance.__class__.__name__
    cp = getattr(instance, 'centro_poblado', None) or getattr(instance, '_centro_poblado', None)
    part = getattr(instance, '_partido', None)

    if model_name == 'PartidoPolitico':
        cp = instance.centro_poblado
        part = instance
    elif model_name == 'IntegranteLista':
        part = getattr(instance, 'partidos_politicos', None)

    if part:
        cp = cp or getattr(part, 'centro_poblado', None)
        partid_val = getattr(part, 'nombre', None) or getattr(part, 'partido_politico', None) or 'partido'
        partido_name = str(partid_val).strip().lower().replace(' ', '_')

    if not cp and instance and instance.pk and hasattr(instance, 'votaciones_actas'):
        try:
            v = instance.votaciones_actas.first()
            if v and v.mesa and v.mesa.votaciones.first():
                pe = v.mesa.votaciones.first().proceso_electoral
                if pe and pe.proceso_centro_poblado:
                    cp = pe.proceso_centro_poblado.centro_poblado
        except Exception:
            pass

    if not cp:
        from apps.territorio.models import CentroPoblado
        cp = CentroPoblado.objects.first()

    if cp:
        if cp.distrito and cp.distrito.provincia:
            prov = cp.distrito.provincia.nombre
        if cp.distrito:
            dist = cp.distrito.nombre
        cpub = cp.nombre

    prov_str = str(prov).strip().lower().replace(' ', '_')
    dist_str = str(dist).strip().lower().replace(' ', '_')
    cp_str = str(cpub).strip().lower().replace(' ', '_')

    ext = filename.split('.')[-1] if '.' in filename else 'pdf'

    if model_name == 'PartidoPolitico':
        file_lower = str(filename).lower()
        if 'logo' in file_lower or (hasattr(instance, 'logo') and instance.logo == filename):
            new_filename = f"logo_{partido_name}.{ext}"
            return f"documento_electoral/{prov_str}/{dist_str}/{cp_str}/partidos/{partido_name}/multimedia/logos/{new_filename}"
        else:
            new_filename = f"expediente_{partido_name}.{ext}"
            return f"documento_electoral/{prov_str}/{dist_str}/{cp_str}/partidos/{partido_name}/multimedia/integrantes/{new_filename}"

    tipo_nombre = instance.tipo_documento.nombre.lower() if hasattr(instance, 'tipo_documento') and instance.tipo_documento else 'otro'
    if 'padron' in tipo_nombre or 'padrón' in tipo_nombre:
        new_filename = f"padron_general-{cp_str}.{ext}"
        return f"documento_electoral/{prov_str}/{dist_str}/{cp_str}/pdf/padron_electoral/{new_filename}"
    elif 'general' in tipo_nombre or 'acta electoral general' in tipo_nombre or 'acta completa' in tipo_nombre:
        new_filename = f"acta_electoral-{cp_str}.{ext}"
        return f"documento_electoral/{prov_str}/{dist_str}/{cp_str}/pdf/acta_completa/{new_filename}"
    elif 'individual' in tipo_nombre or 'mesa' in tipo_nombre:
        num_m = getattr(instance, '_numero_mesa', None)
        if not num_m and instance and instance.pk and hasattr(instance, 'votaciones_actas'):
            try:
                v = instance.votaciones_actas.first()
                if v and v.mesa:
                    num_m = str(v.mesa.num_mesa)
            except Exception:
                pass
        if not num_m:
            num_m = "001"
        num_m_str = str(num_m).strip().zfill(3)
        new_filename = f"acta_{num_m_str}.{ext}"
        return f"documento_electoral/{prov_str}/{dist_str}/{cp_str}/pdf/actas_individuales/{new_filename}"
    else:
        return f"documento_electoral/{prov_str}/{dist_str}/{cp_str}/otros/{filename}"

documento_hierarchical_upload_path = hierarchical_upload_path

class Provincia(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    nomb_departamento = models.CharField(max_length=100, default='Ayacucho', verbose_name="Departamento")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    @property
    def departamento(self):
        return self.nomb_departamento

    def __str__(self):
        return f"{self.nombre} ({self.nomb_departamento})"

    class Meta:
        db_table = 'provincia'
        verbose_name = 'Provincia'
        verbose_name_plural = 'Provincias'
        ordering = ['nombre']

class Distrito(models.Model):
    provincia = models.ForeignKey(Provincia, on_delete=models.CASCADE, related_name='distritos')
    nombre = models.CharField(max_length=100)
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return f"{self.nombre} - {self.provincia.nombre}"

    @property
    def slug_nombre(self):
        return slugify(self.nombre).replace('-', '_')

    class Meta:
        db_table = 'distrito'
        verbose_name = 'Distrito'
        verbose_name_plural = 'Distritos'
        ordering = ['nombre']

class CentroPoblado(models.Model):
    distrito = models.ForeignKey(Distrito, on_delete=models.CASCADE, related_name='centros_poblados')
    nombre = models.CharField(max_length=150)
    ubigeo = models.CharField(max_length=10, blank=True, null=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return f"{self.nombre} - {self.distrito.nombre}"

    @property
    def slug_nombre(self):
        return slugify(self.nombre).replace('-', '_')

    @property
    def bloqueado(self):
        from apps.elecciones.models import ProcesoCentroPoblado
        return ProcesoCentroPoblado.objects.filter(centro_poblado=self, bloqueado=True).exists()

    @bloqueado.setter
    def bloqueado(self, value):
        from apps.elecciones.models import ProcesoCentroPoblado, NombreProceso
        qs = ProcesoCentroPoblado.objects.filter(centro_poblado=self)
        if qs.exists():
            qs.update(bloqueado=value)
        else:
            proceso_default = NombreProceso.objects.first()
            if proceso_default:
                ProcesoCentroPoblado.objects.get_or_create(
                    centro_poblado=self,
                    nombre_proceso=proceso_default,
                    defaults={'nombre': proceso_default.nombre, 'fecha': proceso_default.fecha, 'bloqueado': value}
                )

    @property
    def mesas(self):
        from apps.mesas.models import Mesa
        return Mesa.objects.filter(
            votaciones__proceso_electoral__proceso_centro_poblado__centro_poblado=self
        ).distinct()

    @property
    def documento_padron(self):
        from apps.elecciones.models import ProcesoCentroPoblado
        p_cp = ProcesoCentroPoblado.objects.filter(centro_poblado=self).first()
        return p_cp.documentos if p_cp else None

    @documento_padron.setter
    def documento_padron(self, value):
        from apps.elecciones.models import ProcesoCentroPoblado, NombreProceso
        p_cp = ProcesoCentroPoblado.objects.filter(centro_poblado=self).first()
        if not p_cp:
            proceso_first = NombreProceso.objects.first()
            if proceso_first:
                p_cp, _ = ProcesoCentroPoblado.objects.get_or_create(
                    centro_poblado=self,
                    nombre_proceso=proceso_first,
                    defaults={'nombre': proceso_first.nombre, 'fecha': proceso_first.fecha}
                )
        if p_cp:
            p_cp.documentos = value
            p_cp.save()

    @property
    def documento_acta_completa(self):
        from apps.elecciones.models import ProcesoCentroPoblado, ProcesoElectoral
        p_cp = ProcesoCentroPoblado.objects.filter(centro_poblado=self).first()
        if p_cp:
            pe = ProcesoElectoral.objects.filter(proceso_centro_poblado=p_cp).first()
            return pe.documento_acta_completa if pe else None
        return None

    @documento_acta_completa.setter
    def documento_acta_completa(self, value):
        from apps.elecciones.models import ProcesoCentroPoblado, ProcesoElectoral, NombreProceso
        p_cp = ProcesoCentroPoblado.objects.filter(centro_poblado=self).first()
        if not p_cp:
            proceso_first = NombreProceso.objects.first()
            if proceso_first:
                p_cp, _ = ProcesoCentroPoblado.objects.get_or_create(
                    centro_poblado=self,
                    nombre_proceso=proceso_first,
                    defaults={'nombre': proceso_first.nombre, 'fecha': proceso_first.fecha}
                )
        if p_cp:
            pe, _ = ProcesoElectoral.objects.get_or_create(proceso_centro_poblado=p_cp)
            pe.documento_acta_completa = value
            pe.save()

    class Meta:
        db_table = 'centro_poblado'
        verbose_name = 'Centro Poblado'
        verbose_name_plural = 'Centros Poblados'

class TipoDocumento(models.Model):
    nombre = models.CharField(max_length=100, unique=True, verbose_name="Nombre del tipo de documento")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return self.nombre

    class Meta:
        db_table = 'tipo_documento'
        verbose_name = 'Tipo de Documento'
        verbose_name_plural = 'Tipos de Documento'
        ordering = ['nombre']

class Documento(models.Model):
    nombre = models.CharField(max_length=255, verbose_name="Nombre del documento")
    archivo = models.FileField(upload_to=hierarchical_upload_path, max_length=500, verbose_name="Archivo")
    tipo_documento = models.ForeignKey(TipoDocumento, on_delete=models.CASCADE, related_name='documentos', verbose_name="Tipo de documento")
    clave = models.CharField(max_length=100, blank=True, null=True, verbose_name="Clave / Contraseña")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def delete(self, *args, **kwargs):
        if self.archivo:
            try:
                self.archivo.delete(save=False)
            except Exception as e:
                print("Error deleting documento archivo from storage:", e)
        super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.nombre} ({self.tipo_documento.nombre})"

    class Meta:
        db_table = 'documentos'
        verbose_name = 'Documento'
        verbose_name_plural = 'Docus'
        ordering = ['-fecha_creacion']

class OtroDocumento(models.Model):
    nombre = models.CharField(max_length=255, verbose_name="Nombre")
    documento = models.ForeignKey(Documento, on_delete=models.CASCADE, related_name='otros_documentos', verbose_name="Documento")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return self.nombre

    class Meta:
        db_table = 'otros_documentos'
        verbose_name = 'Otros Documentos'
