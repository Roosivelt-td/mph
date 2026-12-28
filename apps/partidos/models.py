from django.db import models
from apps.territorio.models import Documento, CentroPoblado, hierarchical_upload_path
from apps.elecciones.models import NombreProceso

class Archivo(models.Model):
    nombre = models.CharField(max_length=255, verbose_name="Nombre")
    direccion = models.CharField(max_length=500, verbose_name="Dirección / Ruta")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def __str__(self):
        return self.nombre

    class Meta:
        db_table = 'archivos'
        verbose_name = 'Archivo'
        verbose_name_plural = 'Archivos'

class PartidoPolitico(models.Model):
    proceso = models.ForeignKey(NombreProceso, on_delete=models.CASCADE, related_name='partidos', null=True, blank=True)
    centro_poblado = models.ForeignKey(CentroPoblado, on_delete=models.CASCADE, related_name='partidos', null=True, blank=True)
    nombre = models.CharField(max_length=150, blank=True, null=True, verbose_name="Nombre")
    partido_politico = models.CharField(max_length=150, blank=True, null=True, verbose_name="Nombre del partido")
    siglas = models.CharField(max_length=50, blank=True, null=True, verbose_name="Siglas")
    archivo_logo = models.ForeignKey(Archivo, on_delete=models.SET_NULL, null=True, blank=True, related_name='partidos_logos', verbose_name="Archivo Logo")
    documento_expediente = models.ForeignKey(Documento, on_delete=models.SET_NULL, null=True, blank=True, related_name='partidos_expedientes', verbose_name="Documento Expediente")
    logo = models.ImageField(upload_to=hierarchical_upload_path, max_length=500, blank=True, null=True, verbose_name="Logo")
    expediente_pdf = models.FileField(upload_to=hierarchical_upload_path, max_length=500, blank=True, null=True, verbose_name="Expediente PDF")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    orden = models.IntegerField(default=0, verbose_name="Orden")
    fecha_creacion = models.DateTimeField(auto_now_add=True, null=True, blank=True, verbose_name="Fecha de creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, null=True, blank=True, verbose_name="Fecha de modificación")

    def delete(self, *args, **kwargs):
        if self.logo:
            try:
                self.logo.delete(save=False)
            except Exception as e:
                print("Error deleting partido logo from storage:", e)
        if self.expediente_pdf:
            try:
                self.expediente_pdf.delete(save=False)
            except Exception as e:
                print("Error deleting partido expediente from storage:", e)
        super().delete(*args, **kwargs)

    def __str__(self):
        return self.nombre or self.partido_politico or "Partido Sin Nombre"

    class Meta:
        db_table = 'partidos_politicos'
        verbose_name = 'Partido Político'
        verbose_name_plural = 'Partidos Políticos'
