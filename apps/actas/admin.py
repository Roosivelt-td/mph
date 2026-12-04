from django.contrib import admin
from .models import ActaElectoral, VotoPartidoMesa

class VotoPartidoMesaInline(admin.TabularInline):
    model = VotoPartidoMesa
    extra = 0

@admin.register(ActaElectoral)
class ActaElectoralAdmin(admin.ModelAdmin):
    list_display = ('mesa', 'votos_validos', 'votos_blancos', 'votos_nulos', 'total_votos')
    search_fields = ('mesa__numero_mesa',)
    inlines = [VotoPartidoMesaInline]

@admin.register(VotoPartidoMesa)
class VotoPartidoMesaAdmin(admin.ModelAdmin):
    list_display = ('acta', 'partido', 'votos')
    list_filter = ('partido',)

