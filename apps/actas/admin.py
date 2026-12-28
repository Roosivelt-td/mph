from django.contrib import admin
from .models import Votacion, VotacionPartido

@admin.register(Votacion)
class VotacionAdmin(admin.ModelAdmin):
    list_display = ('mesa', 'proceso_electoral', 'voto_blanco', 'voto_nulo', 'voto_impugnado')
    search_fields = ('mesa__num_mesa',)

@admin.register(VotacionPartido)
class VotacionPartidoAdmin(admin.ModelAdmin):
    list_display = ('mesa', 'partidos_politicos', 'cantidad')
    list_filter = ('partidos_politicos',)
    search_fields = ('mesa__num_mesa', 'partidos_politicos__nombre')
