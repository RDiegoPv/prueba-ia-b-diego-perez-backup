# Informe en Power BI: cómo armarlo en 15 minutos

El archivo `output/datos_powerbi.csv` se genera solo cada vez que corre `run.py`. Tiene una fila por correo y
columnas listas para Power BI (todas en español, sin datos confidenciales). Esta guía explica cómo convertirlo en
un informe de una página.

## 1. Instalar y cargar los datos

1. Instale Power BI Desktop (gratis) desde Microsoft Store.
2. Abra Power BI Desktop y elija **Obtener datos > Texto/CSV**.
3. Seleccione `output/datos_powerbi.csv` y haga clic en **Cargar**.
4. Aplique el tema: **Vista > Temas > Examinar temas** y elija `powerbi/tema_lumina.json`.

Si Power BI muestra "Fecha limite" como texto, en **Transformar datos** cambie su tipo a **Fecha** (configuración
regional Inglés de Estados Unidos, porque viene como AAAA-MM-DD) y "Dias restantes" a **Número entero**.

## 2. Medidas (Modelado > Nueva medida)

```
Total correos = COUNTROWS(datos_powerbi)
Atender hoy = CALCULATE([Total correos], datos_powerbi[Prioridad] = "P1", datos_powerbi[Correo repetido] = "No")
Esta semana = CALCULATE([Total correos], datos_powerbi[Prioridad] = "P2", datos_powerbi[Correo repetido] = "No")
Alertas de seguridad = CALCULATE([Total correos], datos_powerbi[Alerta de seguridad] = "Sí")
Avisar a la jefatura = CALCULATE([Total correos], datos_powerbi[Avisar a la jefatura] = "Sí", datos_powerbi[Correo repetido] = "No")
Trabajo apartado = CALCULATE([Total correos], datos_powerbi[Prioridad] = "P4") + CALCULATE([Total correos], datos_powerbi[Correo repetido] = "Sí") + CALCULATE([Total correos], datos_powerbi[Problema ya resuelto] = "Sí")
Resumidos por Gemini = CALCULATE([Total correos], datos_powerbi[Resumen hecho por] = "Gemini")
Coincidencia IA y reglas = DIVIDE(CALCULATE([Total correos], datos_powerbi[Gemini coincide con las reglas] = "Sí"), CALCULATE([Total correos], datos_powerbi[Gemini coincide con las reglas] <> "No aplica"))
```

Dé formato de porcentaje a "Coincidencia IA y reglas".

## 3. Diseño de la página

| Zona | Objeto visual | Qué poner |
|---|---|---|
| Arriba | Cuadro de texto | Título: "Bandeja inteligente de Lumina Pay: qué atender primero" |
| Fila de tarjetas | 6 tarjetas | Atender hoy, Esta semana, Alertas de seguridad, Avisar a la jefatura, Trabajo apartado, Coincidencia IA y reglas |
| Izquierda | Gráfico de barras apiladas | Eje: Equipo responsable. Leyenda: Prioridad. Valores: Total correos. Título: "Carga por equipo" |
| Derecha | Gráfico de anillo | Leyenda: Tipo de correo. Valores: Total correos. Título: "De qué tratan los correos" |
| Abajo | Tabla | Correo, Prioridad, Que tan urgente es, Equipo responsable, Fecha limite, Dias restantes, Avisar a la jefatura, Resumen. Ordenar por "Orden de prioridad" y luego por "Dias restantes" |
| Costado | 2 segmentaciones | Prioridad y Equipo responsable |

Colores de prioridad (Formato > Colores de datos): P1 rojo, P2 naranja, P3 azul y P4 gris (ya vienen en el tema en ese orden).

Para que la tabla muestre la urgencia con color: en la columna Prioridad, **Formato condicional > Color de fondo >
Reglas**: "P1" rojo claro, "P2" naranja claro.

## 4. Guardar y entregar

1. Guarde el archivo como `powerbi/bandeja_inteligente.pbix`.
2. Exporte una copia en PDF: **Archivo > Exportar > Exportar a PDF**, y guárdela como `powerbi/bandeja_inteligente.pdf`
   para que se pueda ver sin tener Power BI.
3. Cada vez que corra `run.py`, en Power BI haga clic en **Actualizar** y el informe toma los datos nuevos.

## Qué explicar del informe

- Las tarjetas responden en cinco segundos: cuánto hay para hoy, qué riesgos hay y cuánto trabajo se apartó.
- La barra por equipo muestra quién está más cargado hoy.
- "Coincidencia IA y reglas" muestra que la IA se mide: no se le cree a ciegas.
- Los correos confidenciales aparecen sin contenido, igual que en el tablero.
