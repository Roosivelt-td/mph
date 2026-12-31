# Plan de Refactorización y Modularización de `views.py`

Dividir el archivo monolítico `apps/elecciones/views.py` (~4,000 líneas) en submódulos especializados por dominio funcional dentro de `apps/elecciones/views/`, manteniendo compatibilidad total con todas las URLs y funciones importadas en `config/urls.py` y otras partes del proyecto.

## User Review Required

> [!IMPORTANT]
> Esta refactorización reorganizará la lógica de vistas en archivos separados, pero reexportará todas las funciones desde `apps/elecciones/views/__init__.py` para que ninguna ruta ni importación externa sufra ningún cambio ni rotura.

## Proposed Changes

### [Refactorización de Vistas]

#### [NEW] [views/__init__.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/__init__.py)
- Reexportará todas las funciones de vista y utilidades para mantener compatibilidad absoluta con `config/urls.py`.

#### [NEW] [views/dashboard.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/dashboard.py)
- Vistas de resumen, login, logout, perfil de usuario y auditoría.

#### [NEW] [views/procesos.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/procesos.py)
- CRUD y gestión de procesos electorales y distritos.

#### [NEW] [views/territorio.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/territorio.py)
- CRUD de provincias, distritos y centros poblados (incluyendo la vista detallada de centros poblados y manejo de padrones).

#### [NEW] [views/partidos.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/partidos.py)
- CRUD y gestión de partidos políticos y listas de candidatos.

#### [NEW] [views/mesas_actas.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/mesas_actas.py)
- Gestión de mesas, actas e impresión de reportes de actas.

#### [NEW] [views/consolidados.py](file:///home/roosivelt/docker/EFSRT/mph/apps/elecciones/views/consolidados.py)
- Reportes consolidados, detalles de consolidados, declaración de ganadores y reportes de impresión de consolidados.

## Verification Plan

### Automated Tests
- Ejecutar `python3 manage.py check` para verificar que todas las importaciones y rutas URL resuelvan correctamente.
- Probar la compilación y el inicio del servidor Django.

### Manual Verification
- Navegar por el panel de control, probar los accesos principales, vistas de detalle de centros poblados, partidos y consolidados.
