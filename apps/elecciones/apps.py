from django.apps import AppConfig
from django.db.models.signals import post_migrate

def create_default_superuser(sender, **kwargs):
    try:
        from django.contrib.auth.models import User
        if not User.objects.filter(is_superuser=True).exists():
            User.objects.create_superuser('admin', 'admin@electoral.gob.pe', 'admin123')
            print("Superusuario por defecto creado: admin / admin123")
    except Exception:
        pass

class EleccionesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.elecciones'
    verbose_name = 'Procesos Electorales'

    def ready(self):
        post_migrate.connect(create_default_superuser, sender=self)
