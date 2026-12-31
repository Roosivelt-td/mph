import re
from django.contrib.auth.models import User, Group, Permission
from apps.auditoria.models import RegistroAuditoria
from apps.territorio.models import Documento, TipoDocumento

class DocumentoFileProxy:
    def __init__(self, wrapper):
        self.wrapper = wrapper

    def save(self, name, content, save=True):
        self.wrapper._pending_file = content
        self.wrapper.nombre = name
        if save:
            self.wrapper.save()

class DocumentoElectoralWrapper:
    def __init__(self, *args, **kwargs):
        self.nombre = kwargs.get('nombre', 'documento.pdf')
        self.tipo = kwargs.get('tipo', 'OTRO')
        self.clave = kwargs.get('clave', '')
        self.cantidad_electores = kwargs.get('cantidad_electores', 0)
        self.archivo = DocumentoFileProxy(self)
        self._pending_file = None
        self._doc_obj = None
        self.pk = None
        self.id = None

    def save(self, *args, **kwargs):
        tipo_nombre = 'Padrón Electoral' if self.tipo == 'PADRON' else ('Acta Electoral General' if self.tipo == 'ACTA_COMPLETA' else 'Documento')
        tipo_doc, _ = TipoDocumento.objects.get_or_create(nombre=tipo_nombre)
        file_to_save = self._pending_file if self._pending_file else None
        if self._doc_obj:
            self._doc_obj.nombre = self.nombre
            if file_to_save:
                self._doc_obj.archivo = file_to_save
            self._doc_obj.tipo_documento = tipo_doc
            self._doc_obj.save()
        else:
            self._doc_obj = Documento.objects.create(
                nombre=self.nombre,
                archivo=file_to_save,
                tipo_documento=tipo_doc
            )
        self.pk = self._doc_obj.pk
        self.id = self._doc_obj.id
        self.archivo = self._doc_obj.archivo

    def delete(self, *args, **kwargs):
        if self._doc_obj:
            self._doc_obj.delete()

    @property
    def url(self):
        return self._doc_obj.archivo.url if self._doc_obj and self._doc_obj.archivo else ''

    @classmethod
    def objects_create(cls, **kwargs):
        inst = cls(**kwargs)
        inst.save()
        return inst

class DocumentoElectoralManager:
    def create(self, **kwargs):
        return DocumentoElectoralWrapper.objects_create(**kwargs)
    def filter(self, *args, **kwargs):
        return Documento.objects.none()

class DocumentoElectoralProxy:
    objects = DocumentoElectoralManager()

    def __new__(cls, *args, **kwargs):
        return DocumentoElectoralWrapper(*args, **kwargs)

DocumentoElectoral = DocumentoElectoralProxy

def is_valid_name(text):
    if not text:
        return False
    return bool(re.match(r'^[a-zA-ZáéíóúÁÉÍÓÚñÑ\s]+$', text.strip()))

def is_valid_dni(dni):
    if not dni:
        return True
    dni_str = str(dni).strip()
    return dni_str.isdigit() and len(dni_str) == 8

def parse_non_negative_int(value, field_label='El valor'):
    if value is None or str(value).strip() == '':
        return 0
    s = str(value).strip()
    if not re.fullmatch(r'\d+', s):
        raise ValueError(f'{field_label} debe ser un número entero mayor o igual a 0 (no se permiten negativos ni decimales).')
    return int(s)

def parse_mesa_number(value):
    s = str(value or '').strip()
    if not s:
        raise ValueError('El número de mesa es obligatorio.')
    if not re.fullmatch(r'\d+', s):
        raise ValueError('El número de mesa debe contener solo números enteros positivos (ej. 001, 002, 003).')
    num_val = int(s)
    if num_val < 1:
        raise ValueError('El número de mesa debe ser un entero mayor a 0 (ej. 001, 002, 003).')
    return f"{num_val:03d}"

def parse_user_agent(ua_string):
    if not ua_string:
        return "Desconocido"
    so = "Desconocido"
    if "Windows NT 10" in ua_string or "Windows NT 11" in ua_string or "Windows" in ua_string:
        so = "Windows"
    elif "Macintosh" in ua_string or "Mac OS X" in ua_string:
        so = "macOS"
    elif "Android" in ua_string:
        so = "Android"
    elif "iPhone" in ua_string or "iPad" in ua_string:
        so = "iOS"
    elif "Linux" in ua_string:
        so = "Linux"

    navegador = "Navegador web"
    if "Firefox" in ua_string:
        navegador = "Firefox"
    elif "Edg/" in ua_string:
        navegador = "Edge"
    elif "Chrome" in ua_string:
        navegador = "Chrome"
    elif "Safari" in ua_string:
        navegador = "Safari"

    return f"{so} / {navegador}"

def log_audit(request, accion, modelo, objeto_id, detalles):
    try:
        user = request.user if request.user.is_authenticated else None

        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR')

        ua_string = request.META.get('HTTP_USER_AGENT', '')
        navegador_so = parse_user_agent(ua_string)

        RegistroAuditoria.objects.create(
            usuario=user,
            accion=accion,
            modelo=modelo,
            objeto_id=str(objeto_id),
            detalles=detalles,
            direccion_ip=ip,
            navegador_so=navegador_so
        )
    except Exception as e:
        print(f"Audit log error: {e}")

def assign_user_crud_permissions(user, can_add, can_change, can_delete, can_view):
    user.user_permissions.clear()
    codenames = []
    if can_add:
        codenames.extend(['add_centropoblado', 'add_procesoelectoral', 'add_partidopolitico', 'add_integrantelista', 'add_mesaelectoral', 'add_actaelectoral', 'add_documentoelectoral'])
    if can_change:
        codenames.extend(['change_centropoblado', 'change_procesoelectoral', 'change_partidopolitico', 'change_integrantelista', 'change_mesaelectoral', 'change_actaelectoral', 'change_documentoelectoral', 'change_consolidadocentropoblado'])
    if can_delete:
        codenames.extend(['delete_centropoblado', 'delete_procesoelectoral', 'delete_partidopolitico', 'delete_integrantelista', 'delete_mesaelectoral', 'delete_actaelectoral', 'delete_documentoelectoral', 'delete_consolidadocentropoblado'])
    if can_view:
        codenames.extend(['view_centropoblado', 'view_procesoelectoral', 'view_partidopolitico', 'view_integrantelista', 'view_mesaelectoral', 'view_actaelectoral', 'view_documentoelectoral', 'view_consolidadocentropoblado'])

    perms = Permission.objects.filter(codename__in=codenames)
    user.user_permissions.set(perms)
    user.is_staff = can_add or can_change or can_delete
    user.save()
