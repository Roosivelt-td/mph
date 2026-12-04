from .base import *

DEBUG = True
ALLOWED_HOSTS = ['*']

if not os.getenv("R2_ACCESS_KEY_ID"):
    STORAGES["default"] = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    }
