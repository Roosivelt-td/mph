from django.contrib import admin
from .models import PartidoPolitico, Archivo

@admin.register(PartidoPolitico)
class PartidoPoliticoAdmin(admin.ModelAdmin):
    list_display = ('partido_politico', 'siglas', 'fecha_creacion')
    search_fields = ('partido_politico', 'siglas')

@admin.register(Archivo)
class ArchivoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'direccion', 'fecha_creacion')
    search_fields = ('nombre',)
