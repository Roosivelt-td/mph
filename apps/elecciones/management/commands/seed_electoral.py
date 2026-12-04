from django.core.management.base import BaseCommand
from apps.territorio.models import Provincia, Distrito, CentroPoblado
from apps.elecciones.models import ProcesoElectoral
from datetime import date

class Command(BaseCommand):
    help = 'Registra las 11 provincias del departamento de Ayacucho y sus distritos/centros poblados iniciales'

    def handle(self, *args, **options):
        # 11 Provincias de Ayacucho
        provincias_ayacucho = [
            'Cangallo',
            'Huamanga',
            'Huanca Sancos',
            'Huanta',
            'La Mar',
            'Lucanas',
            'Parinacochas',
            'Paucar del Sara Sara',
            'Sucre',
            'Víctor Fajardo',
            'Vilcas Huamán'
        ]

        provincias_objs = {}
        for p_nombre in provincias_ayacucho:
            p_obj, _ = Provincia.objects.get_or_create(
                nombre=p_nombre,
                defaults={'departamento': 'Ayacucho'}
            )
            provincias_objs[p_nombre] = p_obj

        provincia_huamanga = provincias_objs['Huamanga']

        # Distritos base para Huamanga
        distritos_nombres = ['Ocros', 'Vinchos', 'Tambo', 'Chiara', 'Acocro', 'Acos Vinchos', 'Carmen Alto', 'San Juan Bautista', 'Socos']
        distritos_objs = []
        for d_nombre in distritos_nombres:
            d, _ = Distrito.objects.get_or_create(provincia=provincia_huamanga, nombre=d_nombre)
            distritos_objs.append(d)

        # Centros poblados oficiales
        centros = [
            ('Ocros', 'SANTA ISABEL DE CHUMBES', '050101'),
            ('Ocros', 'CCACCAMARCA', '050101'),
            ('Ocros', 'CUSI VALLE SAN FRANCISCO', '050101'),
            ('Vinchos', 'ARIZONA', '050102'),
            ('Vinchos', 'JATUMPAMPA', '050102'),
            ('Vinchos', 'OCCOLLO', '050102'),
            ('Vinchos', 'CCOÑANI', '050102'),
            ('Tambo', 'ACCO', '050103'),
            ('Tambo', 'CHALLHUAMAYO', '050103'),
            ('Tambo', 'PAMPA HERMOSA', '050103'),
            ('Chiara', 'MANZANAYOCC', '050104'),
        ]

        for d_nom, cp_nom, ubig in centros:
            distrito = Distrito.objects.filter(provincia=provincia_huamanga, nombre=d_nom).first()
            if distrito:
                CentroPoblado.objects.get_or_create(distrito=distrito, nombre=cp_nom, defaults={'ubigeo': ubig})

        # Proceso Electoral Principal
        proceso, created = ProcesoElectoral.objects.get_or_create(
            nombre='ELECCIONES DE AUTORIDADES DE MUNICIPALIDADES DE CENTROS POBLADOS 2026',
            defaults={
                'municipalidad_provincial': provincia_huamanga,
                'departamento': 'Ayacucho',
                'fecha_eleccion': date(2026, 11, 1),
                'estado': 'Planificado',
                'descripcion': 'Proceso electoral oficial para la elección de autoridades de municipalidades de centros poblados de la provincia de Huamanga 2026.'
            }
        )
        proceso.distritos.set(distritos_objs)
        proceso.save()

        self.stdout.write(self.style.SUCCESS('¡Las 11 provincias de Ayacucho y datos territoriales fueron registrados correctamente!'))
