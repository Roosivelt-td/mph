from django.db import models
from apps.territorio.models import Provincia, Distrito, CentroPoblado

class ProcesoElectoral(models.Model):
    ESTADO_CHOICES = [
        ('Planificado', 'Planificado'),
        ('En curso', 'En curso'),
        ('Finalizado', 'Finalizado'),
    ]

    nombre = models.CharField(max_length=255, verbose_name="Proceso electoral")
    departamento = models.CharField(max_length=100, default='Ayacucho', null=True, blank=True, verbose_name="Departamento")
    municipalidad_provincial = models.ForeignKey(Provincia, on_delete=models.CASCADE, verbose_name="Municipalidad provincial")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción y alcances")
    fecha_eleccion = models.DateField(verbose_name="Fecha de elección")
    estado = models.CharField(max_length=50, choices=ESTADO_CHOICES, default='Planificado')
    distritos = models.ManyToManyField(Distrito, related_name='procesos_electorales', verbose_name="Distritos participantes", blank=True)
    centros_poblados = models.ManyToManyField(CentroPoblado, related_name='procesos_electorales', verbose_name="Centros poblados participantes", blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return self.nombre

    @property
    def slug_nombre(self):
        if self.fecha_eleccion:
            return f"mph{self.fecha_eleccion.year}"
        return f"mph{self.id:03d}"

    class Meta:
        db_table = 'proceso_electoral'
        verbose_name = 'Proceso Electoral'
        verbose_name_plural = 'Procesos Electorales'
        ordering = ['-fecha_eleccion']
