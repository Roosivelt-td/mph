from django.db import models
from django.contrib.auth.models import User

class RegistroAuditoria(models.Model):
    ACCION_CHOICES = [
        ('CREACION', 'Creación'),
        ('MODIFICACION', 'Modificación'),
        ('ELIMINACION', 'Eliminación'),
    ]

    usuario = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Usuario")
    accion = models.CharField(max_length=50, choices=ACCION_CHOICES, verbose_name="Acción")
    modelo = models.CharField(max_length=100, verbose_name="Módulo / Entidad")
    objeto_id = models.CharField(max_length=100, blank=True, null=True, verbose_name="ID de Objeto")
    detalles = models.TextField(verbose_name="Detalles del cambio")
    direccion_ip = models.GenericIPAddressField(blank=True, null=True, verbose_name="Dirección IP")
    navegador_so = models.CharField(max_length=255, blank=True, null=True, verbose_name="Dispositivo / Sistema Operativo")
    ubicacion = models.CharField(max_length=150, blank=True, null=True, verbose_name="Ubicación estimada")
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha y Hora")

    def __str__(self):
        return f"{self.fecha_creacion} - {self.accion} por {self.usuario} en {self.modelo}"

    class Meta:
        db_table = 'registro_auditoria'
        verbose_name = 'Registro de Auditoría'
        verbose_name_plural = 'Registros de Auditoría'
        ordering = ['-fecha_creacion']
