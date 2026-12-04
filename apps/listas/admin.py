from django.contrib import admin
from .models import IntegranteLista

@admin.register(IntegranteLista)
class IntegranteListaAdmin(admin.ModelAdmin):
    list_display = ('nombres_apellidos', 'partido', 'proceso', 'cargo')
    list_filter = ('proceso', 'partido')
    search_fields = ('nombres_apellidos',)
