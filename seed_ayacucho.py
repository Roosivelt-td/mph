import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
django.setup()

from apps.territorio.models import Provincia, Distrito, CentroPoblado
from apps.elecciones.models import ProcesoElectoral
from datetime import date

def main():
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
        p_obj, created = Provincia.objects.get_or_create(
            nombre=p_nombre,
            defaults={'departamento': 'Ayacucho'}
        )
        provincias_objs[p_nombre] = p_obj

    provincia_huamanga = provincias_objs['Huamanga']

    distritos_nombres = ['Ocros', 'Vinchos', 'Tambo', 'Chiara', 'Acocro', 'Acos Vinchos', 'Carmen Alto', 'San Juan Bautista', 'Socos']
    distritos_objs = []
    for d_nombre in distritos_nombres:
        d, _ = Distrito.objects.get_or_create(provincia=provincia_huamanga, nombre=d_nombre)
        distritos_objs.append(d)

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

    proceso, created = ProcesoElectoral.objects.get_or_create(
        nombre='ELECCIONES DE AUTORIDADES DE MUNICIPALIDADES DE CENTROS POBLADOS 2026',
        defaults={
            'municipalidad_provincial': provincia_huamanga,
            'departamento': 'Ayacucho',
            'fecha_eleccion': date(2026, 11, 1),
            'estado': 'Planificado',
            'descripcion': 'Proceso electoral oficial para la elección de autoridades de municipalidades de centros poblados 2026.'
        }
    )
    proceso.distritos.set(distritos_objs)
    proceso.save()

    print("¡11 Provincias de Ayacucho, distritos y centros poblados creados exitosamente!")

if __name__ == '__main__':
    main()
