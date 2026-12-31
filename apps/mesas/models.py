from django.db import models

class Mesa(models.Model):
    num_mesa = models.CharField(max_length=50, unique=True, verbose_name="Número de Mesa")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    @property
    def numero_mesa(self):
        return self.num_mesa

    @numero_mesa.setter
    def numero_mesa(self, value):
        self.num_mesa = value

    @property
    def electores_habiles(self):
        v = self.votaciones.first()
        return v.cantidad_votantes if v else 0

    @electores_habiles.setter
    def electores_habiles(self, value):
        v = self.votaciones.first()
        if v:
            v.cantidad_votantes = value
            v.save()

    @property
    def proceso(self):
        v = self.votaciones.first()
        if v and v.proceso_electoral and v.proceso_electoral.proceso_centro_poblado:
            return v.proceso_electoral.proceso_centro_poblado.nombre_proceso
        return None

    @property
    def centro_poblado(self):
        v = self.votaciones.first()
        if v and v.proceso_electoral and v.proceso_electoral.proceso_centro_poblado:
            return v.proceso_electoral.proceso_centro_poblado.centro_poblado
        return None

    @property
    def acta(self):
        v = self.votaciones.first()
        if v:
            class ActaProxy:
                def __init__(self, vot_obj):
                    self.vot_obj = vot_obj
                    self.documento_pdf = vot_obj.documento_acta_individual.archivo if vot_obj.documento_acta_individual else None
                    self.votos_validos = sum(vp.cantidad for vp in vot_obj.mesa.votaciones_partidos.all())
                    self.votos_blancos = vot_obj.voto_blanco
                    self.votos_nulos = vot_obj.voto_nulo
                    self.votos_impugnados = vot_obj.voto_impugnado
                    self.total_votos = self.votos_validos + self.votos_blancos + self.votos_nulos + self.votos_impugnados
                    self.observaciones = getattr(vot_obj, 'observaciones', '')
            return ActaProxy(v)
        return None

    def __str__(self):
        return f"Mesa N° {self.num_mesa}"

    class Meta:
        db_table = 'mesa'
        verbose_name = 'Mesa'
        verbose_name_plural = 'Mesas'

MesaElectoral = Mesa
