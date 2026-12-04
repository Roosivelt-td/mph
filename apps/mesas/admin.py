from django.contrib import admin
from .models import MesaElectoral

@admin.register(MesaElectoral)
class MesaElectoralAdmin(admin.ModelAdmin):
    list_display = ('numero_mesa', 'proceso', 'centro_poblado', 'electores_habiles')
    list_filter = ('proceso', 'centro_poblado__distrito')
    search_fields = ('numero_mesa', 'centro_poblado__nombre')
