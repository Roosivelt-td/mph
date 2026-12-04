from django.urls import path
from . import views

urlpatterns = [
    path('reportes/consolidado/<int:consolidado_id>/resolucion/preview/', views.resolucion_preview, name='resolucion_preview'),
    path('reportes/consolidado/<int:consolidado_id>/resolucion/data/', views.generar_resolucion_modal_data, name='resolucion_modal_data'),
    path('reportes/consolidado/<int:consolidado_id>/resolucion/descargar/', views.descargar_resolucion_docx, name='descargar_resolucion_docx'),
    path('reportes/consolidado/<int:consolidado_id>/ocros/descargar/', views.descargar_documento_ocros_docx, name='descargar_documento_ocros_docx'),
]
