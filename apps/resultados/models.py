from django.db import models
from apps.territorio.models import CentroPoblado
from apps.elecciones.models import ProcesoElectoral
from apps.partidos.models import PartidoPolitico

class ConsolidadoCentroPoblado(models.Model):
    proceso = models.ForeignKey(ProcesoElectoral, on_delete=models.CASCADE, related_name='resultados')
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, related_name='resultados')
    lista_ganadora = models.ForeignKey(PartidoPolitico, on_delete=models.SET_NULL, null=True, blank=True)
    ganador_confirmado_oficial = models.BooleanField(default=False, verbose_name="Ganador Declarado Oficial por Resolución ONPE/MPH")
    resolucion_numero = models.CharField(max_length=100, blank=True, null=True, verbose_name="Número de Resolución de Proclamación")
    impugnaciones = models.TextField(blank=True, null=True)
    observaciones = models.TextField(blank=True, null=True)
    incidencias_violentas = models.BooleanField(default=False)

    def __str__(self):
        return f"Resultado {self.centro_poblado.nombre} - {self.proceso.nombre}"

    @property
    def slug_nombre(self):
        from django.utils.text import slugify
        cp_slug = slugify(self.centro_poblado.nombre).replace('-', '_')
        dist_slug = slugify(self.centro_poblado.distrito.nombre).replace('-', '_')
        return f"{dist_slug}_{cp_slug}"

    class Meta:
        db_table = 'consolidado_centro_poblado'
        verbose_name = 'Consolidado de Centro Poblado'
        verbose_name_plural = 'Consolidados de Centros Poblados'
