from django.contrib import admin
from .models import ConsolidadoCentroPoblado

@admin.register(ConsolidadoCentroPoblado)
class ConsolidadoCentroPobladoAdmin(admin.ModelAdmin):
    list_display = ('centro_poblado', 'proceso', 'lista_ganadora', 'incidencias_violentas')
    list_filter = ('proceso', 'incidencias_violentas')
    search_fields = ('centro_poblado__nombre',)
