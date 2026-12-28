from django.db import models
from django.utils.text import slugify
from apps.territorio.models import Provincia, CentroPoblado, Documento

class NombreProceso(models.Model):
    nombre = models.CharField(max_length=255, verbose_name="Nombre del proceso")
    fecha = models.DateField(verbose_name="Fecha")
    provincia = models.ForeignKey(Provincia, on_delete=models.CASCADE, related_name='nombres_procesos', verbose_name="Provincia")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    @property
    def fecha_eleccion(self):
        return self.fecha

    @fecha_eleccion.setter
    def fecha_eleccion(self, value):
        self.fecha = value

    @property
    def municipalidad_provincial(self):
        return self.provincia

    @municipalidad_provincial.setter
    def municipalidad_provincial(self, value):
        self.provincia = value

    @property
    def departamento(self):
        return self.provincia.departamento if self.provincia else 'Ayacucho'

    @property
    def estado(self):
        return 'Planificado'

    @property
    def descripcion(self):
        return ''

    def __str__(self):
        return self.nombre

    @property
    def slug_nombre(self):
        if self.nombre and self.fecha:
            return f"{slugify(self.nombre)}-mph{self.fecha.year}"
        elif self.fecha:
            return f"elecciones-iniciales-mph{self.fecha.year}"
        return f"elecciones-iniciales-mph{self.id:03d}"

    class Meta:
        db_table = 'nombre_proceso'
        verbose_name = 'Nombre de Proceso'
        verbose_name_plural = 'Nombres de Proceso'
        ordering = ['-fecha']

class ProcesoCentroPoblado(models.Model):
    nombre = models.CharField(max_length=255, verbose_name="Nombre")
    fecha = models.DateField(verbose_name="Fecha")
    nombre_proceso = models.ForeignKey(NombreProceso, on_delete=models.CASCADE, related_name='procesos_centros', verbose_name="Nombre de Proceso")
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, related_name='procesos_centros', verbose_name="Centro Poblado")
    cantidad_padron = models.PositiveIntegerField(default=0, verbose_name="Cantidad Padrón")
    documentos = models.ForeignKey(Documento, on_delete=models.SET_NULL, null=True, blank=True, related_name='procesos_centros', verbose_name="Documentos")
    bloqueado = models.BooleanField(default=False, verbose_name="Bloqueado")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return f"{self.nombre} - {self.centro_poblado.nombre}"

    class Meta:
        db_table = 'proceso_centro_poblado'
        verbose_name = 'Proceso Centro Poblado'
        verbose_name_plural = 'Procesos Centro Poblado'

class ProcesoElectoral(models.Model):
    proceso_centro_poblado = models.ForeignKey(ProcesoCentroPoblado, on_delete=models.CASCADE, related_name='procesos_electorales', verbose_name="Proceso Centro Poblado")
    documento_acta_completa = models.ForeignKey(Documento, on_delete=models.SET_NULL, null=True, blank=True, related_name='actas_completas_procesos', verbose_name="Documento Acta Completa")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return f"Proceso Electoral #{self.id}"

    class Meta:
        db_table = 'proceso_electoral'
        verbose_name = 'Proceso Electoral'
        verbose_name_plural = 'Procesos Electorales'
