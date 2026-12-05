from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.core.exceptions import PermissionDenied
from django.conf import settings
from django.contrib.auth.models import User

class RestrictedGoogleAdapter(DefaultSocialAccountAdapter):
    def pre_social_login(self, request, sociallogin):
        # Obtener el email que viene de Google
        data = sociallogin.account.extra_data
        google_email = data.get('email')

        primary_admin = getattr(settings, 'PRIMARY_ADMIN_EMAIL', 'admin@electoral.gob.pe')

        # CASO 1: Es el Administrador Principal
        if google_email == primary_admin:
            if sociallogin.is_existing:
                user = sociallogin.user
                if not user.is_superuser or not user.is_staff:
                    user.is_superuser = True
                    user.is_staff = True
                    user.save()
            return

        # CASO 2: Es un usuario creado previamente por el Administrador en el panel
        try:
            existing_user = User.objects.get(email=google_email)
            if not existing_user.is_active:
                raise PermissionDenied("Esta cuenta se encuentra desactivada.")

            # Conectar la cuenta de Google al usuario existente
            sociallogin.connect(request, existing_user)

        except User.DoesNotExist:
            # CASO 3: Intento de autoregistro no autorizado por un usuario ajeno
            raise PermissionDenied(
                "Acceso denegado: Esta cuenta de Google no está autorizada para acceder al sistema. "
                "Solicite al administrador la creación previa de su usuario."
            )
