from django.db import models
from apps.partidos.models import PartidoPolitico

class TipoCargo(models.Model):
    cargo = models.CharField(max_length=100, unique=True, verbose_name="Cargo")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return self.cargo

    class Meta:
        db_table = 'tipo_cargo'
        verbose_name = 'Tipo de Cargo'
        verbose_name_plural = 'Tipos de Cargo'

class IntegranteLista(models.Model):
    nombre = models.CharField(max_length=200, blank=True, null=True, verbose_name="Nombre completo")
    apellido_paterno = models.CharField(max_length=100, blank=True, null=True, verbose_name="Apellido Paterno")
    apellido_materno = models.CharField(max_length=100, blank=True, null=True, verbose_name="Apellido Materno")
    nombres = models.CharField(max_length=100, blank=True, null=True, verbose_name="Nombres")
    dni = models.CharField(max_length=15, blank=True, null=True, verbose_name="DNI")
    partidos_politicos = models.ForeignKey(PartidoPolitico, on_delete=models.CASCADE, null=True, blank=True, related_name='integrantes', verbose_name="Partido Político")
    tipo_cargo = models.ForeignKey(TipoCargo, on_delete=models.SET_NULL, null=True, blank=True, related_name='integrantes', verbose_name="Tipo de Cargo")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        p_nombre = self.partidos_politicos.partido_politico if self.partidos_politicos else "Sin partido"
        return f"{self.nombre or f'{self.nombres} {self.apellido_paterno}'} ({p_nombre})"

    @property
    def nombres_apellidos(self):
        return self.nombre or f"{self.apellido_paterno or ''} {self.apellido_materno or ''}, {self.nombres or ''}".strip()

    @property
    def cargo(self):
        return self.tipo_cargo.cargo if self.tipo_cargo else "Regidor"

    @property
    def partido(self):
        return self.partidos_politicos

    @property
    def centro_poblado(self):
        return self.partidos_politicos.centro_poblado if self.partidos_politicos else None

    @property
    def proceso(self):
        return self.partidos_politicos.proceso if self.partidos_politicos else None

    @property
    def expediente_pdf(self):
        return self.partidos_politicos.expediente_pdf if self.partidos_politicos else None

    class Meta:
        db_table = 'integrantes'
        verbose_name = 'Integrante'
        verbose_name_plural = 'Integrantes'

Integrante = IntegranteLista
