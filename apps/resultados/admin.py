from django.contrib import admin
from .models import ConsolidadoCentroPoblado

@admin.register(ConsolidadoCentroPoblado)
class ConsolidadoCentroPobladoAdmin(admin.ModelAdmin):
    list_display = ('id', 'fecha_creacion')
