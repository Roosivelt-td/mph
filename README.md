# 🏛️ Sistema de Control Electoral - Municipalidades de Centros Poblados (MPH)

[![Python](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-5.0%2B-green.svg)](https://www.djangoproject.com/)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-v4-cyan.svg)](https://tailwindcss.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-blue.svg)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-Containerized-blue.svg)](https://www.docker.com/)

---

## 📑 1. Resumen Ejecutivo y Arquitectura del Sistema

El **Sistema de Control Electoral (MPH)** es la plataforma oficial centralizada para el registro, procesamiento, fiscalización y consolidación de resultados de las elecciones de autoridades en las Municipalidades de Centros Poblados. Su arquitectura técnica y funcional está diseñada bajo los más altos estándares de robustez, seguridad transaccional e integridad de datos electorales.

### 📐 Arquitectura Técnica (Monolito Modular MVT - Django)
El sistema sigue una arquitectura modular desacoplada en aplicaciones (`apps`) especializadas:
- **`territorio`**: Provincias, Distritos, Centros Poblados y Documentos Electorales centralizados.
- **`elecciones`**: Gestión de Procesos Electorales, vistas del panel de control y flujos de votación.
- **`partidos` & `listas`**: Agrupaciones políticas, logos, expedientes y listas de candidatos (Alcalde y Regidores).
- **`mesas` & `actas`**: Mesas de sufragio, electores hábiles, actas escaneadas y escrutinio individual por partido.
- **`resultados`**: Consolidación automática de centros poblados y cálculo de ganadores por mayoría simple o segunda vuelta.
- **`auditoria`**: Bitácora inmutable de trazabilidad de operaciones (Creación, Modificación, Eliminación) con IP y usuario.
- **`pdf_selector`**: Módulo integrado con PyMuPDF (`fitz`) para previsualización, selección y recorte de páginas de actas y padrones.

---

## 🖼️ 2. Interfaz Gráfica y Vistas Principales (UI Gallery)

El sistema cuenta con una interfaz moderna, limpia y altamente responsiva diseñada con **Tailwind CSS v4** y **Alpine.js**. A continuación se presentan las capturas de pantalla de las pantallas principales del sistema:

### 📊 A. Dashboard Principal (Resumen del Sistema)
- **Métricas KPI en Tiempo Real**: Visualización de Electores Hábiles, Centros Poblados, Mesas Procesadas y Porcentaje de Participación.
- **Gráficos Estadísticos**: Distribución del voto emitido (válidos, blancos, nulos e impugnados), avance de actas procesadas en formato circular y ranking del Top 10 de listas ganadoras.

<p align="center">
  <img src="screenshots/img1.png" width="75%" alt="Dashboard Principal">
</p>

---

### 🗺️ B. Detalle del Proceso Electoral y Distritos
- Panel de control por distrito participante con conteo de centros poblados habilitados, estado del proceso y accesos rápidos a las jurisdicciones electorales.

<p align="center">
  <img src="screenshots/img2.png" width="75%" alt="Detalle del Proceso">
</p>

---

### 🏘️ C. Gestión de Centros Poblados por Distrito
- Listado de centros poblados (ej. Arizona, Jatumpampa, Occollo, Paccha) indicando el estado de cómputo, número de mesas y partidos políticos inscritos.

<p align="center">
  <img src="screenshots/img3.png" width="75%" alt="Centros Poblados">
</p>

---

### 🗳️ D. Panel Operativo de Resultados y Actas por Centro Poblado
- **Padrón Electoral y Acta General (CCPP)**: Gestión de documentos oficiales con botones de visualización y edición protegida.
- **Mesas Electorales y Actas**: Escrutinio por mesa con inserción individual de votos por partido y cálculo automático y bloqueado de Votos Válidos.
- **Registros de Documentos y Archivos**: Cuadros en formato de tarjetas (grid) para adjuntar y administrar archivos de todo tipo (Excel, Word, PDF, imágenes) con descripción y opciones de control.

<p align="center">
  <img src="screenshots/img4.png" width="75%" alt="Detalle de Centro Poblado">
</p>

---

## 🛠️ 3. Pila Tecnológica (Frontend, Backend e Infraestructura)

A continuación se detallan las tecnologías empleadas en el sistema, clasificadas por su capa junto con la descripción de sus funciones:

### 💻 1. Capa Frontend (Interfaz de Usuario e Interactividad)
| Tecnología | Versión | Función Principal |
| :--- | :--- | :--- |
| **Tailwind CSS** | v4 | Framework CSS utilitario para maquetar interfaces gráficas modernas, limpias, altamente responsivas y de aspecto corporativo profesional. |
| **Alpine.js** | 3.14+ | Framework JavaScript reactivo y ultraligero que administra el comportamiento de los modales, cálculos automáticos de votos en tiempo real y comunicación mediante AJAX sin recargas de página. |
| **HTML5 / Jinja2** | 5.0 | Sistema de plantillas de Django combinado con marcado semántico para renderizar dinámicamente datos electorales y métricas KPI. |

### ⚙️ 2. Capa Backend (Lógica de Negocio y Base de Datos)
| Tecnología | Versión | Función Principal |
| :--- | :--- | :--- |
| **Python** | 3.13 | Lenguaje de programación principal que impulsa el backend, la lógica de validación electoral y el procesamiento de archivos. |
| **Django** | 5.0+ | Framework web MVT que provee el ORM relacional, autenticación robusta, sistema de permisos y protección nativa contra vulnerabilidades (CSRF, SQL Injection, XSS). |
| **PostgreSQL** | 17 | Sistema gestor de bases de datos relacional de alto rendimiento que garantiza la integridad transaccional (ACID) del escrutinio electoral y registros de auditoría. |
| **Gunicorn** | 22.0 | Servidor WSGI de alto rendimiento para ejecutar la aplicación Django en entornos de producción. |

### ☁️ 3. Infraestructura, Almacenamiento y Utilidades
| Tecnología | Versión / Tipo | Función Principal |
| :--- | :--- | :--- |
| **PyMuPDF (`fitz`)** | 1.25+ | Librería avanzada de procesamiento PDF utilizada en el selector de páginas para recortar, previsualizar y adjuntar actas oficiales. |
| **Cloudflare R2 / S3** | Cloud Object | Almacenamiento de objetos en la nube altamente escalable y seguro para actas escaneadas, padrones y expedientes estructurados. |
| **Docker & Docker Compose** | Engine | Contenedorización de servicios (Django, PostgreSQL, Nginx) para garantizar despliegues idénticos, aislados y portables. |
| **Nginx** | 1.28 | Servidor web y proxy reverso utilizado para la gestión de tráfico HTTP y archivos estáticos. |

---

## ☁️ 4. Estructura de Almacenamiento y Cloudflare R2

Para asegurar la disponibilidad y persistencia de los documentos oficiales, el sistema implementa un esquema de almacenamiento jerárquico estructurado normalizado:

```text
documento/
├── {PROVINCIA}/
│   ├── {DISTRITO}/
│   │   ├── {CENTRO_POBLADO}/
│   │   │   ├── padron_electoral/
│   │   │   │   └── {centro_poblado}.pdf
│   │   │   ├── acta/
│   │   │   │   ├── acta_completa_{centro_poblado}.pdf
│   │   │   │   └── acta-{numero_mesa}_{centro}.pdf
│   │   │   └── partido_politico/
│   │   │       ├── logo_{partido}_{centro}.png
│   │   │       └── {partido}_{centro}.pdf
```

---

## 🗳️ 5. Flujo Electoral y Motor de Escrutinio

1. **Parametrización y Padrón**: Registro del proceso electoral, habilitación de distritos y carga del padrón electoral del centro poblado.
2. **Postulación**: Registro de partidos políticos y listas de candidatos con sus respectivos expedientes y logotipos.
3. **Escrutinio por Mesa**:
   - Apertura de mesas indicando el número de mesa y electores hábiles.
   - **Inserción Individual de Votos**: Registro de los votos obtenidos por cada partido político.
   - **Suma Automática**: El campo de **Votos Válidos** se autocalcula y bloquea (`readonly`), sumando exactamente la votación de todas las listas.
   - Validación contra votos blancos, nulos, impugnados y control de límite de electores hábiles.
4. **Documentos Adicionales (Excel, Word, PDF, etc.)**: Panel en la base del centro poblado para subir archivos complementarios en formato de tarjetas interactivas (cuadros pequeños) con descripción y opciones de gestión.

---

## 🔐 6. Seguridad, Control de Bloqueo y Auditoría

- **Bloqueo de Centro Poblado**: Permite congelar toda edición o eliminación una vez cerrado el centro poblado.
- **Protocolo de Seguridad de Edición**: Requiere sesión activa de 5 minutos mediante confirmación con la palabra `EDITAR` y justificación obligatoria.
- **Protocolo de Seguridad de Eliminación**: Toda baja exige confirmación estricta con la palabra `ELIMINAR` y motivo documentado para auditoría.

---

## 🚀 7. Despliegue e Instalación (Git + Docker Compose)

Para poner en marcha el sistema desde el repositorio oficial, siga los siguientes pasos:

```bash
# 1. Clonar el repositorio oficial
git clone https://github.com/Roosivelt-td/mph.git
cd mph

# 2. Construir y levantar contenedores con Docker
docker compose up --build -d

# 3. Aplicar migraciones de base de datos
docker exec -it electoral_web python manage.py migrate

# 4. Crear superusuario administrador
docker exec -it electoral_web python manage.py createsuperuser
```
Acceso web: `http://localhost:8000` (o mediante Nginx en `http://localhost:8080`).

---

## 🌐 8. Repositorio Oficial y Flujo de Trabajo (Git Workflow)

El código fuente oficial del proyecto se encuentra alojado en GitHub:
- **URL del Repositorio**: [https://github.com/Roosivelt-td/mph.git](https://github.com/Roosivelt-td/mph.git)

### 📋 Estrategia de Trabajo Colaborativo (Git Workflow)
Para trabajar de forma ordenada sobre el repositorio, se seguirá el siguiente flujo:
1. **Rama Principal (`main`)**: Contiene la versión estable y lista para producción del sistema electoral.
2. **Ramas de Funcionalidad (`feature/*`)**: Para el desarrollo de nuevas características o mejoras (ej. `feature/votos-partidos`, `feature/pdf-selector`).
3. **Ramas de Corrección (`fix/*`)**: Para solución de incidencias puntuales.

### 🔄 Comandos Básicos de Sincronización
```bash
# Crear y cambiar a una nueva rama de desarrollo
git checkout -b feature/nombre-de-la-caracteristica

# Guardar cambios y realizar commit con convención semántica
git add .
git commit -m "feat: descripción clara de la característica agregada"

# Enviar cambios al repositorio remoto
git push origin feature/nombre-de-la-caracteristica
```
