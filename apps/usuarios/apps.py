from django.apps import AppConfig

class UsuariosConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.usuarios'
    verbose_name = 'Usuarios'

    def ready(self):
        try:
            from allauth.socialaccount.models import SocialApp
            from django.contrib.sites.models import Site
            from django.db.utils import OperationalError, ProgrammingError

            site, _ = Site.objects.get_or_create(id=1, defaults={'domain': 'localhost:8000', 'name': 'Control Electoral'})
            app, created = SocialApp.objects.get_or_create(
                provider='google',
                defaults={
                    'name': 'Google',
                    'client_id': 'placeholder-google-client-id',
                    'secret': 'placeholder-google-secret',
                }
            )
            if site not in app.sites.all():
                app.sites.add(site)
        except (OperationalError, ProgrammingError):
            # Las tablas aún no han sido migradas
            pass
        except Exception:
            pass
