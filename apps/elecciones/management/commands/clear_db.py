from django.core.management.base import BaseCommand
from apps.territorio.models import Provincia, Distrito, CentroPoblado
from apps.elecciones.models import ProcesoElectoral
from apps.partidos.models import PartidoPolitico
from apps.listas.models import IntegranteLista
from apps.mesas.models import MesaElectoral
from apps.actas.models import ActaElectoral
from apps.resultados.models import ConsolidadoCentroPoblado
from apps.auditoria.models import RegistroAuditoria

class Command(BaseCommand):
    help = 'Vacía todos los datos de prueba de la base de datos'

    def add_arguments(self, parser):
        parser.add_argument(
            '--keep-territorio',
            action='store_true',
            help='Conserva la estructura territorial (Provincias, Distritos y Centros Poblados)',
        )

    def handle(self, *args, **options):
        keep_territorio = options.get('keep_territorio', False)

        count_actas, _ = ActaElectoral.objects.all().delete()
        count_mesas, _ = MesaElectoral.objects.all().delete()
        count_consolidados, _ = ConsolidadoCentroPoblado.objects.all().delete()
        count_integrantes, _ = IntegranteLista.objects.all().delete()
        count_partidos, _ = PartidoPolitico.objects.all().delete()
        count_procesos, _ = ProcesoElectoral.objects.all().delete()
        count_auditoria, _ = RegistroAuditoria.objects.all().delete()

        msg = f"Se eliminaron: Actas, Mesas, Partidos, Procesos y Auditoría."

        if not keep_territorio:
            count_cp, _ = CentroPoblado.objects.all().delete()
            count_dist, _ = Distrito.objects.all().delete()
            count_prov, _ = Provincia.objects.all().delete()
            msg += " También se vació la estructura territorial."
        else:
            msg += " Se conservó la estructura territorial (Provincias/Distritos/Centros Poblados)."

        self.stdout.write(self.style.SUCCESS(f"¡Base de datos limpiada correctamente! {msg}"))
