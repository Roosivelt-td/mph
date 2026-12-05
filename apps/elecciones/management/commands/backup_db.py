import os
import subprocess
from datetime import datetime
from django.core.management.base import BaseCommand
from django.conf import settings

class Command(BaseCommand):
    help = 'Genera un respaldo comprimido (.sql.gz) de la base de datos PostgreSQL usando el contenedor Docker de la BD'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output-dir',
            type=str,
            default=str(settings.BASE_DIR / 'backups'),
            help='Directorio donde se guardarán los respaldos'
        )

    def handle(self, *args, **options):
        db_settings = settings.DATABASES['default']
        db_name = db_settings['NAME']
        db_user = db_settings['USER']

        backup_dir = options['output_dir']
        os.makedirs(backup_dir, exist_ok=True)

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_file = os.path.join(backup_dir, f'backup_{db_name}_{timestamp}.sql.gz')

        # Usar docker exec contra el contenedor de base de datos
        container_name = "electoral_db"
        cmd = f"docker exec -t {container_name} pg_dump -U {db_user} {db_name} | gzip > {backup_file}"

        self.stdout.write(f"Iniciando respaldo de la base de datos '{db_name}' desde el contenedor '{container_name}'...")

        try:
            subprocess.run(cmd, shell=True, check=True, executable='/bin/bash')
            self.stdout.write(self.style.SUCCESS(f"¡Respaldo generado exitosamente en: {backup_file}"))
        except subprocess.CalledProcessError as e:
            self.stderr.write(self.style.ERROR(f"Error al generar el respaldo de la base de datos: {e}"))
