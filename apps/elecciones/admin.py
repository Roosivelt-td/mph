from django.contrib import admin
from .models import ProcesoElectoral

@admin.register(ProcesoElectoral)
class ProcesoElectoralAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'municipalidad_provincial', 'fecha_eleccion', 'estado')
    list_filter = ('estado', 'municipalidad_provincial', 'fecha_eleccion')
    search_fields = ('nombre',)
    filter_horizontal = ('distritos',)
