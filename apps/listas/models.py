from django.db import models
from django.utils.text import slugify
from apps.partidos.models import PartidoPolitico
from apps.elecciones.models import ProcesoElectoral
from apps.territorio.models import DocumentoElectoral, CentroPoblado

def get_upload_path_integrante_expediente(instance, filename):
    if instance.centro_poblado and instance.centro_poblado.distrito:
        cp = instance.centro_poblado
        prov = slugify(cp.distrito.provincia.nombre).replace('-', '_').upper()
        dist = slugify(cp.distrito.nombre).replace('-', '_').upper()
        centro = slugify(cp.nombre).replace('-', '_').upper()
        partido_slug = slugify(instance.partido.nombre if instance.partido else 'lista').replace('-', '_')
        ext = filename.split('.')[-1].lower() if '.' in filename else 'pdf'
        return f"documento/{prov}/{dist}/{centro}/partido_politico/{partido_slug}_{centro}.{ext}"
    return f"listas/expedientes/{filename}"

class IntegranteLista(models.Model):
    proceso = models.ForeignKey(ProcesoElectoral, on_delete=models.CASCADE, related_name='integrantes')
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, null=True, blank=True, related_name='integrantes')
    partido = models.ForeignKey(PartidoPolitico, on_delete=models.CASCADE, related_name='integrantes')
    documento = models.ForeignKey(DocumentoElectoral, on_delete=models.SET_NULL, null=True, blank=True, related_name='integrantes')
    nombres_apellidos = models.CharField(max_length=200)
    apellido_paterno = models.CharField(max_length=100, blank=True, null=True)
    apellido_materno = models.CharField(max_length=100, blank=True, null=True)
    nombres = models.CharField(max_length=100, blank=True, null=True)
    dni = models.CharField(max_length=15, blank=True, null=True)
    cargo = models.CharField(max_length=100, default='Alcalde/Regidor')
    expediente_pdf = models.FileField(upload_to=get_upload_path_integrante_expediente, blank=True, null=True, verbose_name="Expediente PDF de la Lista")

    def __str__(self):
        return f"{self.nombres_apellidos} ({self.partido.nombre})"

    class Meta:
        db_table = 'integrante_lista'
        verbose_name = 'Integrante de Lista'
        verbose_name_plural = 'Integrantes de Listas'
