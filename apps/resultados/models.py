from django.db import models
from apps.elecciones.models import ProcesoElectoral
from apps.territorio.models import CentroPoblado
from apps.partidos.models import PartidoPolitico

class ConsolidadoCentroPoblado(models.Model):
    proceso = models.ForeignKey(ProcesoElectoral, on_delete=models.CASCADE, null=True, blank=True, related_name='resultados', verbose_name="Proceso Electoral")
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, null=True, blank=True, related_name='resultados', verbose_name="Centro Poblado")
    lista_ganadora = models.ForeignKey(PartidoPolitico, on_delete=models.SET_NULL, null=True, blank=True, related_name='resultados_ganados', verbose_name="Lista Ganadora")
    ganador_confirmado_oficial = models.BooleanField(default=False, verbose_name="Ganador Confirmado Oficial")
    resolucion_numero = models.CharField(max_length=100, blank=True, null=True, verbose_name="Número de Resolución")
    impugnaciones = models.TextField(blank=True, null=True, verbose_name="Impugnaciones")
    observaciones = models.TextField(blank=True, null=True, verbose_name="Observaciones")
    incidencias_violentas = models.BooleanField(default=False, verbose_name="Incidencias Violentas")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        cp_nombre = self.centro_poblado.nombre if self.centro_poblado else "Sin centro poblado"
        return f"Consolidado: {cp_nombre}"

    @property
    def slug_nombre(self):
        return self.centro_poblado.slug_nombre if self.centro_poblado else str(self.pk)

    class Meta:
        db_table = 'consolidado_centro_poblado'
        verbose_name = 'Consolidado de Centro Poblado'
        verbose_name_plural = 'Consolidados de Centros Poblados'
        unique_together = [('centro_poblado', 'proceso')]
