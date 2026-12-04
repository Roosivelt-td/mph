from django.db import models
from django.utils.text import slugify
from pypdf import PdfReader, PdfWriter
import io

def get_upload_path_documento(instance, filename):
    cp = getattr(instance, '_centro_poblado', None)
    if cp and cp.distrito and cp.distrito.provincia:
        prov = slugify(cp.distrito.provincia.nombre).replace('-', '_').upper()
        dist = slugify(cp.distrito.nombre).replace('-', '_').upper()
        centro = slugify(cp.nombre).replace('-', '_').upper()
        ext = filename.split('.')[-1].lower() if '.' in filename else 'pdf'

        if instance.tipo == 'PADRON':
            return f"documento/{prov}/{dist}/{centro}/padron_electoral/{centro}.{ext}"
        elif instance.tipo == 'ACTA_COMPLETA':
            return f"documento/{prov}/{dist}/{centro}/acta/acta_completa_{centro}.{ext}"
        elif instance.tipo == 'ACTA':
            return f"documento/{prov}/{dist}/{centro}/acta/{filename}"
        elif instance.tipo == 'EXPEDIENTE':
            return f"documento/{prov}/{dist}/{centro}/partido_politico/{filename}"
        elif instance.tipo == 'OTRO':
            return f"documento/{prov}/{dist}/{centro}/otros/{centro}_otro.{ext}"
        else:
            return f"documento/{prov}/{dist}/{centro}/otros/{filename}"
    return f"documentos_electorales/{filename}"

class Provincia(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    departamento = models.CharField(max_length=100, default='Ayacucho')

    def __str__(self):
        return f"{self.nombre} ({self.departamento})"

    class Meta:
        db_table = 'provincia'
        verbose_name = 'Provincia'
        verbose_name_plural = 'Provincias'
        ordering = ['nombre']

class Distrito(models.Model):
    provincia = models.ForeignKey(Provincia, on_delete=models.CASCADE, related_name='distritos')
    nombre = models.CharField(max_length=100)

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

class DocumentoElectoral(models.Model):
    TIPO_CHOICES = [
        ('PADRON', 'Padrón Electoral'),
        ('ACTA_COMPLETA', 'Acta Electoral Completa del Centro Poblado'),
        ('ACTA', 'Acta Electoral ONPE'),
        ('EXPEDIENTE', 'Expediente de Lista / Integrantes'),
        ('OTRO', 'Otro Documento'),
    ]

    centro_poblado = models.ForeignKey('CentroPoblado', on_delete=models.CASCADE, related_name='documentos_adicionales', null=True, blank=True)
    nombre = models.CharField(max_length=255, verbose_name="Nombre del documento")
    tipo = models.CharField(max_length=50, choices=TIPO_CHOICES, default='OTRO', verbose_name="Tipo de documento")
    archivo = models.FileField(upload_to=get_upload_path_documento, verbose_name="Archivo PDF")
    clave = models.CharField(max_length=100, blank=True, null=True, verbose_name="Contraseña del PDF")
    cantidad_electores = models.PositiveIntegerField(default=0, verbose_name="Cantidad de Electores del Padrón")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción u observaciones")
    hash_sha256 = models.CharField(max_length=64, blank=True, null=True, verbose_name="Hash SHA-256")
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de subida")

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.nombre}"

    class Meta:
        db_table = 'documento_electoral'
        verbose_name = 'Documento Electoral'
        verbose_name_plural = 'Documentos Electorales'
        ordering = ['-fecha_creacion']

class CentroPoblado(models.Model):
    distrito = models.ForeignKey(Distrito, on_delete=models.CASCADE, related_name='centros_poblados')
    nombre = models.CharField(max_length=150)
    ubigeo = models.CharField(max_length=10, blank=True, null=True)
    documento_padron = models.ForeignKey(DocumentoElectoral, on_delete=models.SET_NULL, null=True, blank=True, related_name='centros_poblados_padron')
    documento_acta_completa = models.ForeignKey(DocumentoElectoral, on_delete=models.SET_NULL, null=True, blank=True, related_name='centros_poblados_acta_completa')
    bloqueado = models.BooleanField(default=False, verbose_name="Bloquear edición y eliminación")

    def __str__(self):
        return f"{self.nombre} - {self.distrito.nombre}"

    @property
    def slug_nombre(self):
        return slugify(self.nombre).replace('-', '_')

    class Meta:
        db_table = 'centro_poblado'
        verbose_name = 'Centro Poblado'
        verbose_name_plural = 'Centros Poblados'
