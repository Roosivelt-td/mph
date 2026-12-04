from django.contrib import admin
from .models import PartidoPolitico

@admin.register(PartidoPolitico)
class PartidoPoliticoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'siglas', 'proceso', 'centro_poblado')
    list_filter = ('proceso', 'centro_poblado')
    search_fields = ('nombre', 'siglas')

