from django.db import models
from apps.territorio.models import CentroPoblado
from apps.elecciones.models import ProcesoElectoral

class MesaElectoral(models.Model):
    proceso = models.ForeignKey(ProcesoElectoral, on_delete=models.CASCADE, related_name='mesas')
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, related_name='mesas')
    numero_mesa = models.CharField(max_length=50, verbose_name="Número de Mesa")
    electores_habiles = models.IntegerField(default=0)

    def __str__(self):
        return f"Mesa {self.numero_mesa} - {self.centro_poblado.nombre}"

    class Meta:
        db_table = 'mesa_electoral'
        verbose_name = 'Mesa Electoral'
        verbose_name_plural = 'Mesas Electorales'
