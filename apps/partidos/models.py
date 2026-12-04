from django.db import models
from django.utils.text import slugify
from apps.elecciones.models import ProcesoElectoral
from apps.territorio.models import CentroPoblado

def get_upload_path_partido_logo(instance, filename):
    if instance.centro_poblado and instance.centro_poblado.distrito:
        cp = instance.centro_poblado
        prov = slugify(cp.distrito.provincia.nombre).replace('-', '_').upper()
        dist = slugify(cp.distrito.nombre).replace('-', '_').upper()
        centro = slugify(cp.nombre).replace('-', '_').upper()
        partido_slug = slugify(instance.nombre).replace('-', '_')
        ext = filename.split('.')[-1].lower() if '.' in filename else 'png'
        return f"documento/{prov}/{dist}/{centro}/partido_politico/logo_{partido_slug}_{centro}.{ext}"
    return f"partidos/logos/{filename}"

def get_upload_path_partido_expediente(instance, filename):
    if instance.centro_poblado and instance.centro_poblado.distrito:
        cp = instance.centro_poblado
        prov = slugify(cp.distrito.provincia.nombre).replace('-', '_').upper()
        dist = slugify(cp.distrito.nombre).replace('-', '_').upper()
        centro = slugify(cp.nombre).replace('-', '_').upper()
        partido_slug = slugify(instance.nombre).replace('-', '_')
        ext = filename.split('.')[-1].lower() if '.' in filename else 'pdf'
        return f"documento/{prov}/{dist}/{centro}/partido_politico/{partido_slug}_{centro}.{ext}"
    return f"partidos/expedientes/{filename}"

class PartidoPolitico(models.Model):
    proceso = models.ForeignKey(ProcesoElectoral, on_delete=models.CASCADE, related_name='partidos', null=True, blank=True)
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, related_name='partidos', null=True, blank=True)
    nombre = models.CharField(max_length=150)
    siglas = models.CharField(max_length=50, blank=True, null=True)
    logo = models.ImageField(upload_to=get_upload_path_partido_logo, blank=True, null=True, verbose_name="Logo del Partido")
    expediente_pdf = models.FileField(upload_to=get_upload_path_partido_expediente, blank=True, null=True, verbose_name="Expediente PDF de la Lista")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    orden = models.IntegerField(default=0, verbose_name="Orden de visualización")

    def __str__(self):
        if self.centro_poblado:
            return f"{self.nombre} - {self.centro_poblado.nombre}"
        if self.proceso:
            return f"{self.nombre} - {self.proceso.nombre}"
        return self.nombre

    @property
    def alcalde_nombre(self):
        alcalde = self.integrantes.filter(cargo__icontains='Alcalde').first()
        if alcalde and alcalde.nombres_apellidos:
            return alcalde.nombres_apellidos
        first_member = self.integrantes.first()
        if first_member and first_member.nombres_apellidos:
            return first_member.nombres_apellidos
        return "Por definir"

    class Meta:
        db_table = 'partido_politico'
        verbose_name = 'Partido Político'
        verbose_name_plural = 'Partidos Políticos'
