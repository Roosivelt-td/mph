from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from apps.elecciones import views

urlpatterns = [
    # Redirect any /admin/ request to our custom dashboard
    path('admin/', RedirectView.as_view(url='/', permanent=False)),
    path('admin/<path:subpath>/', RedirectView.as_view(url='/', permanent=False)),

    path('', views.dashboard_resumen, name='dashboard_resumen'),
    path('login/', views.login_user if hasattr(views, 'login_user') else views.login_view, name='login'),
    path('logout/', views.custom_logout, name='logout'),
    path('prueba/', views.prueba_view, name='prueba'),
    path('pruebas/', views.prueba_view, name='pruebas'),

    # Procesos
    path('procesos/', views.procesos_list, name='procesos_list'),
    path('procesos/<slug:pk>/', views.proceso_detail, name='proceso_detail'),
    path('procesos/<slug:pk>/distritos/asignar/', views.proceso_distritos_assign, name='proceso_distritos_assign'),
<<<<<<< HEAD
    path('procesos/<slug:proceso_pk>/distrito/<slug:distrito_pk>/centros-poblados/', views.distrito_centros_list, name='distrito_centros_list'),
    path('procesos/<slug:proceso_pk>/distrito/<slug:distrito_pk>/centros-poblados/asignar/', views.proceso_centros_assign, name='proceso_centros_assign'),
    path('procesos/<slug:proceso_pk>/distrito/<slug:distrito_pk>/centros-poblados/<slug:pk>/', views.centro_poblado_detail, name='proceso_distrito_centro_detail'),
=======
    path('procesos/<slug:proceso_pk>/<slug:distrito_pk>/centros-poblados/', views.distrito_centros_list, name='distrito_centros_list'),
    path('procesos/<slug:proceso_pk>/<slug:distrito_pk>/centros-poblados/asignar/', views.proceso_centros_assign, name='proceso_centros_assign'),
    path('procesos/<slug:proceso_pk>/<slug:distrito_pk>/centros-poblados/<slug:pk>/', views.centro_poblado_detail, name='proceso_distrito_centro_detail'),
>>>>>>> 6109ad6 (actualizacion)
    path('procesos/<slug:proceso_pk>/centros-poblados/<slug:pk>/', views.centro_poblado_detail, name='proceso_centro_detail'),
    path('procesos/<slug:pk>/editar/', views.proceso_update, name='proceso_update'),
    path('procesos/<slug:pk>/eliminar/', views.proceso_delete, name='proceso_delete'),

    # Provincias & Distritos (PostgreSQL CRUD via Modals)
    path('territorio/provincias/crear/', views.provincia_create, name='provincia_create'),
    path('territorio/distritos/', views.distritos_list, name='distritos_list'),
    path('territorio/distritos/<slug:pk>/editar/', views.distrito_update, name='distrito_update'),
    path('territorio/distritos/<slug:pk>/eliminar/', views.distrito_delete, name='distrito_delete'),

    # Centros Poblados (PostgreSQL CRUD via Modals & Detail)
    path('territorio/centros-poblados/', views.centros_poblados_list, name='centros_poblados_list'),
    path('territorio/centros-poblados/<slug:pk>/detalle/', views.centro_poblado_detail, name='centro_poblado_detail'),
    path('territorio/centros-poblados/<slug:pk>/consolidar-pdf/', views.centro_poblado_consolidar_pdf, name='centro_poblado_consolidar_pdf'),
    path('procesos/<slug:proceso_pk>/distrito/<slug:distrito_pk>/centros-poblados/<slug:pk>/consolidar-pdf/', views.centro_poblado_consolidar_pdf, name='proceso_centro_poblado_consolidar_pdf'),
    path('territorio/centros-poblados/<slug:pk>/editar/', views.centro_poblado_update, name='centro_poblado_update'),
    path('territorio/centros-poblados/<slug:pk>/eliminar/', views.centro_poblado_delete, name='centro_poblado_delete'),

    # Partidos
    path('partidos/', views.partidos_list, name='partidos_list'),
    path('partidos/crear/', views.partidos_list, name='partido_create'),
    path('partidos/reordenar/', views.partidos_reordenar, name='partidos_reordenar'),
    path('partidos/<slug:pk>/editar/', views.partido_update, name='partido_update'),
    path('partidos/<slug:pk>/eliminar/', views.partido_delete, name='partido_delete'),

    # Listas
    path('listas/', views.listas_list, name='listas_list'),
    path('listas/<slug:pk>/editar/', views.lista_update, name='lista_update'),
    path('listas/<slug:pk>/eliminar/', views.lista_delete, name='lista_delete'),

    # Mesas
    path('mesas/', views.mesas_list, name='mesas_list'),
    path('mesas/crear/', views.mesa_create, name='mesa_create'),
    path('mesas/<slug:pk>/editar/', views.mesa_update, name='mesa_update'),
    path('mesas/<slug:pk>/eliminar/', views.mesa_delete, name='mesa_delete'),

    # Actas
    path('actas/imprimir/', views.actas_imprimir, name='actas_imprimir'),
    path('actas/', views.actas_list, name='actas_list'),
    path('actas/<slug:pk>/editar/', views.acta_update, name='acta_update'),
    path('actas/<slug:pk>/eliminar/', views.acta_delete, name='acta_delete'),

    # Consolidado y Auditoría
    path('reportes/consolidado/', views.consolidado_report, name='consolidado_report'),
    path('reportes/consolidado/imprimir/', views.consolidado_report_print, name='consolidado_report_print'),
    path('reportes/consolidado/<slug:pk>/detalle/', views.consolidado_detail_report, name='consolidado_detail_report'),
    path('reportes/consolidado/<slug:pk>/detalle/imprimir/', views.consolidado_detail_print, name='consolidado_detail_print'),
    path('reportes/consolidado/<slug:consolidado_id>/declarar-ganador/', views.declarar_ganador_oficial, name='declarar_ganador_oficial'),
    path('reportes/consolidado/<slug:pk>/editar/', views.consolidado_update, name='consolidado_update'),
    path('reportes/consolidado/<slug:pk>/eliminar/', views.consolidado_delete, name='consolidado_delete'),
    path('reportes/auditoria/', views.auditoria_list, name='auditoria_list'),

    # Usuarios y Perfil
    path('acceso/usuarios/', views.usuarios_list, name='usuarios_list'),
    path('acceso/mi-perfil/', views.perfil_usuario, name='perfil_usuario'),
    path('acceso/usuarios/<int:pk>/editar/', views.usuario_update, name='usuario_update'),
    path('acceso/usuarios/<int:pk>/eliminar/', views.usuario_delete, name='usuario_delete'),
    path('acceso/grupos/<int:pk>/editar/', views.grupo_update, name='grupo_update'),
    path('acceso/grupos/<int:pk>/eliminar/', views.grupo_delete, name='grupo_delete'),

    # Proceso de pdf y resoluciones
    path('pdf-selector/', include('apps.pdf_selector.urls')),
    path('', include('apps.plantillas.resoluciones.urls')),
]

handler404 = 'apps.elecciones.views.custom_404'
handler403 = 'apps.elecciones.views.custom_403'
handler500 = 'apps.elecciones.views.custom_500'
