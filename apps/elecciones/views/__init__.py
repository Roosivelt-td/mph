from .utils import (
    DocumentoFileProxy,
    DocumentoElectoralWrapper,
    DocumentoElectoralManager,
    DocumentoElectoralProxy,
    DocumentoElectoral,
    is_valid_name,
    is_valid_dni,
    parse_non_negative_int,
    parse_mesa_number,
    parse_user_agent,
    log_audit,
    assign_user_crud_permissions,
)

from .dashboard import (
    prueba_view,
    dashboard_resumen,
    login_view,
    custom_logout,
    auditoria_list,
    perfil_usuario,
    custom_404,
    custom_403,
    custom_500,
)

from .procesos import (
    procesos_list,
    proceso_detail,
    proceso_distritos_assign,
    distrito_centros_list,
    proceso_centros_assign,
    proceso_update,
    proceso_delete,
)

from .territorio import (
    provincia_create,
    distritos_list,
    distrito_update,
    distrito_delete,
    centros_poblados_list,
    auto_consolidar_pdf_centro,
    centro_poblado_consolidar_pdf,
    resolve_proceso,
    resolve_distrito,
    resolve_centro,
    resolve_consolidado,
    validate_centro_poblado_completion,
    centro_poblado_detail,
    centro_poblado_update,
    centro_poblado_delete,
)

from .partidos import (
    partidos_list,
    partido_update,
    partido_delete,
    partidos_reordenar,
    listas_list,
    lista_update,
    lista_delete,
)

from .mesas_actas import (
    mesas_list,
    mesa_create,
    mesa_update,
    mesa_delete,
    actas_list,
    actas_imprimir,
    acta_update,
    acta_delete,
)

from .consolidados import (
    sync_consolidado_centro_poblado,
    consolidado_report,
    consolidado_report_print,
    consolidado_detail_report,
    consolidado_detail_print,
    consolidado_update,
    consolidado_delete,
    declarar_ganador_oficial,
    usuarios_list,
    usuario_update,
    usuario_delete,
    grupo_update,
    grupo_delete,
)
