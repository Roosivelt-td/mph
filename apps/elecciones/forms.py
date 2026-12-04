from django import forms
from apps.elecciones.models import ProcesoElectoral
from apps.territorio.models import Distrito, CentroPoblado
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista
from apps.mesas.models import MesaElectoral
from apps.actas.models import ActaElectoral
from apps.resultados.models import ConsolidadoCentroPoblado

class ProcesoElectoralForm(forms.ModelForm):
    class Meta:
        model = ProcesoElectoral
        fields = ['nombre', 'municipalidad_provincial', 'fecha_eleccion', 'estado', 'distritos']
        widgets = {
            'fecha_eleccion': forms.DateInput(attrs={'type': 'date', 'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'nombre': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'municipalidad_provincial': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'estado': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'distritos': forms.SelectMultiple(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm h-32'}),
        }

class DistritoForm(forms.ModelForm):
    class Meta:
        model = Distrito
        fields = ['provincia', 'nombre']
        widgets = {
            'provincia': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'nombre': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
        }

class CentroPobladoForm(forms.ModelForm):
    class Meta:
        model = CentroPoblado
        fields = ['distrito', 'nombre', 'ubigeo']
        widgets = {
            'distrito': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'nombre': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'ubigeo': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
        }

class PartidoPoliticoForm(forms.ModelForm):
    class Meta:
        model = PartidoPolitico
        fields = ['nombre', 'siglas']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'siglas': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
        }

class IntegranteListaForm(forms.ModelForm):
    class Meta:
        model = IntegranteLista
        fields = ['proceso', 'partido', 'nombres_apellidos', 'cargo']
        widgets = {
            'proceso': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'partido': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'nombres_apellidos': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'cargo': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
        }

class MesaElectoralForm(forms.ModelForm):
    class Meta:
        model = MesaElectoral
        fields = ['proceso', 'centro_poblado', 'numero_mesa', 'electores_habiles']
        widgets = {
            'proceso': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'centro_poblado': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'numero_mesa': forms.TextInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'electores_habiles': forms.NumberInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
        }

class ActaElectoralForm(forms.ModelForm):
    class Meta:
        model = ActaElectoral
        fields = ['mesa', 'votos_validos', 'votos_blancos', 'votos_nulos', 'votos_impugnados', 'total_votos', 'documento_pdf', 'observaciones']
        widgets = {
            'mesa': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'votos_validos': forms.NumberInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'votos_blancos': forms.NumberInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'votos_nulos': forms.NumberInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'votos_impugnados': forms.NumberInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'total_votos': forms.NumberInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'documento_pdf': forms.FileInput(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'observaciones': forms.Textarea(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm', 'rows': 3}),
        }

class ConsolidadoCentroPobladoForm(forms.ModelForm):
    class Meta:
        model = ConsolidadoCentroPoblado
        fields = ['proceso', 'centro_poblado', 'lista_ganadora', 'impugnaciones', 'observaciones', 'incidencias_violentas']
        widgets = {
            'proceso': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'centro_poblado': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'lista_ganadora': forms.Select(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm'}),
            'impugnaciones': forms.Textarea(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm', 'rows': 2}),
            'observaciones': forms.Textarea(attrs={'class': 'w-full border border-gray-300 rounded-md px-3 py-2 text-sm', 'rows': 2}),
            'incidencias_violentas': forms.CheckboxInput(attrs={'class': 'h-4 w-4 text-blue-600 border-gray-300 rounded'}),
        }
