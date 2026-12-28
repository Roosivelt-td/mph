from django.db import models
from apps.mesas.models import Mesa
from apps.elecciones.models import ProcesoElectoral
from apps.partidos.models import PartidoPolitico
from apps.territorio.models import Documento

def get_upload_path_acta(instance, filename):
    return f"actas/{filename}"

class Votacion(models.Model):
    proceso_electoral = models.ForeignKey(ProcesoElectoral, on_delete=models.CASCADE, related_name='votaciones', verbose_name="Proceso Electoral")
    documento_acta_individual = models.ForeignKey(Documento, on_delete=models.SET_NULL, null=True, blank=True, related_name='votaciones_actas', verbose_name="Documento Acta Individual")
    mesa = models.ForeignKey(Mesa, on_delete=models.CASCADE, related_name='votaciones', verbose_name="Mesa")
    cantidad_votantes = models.IntegerField(default=0, verbose_name="Cantidad de votantes")
    voto_blanco = models.IntegerField(default=0, verbose_name="Votos blancos")
    voto_nulo = models.IntegerField(default=0, verbose_name="Votos nulos")
    voto_impugnado = models.IntegerField(default=0, verbose_name="Votos impugnados")
    observaciones = models.TextField(blank=True, null=True, verbose_name="Observaciones")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return f"Votación Mesa {self.mesa.num_mesa}"

    class Meta:
        db_table = 'votacion'
        verbose_name = 'Votación'
        verbose_name_plural = 'Votaciones'
        unique_together = [('proceso_electoral', 'mesa')]

class VotacionPartido(models.Model):
    cantidad = models.IntegerField(default=0, verbose_name="Cantidad de votos")
    partidos_politicos = models.ForeignKey(PartidoPolitico, on_delete=models.CASCADE, related_name='votaciones_partidos', verbose_name="Partido Político")
    mesa = models.ForeignKey(Mesa, on_delete=models.CASCADE, related_name='votaciones_partidos', verbose_name="Mesa")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return f"{self.partidos_politicos.partido_politico}: {self.cantidad} votos (Mesa {self.mesa.num_mesa})"

    class Meta:
        db_table = 'votacion_partido'
        verbose_name = 'Votación por Partido'
        verbose_name_plural = 'Votaciones por Partido'

# Aliases para compatibilidad con vistas existentes
ActaElectoral = Votacion
VotoPartidoMesa = VotacionPartido
