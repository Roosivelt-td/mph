from django.contrib import admin
from .models import TipoCargo

@admin.register(TipoCargo)
class TipoCargoAdmin(admin.ModelAdmin):
    list_display = ('cargo', 'fecha_creacion')
    search_fields = ('cargo',)
