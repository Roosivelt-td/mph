from django.contrib import admin
from .models import Provincia, Distrito, CentroPoblado

@admin.register(Provincia)
class ProvinciaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'departamento')
    search_fields = ('nombre', 'departamento')

@admin.register(Distrito)
class DistritoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'provincia')
    list_filter = ('provincia',)
    search_fields = ('nombre', 'provincia__nombre')

@admin.register(CentroPoblado)
class CentroPobladoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'distrito', 'ubigeo')
    list_filter = ('distrito__provincia', 'distrito')
    search_fields = ('nombre', 'distrito__nombre')
