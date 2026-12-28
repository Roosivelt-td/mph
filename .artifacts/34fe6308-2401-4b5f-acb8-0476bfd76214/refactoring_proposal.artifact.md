# Propuesta Avanzada de Normalización y Arquitectura de Base de Datos

Esta propuesta amplía el modelo relacional introduciendo **tablas maestras / catálogos (Lookup Tables)** para normalizar los datos, evitar campos de texto libres, cumplir con la Tercera Forma Normal (3NF) y mantener una estructura robusta y escalable.

---

## 1. Nuevas Tablas de Catálogo (Normalización)

Para evitar duplicidad y estandarizar valores (como cargos, tipos de documentos, estados, etc.), se incorporan las siguientes tablas maestras:

1. **`TipoCargo` (Catálogo de Cargos):**
   * `id_tipo_cargo` (PK)
   * `nombre_cargo` (Ej: Alcalde, Teniente Alcalde, Regidor)
   * `orden` (para jerarquía visual)

2. **`TipoDocumento` (Catálogo de Tipos de Documentos):**
   * `id_tipo_documento` (PK)
   * `codigo` (Ej: PADRON, ACTA_COMPLETA, ACTA, EXPEDIENTE)
   * `descripcion`

3. **`EstadoProceso` (Catálogo de Estados):**
   * `id_estado` (PK)
   * `nombre_estado` (Ej: Planificado, En curso, Finalizado, Suspendido)

---

## 2. Estructura de Tablas Actualizadas y Normalizadas

### 📌 Dominio Geográfico (Territorio)
* **`Provincia`** (`id_provincia`, `nombre`, `departamento`)
* **`Distrito`** (`id_distrito`, `id_provincia` (FK), `nombre`)
* **`CentroPoblado`** (`id_centro_poblado`, `id_distrito` (FK), `nombre`, `codigo_ubigeo`)

### 📌 Dominio Electoral y Procesos
* **`ProcesoElectoral`** (`id_proceso_electoral`, `nombre_proceso`, `id_estado` (FK), `fecha_eleccion`, `descripcion`)
* **`ProcesoElectoralCentroPoblado`** (`id_proceso_electoral` (PK/FK), `id_centro_poblado` (PK/FK), `bloqueado`, `fecha_registro`)

### 📌 Dominio de Partidos y Listas (Normalizado)
* **`PartidoPolitico`** (`id_partido`, `id_proceso_electoral` (FK), `nombre_partido`, `sigla`, `logo`, `orden`)
* **`IntegranteLista`** (`id_integrante`, `id_partido` (FK), `id_proceso_electoral` (FK), `id_centro_poblado` (FK, opcional), `id_tipo_cargo` (FK), `nombres`, `apellido_paterno`, `apellido_materno`, `dni`, `expediente_pdf`)

### 📌 Dominio de Votación y Actas
* **`MesaElectoral`** (`id_mesa_electoral`, `id_proceso_electoral` (FK), `id_centro_poblado` (FK), `numero_mesa`, `electores_habiles`)
* **`ActaElectoral`** (`id_acta_electoral`, `id_mesa_electoral` (FK/UK), `votos_validos`, `votos_blancos`, `votos_nulos`, `votos_impugnados`, `total_votos`, `documento_pdf`, `hash_sha256`, `observaciones`)
* **`VotoPartidoMesa`** (`id_voto_partido_mesa`, `id_acta_electoral` (FK), `id_partido` (FK), `cantidad_votos`)

### 📌 Dominio de Resultados y Auditoría
* **`ConsolidadoCentroPoblado`** (`id_consolidado`, `id_proceso_electoral` (FK), `id_centro_poblado` (FK), `id_lista_ganadora` (FK), `ganador_confirmado_oficial`, `resolucion_numero`, `total_votos`, `votos_validos`, `incidencias_violentas`)
* **`RegistroAuditoria`** (`id_auditoria`, `usuario`, `accion`, `modelo_afectado`, `objeto_id`, `direccion_ip`, `fecha`)

---

## 3. Diagrama ER Normalizado (Con Tablas Maestras)

```mermaid
erDiagram
    Provincia ||--o{ Distrito : contiene
    Distrito ||--o{ CentroPoblado : contiene

    EstadoProceso ||--o{ ProcesoElectoral : define
    ProcesoElectoral ||--o{ ProcesoElectoralCentroPoblado : gestiona
    CentroPoblado ||--o{ ProcesoElectoralCentroPoblado : participa

    ProcesoElectoral ||--o{ MesaElectoral : agrupa
    CentroPoblado ||--o{ MesaElectoral : aloja

    MesaElectoral ||--|| ActaElectoral : genera
    ActaElectoral ||--o{ VotoPartidoMesa : registra
    PartidoPolitico ||--o{ VotoPartidoMesa : recibe

    ProcesoElectoral ||--o{ PartidoPolitico : participa
    TipoCargo ||--o{ IntegranteLista : clasifica
    PartidoPolitico ||--o{ IntegranteLista : compone
    ProcesoElectoral ||--o{ ConsolidadoCentroPoblado : consolida
    CentroPoblado ||--o{ ConsolidadoCentroPoblado : resume
```

## 4. Ventajas de esta Normalización Avanzada
1. **Eliminación de campos de texto libre (Magic Strings / Hardcoded Strings):** Los cargos, estados y tipos de documentos pasan a ser entidades relacionales con IDs propios (`id_tipo_cargo`, `id_estado`), facilitando filtros y mantenimiento de catálogos.
2. **Estructura Digna de Producción (3NF):** Cumple con los estándares formales de bases de datos relacionales, reduciendo anomalías de actualización.
3. **Escalabilidad:** Permite agregar nuevos cargos o estados sin modificar la estructura del código ni realizar migraciones complejas.
