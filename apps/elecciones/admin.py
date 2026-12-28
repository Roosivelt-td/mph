from django.contrib import admin
from .models import NombreProceso, ProcesoCentroPoblado, ProcesoElectoral

@admin.register(NombreProceso)
class NombreProcesoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'fecha', 'provincia', 'fecha_creacion')
    list_filter = ('provincia', 'fecha')
    search_fields = ('nombre',)

@admin.register(ProcesoCentroPoblado)
class ProcesoCentroPobladoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'fecha', 'nombre_proceso', 'centro_poblado', 'cantidad_padron')
    list_filter = ('nombre_proceso', 'centro_poblado')
    search_fields = ('nombre', 'centro_poblado__nombre')

@admin.register(ProcesoElectoral)
class ProcesoElectoralAdmin(admin.ModelAdmin):
    list_display = ('id', 'proceso_centro_poblado', 'fecha_creacion')
    list_filter = ('proceso_centro_poblado__nombre_proceso',)
    search_fields = ('proceso_centro_poblado__nombre',)
