from django.contrib import admin
from .models import Mesa

@admin.register(Mesa)
class MesaAdmin(admin.ModelAdmin):
    list_display = ('num_mesa', 'fecha_creacion')
    search_fields = ('num_mesa',)
