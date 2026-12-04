from django.db import models
from django.utils.text import slugify
from apps.mesas.models import MesaElectoral
from apps.territorio.models import DocumentoElectoral
from apps.partidos.models import PartidoPolitico

def get_upload_path_acta(instance, filename):
    if instance.mesa and instance.mesa.centro_poblado and instance.mesa.centro_poblado.distrito:
        cp = instance.mesa.centro_poblado
        prov = slugify(cp.distrito.provincia.nombre).replace('-', '_').upper()
        dist = slugify(cp.distrito.nombre).replace('-', '_').upper()
        centro = slugify(cp.nombre).replace('-', '_').upper()
        num_mesa = slugify(instance.mesa.numero_mesa).replace('-', '_')
        ext = filename.split('.')[-1].lower() if '.' in filename else 'pdf'
        return f"documento/{prov}/{dist}/{centro}/acta/acta-{num_mesa}_{centro}.{ext}"
    return f"actas/{filename}"

class ActaElectoral(models.Model):
    mesa = models.OneToOneField(MesaElectoral, on_delete=models.CASCADE, related_name='acta')
    documento = models.ForeignKey(DocumentoElectoral, on_delete=models.SET_NULL, null=True, blank=True, related_name='actas')
    votos_validos = models.IntegerField(default=0)
    votos_blancos = models.IntegerField(default=0)
    votos_nulos = models.IntegerField(default=0)
    votos_impugnados = models.IntegerField(default=0)
    total_votos = models.IntegerField(default=0)
    documento_pdf = models.FileField(upload_to=get_upload_path_acta, blank=True, null=True, verbose_name="Acta escaneada (PDF)")
    hash_sha256 = models.CharField(max_length=64, blank=True, null=True)
    observaciones = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Acta de {self.mesa}"

    class Meta:
        db_table = 'acta_electoral'
        verbose_name = 'Acta Electoral'
        verbose_name_plural = 'Actas Electorales'

class VotoPartidoMesa(models.Model):
    acta = models.ForeignKey(ActaElectoral, on_delete=models.CASCADE, related_name='votos_partidos')
    partido = models.ForeignKey(PartidoPolitico, on_delete=models.CASCADE, related_name='votos_mesas')
    votos = models.IntegerField(default=0)

    def __str__(self):
        return f"{self.partido.nombre}: {self.votos} votos ({self.acta.mesa})"

    class Meta:
        db_table = 'voto_partido_mesa'
        verbose_name = 'Voto por Partido en Mesa'
        verbose_name_plural = 'Votos por Partido en Mesa'
        unique_together = ('acta', 'partido')
