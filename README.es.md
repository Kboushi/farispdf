# FarisPDF

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | **Español**

<img src="src/farispdf/assets/icon.png" width="120" alt="Icono de FarisPDF">

FarisPDF es un visor y editor de PDF para macOS, desarrollado con Python, PySide6 y PyMuPDF. Funciona de forma nativa en Mac con Apple Silicon y ofrece una interfaz completa en seis idiomas.

![Ventana principal de FarisPDF](docs/screenshot.png)

## Funciones

- **Lectura y navegación:** abrir PDF, modos de página única y desplazamiento continuo, miniaturas de páginas, zoom y ajuste al ancho, pantalla completa, búsqueda de texto con resultado anterior/siguiente, rotación de páginas, archivos recientes y PDF protegidos con contraseña.
- **Edición y anotación:** añadir, editar y eliminar texto; insertar imágenes y firmas manuscritas; dibujar rectángulos, elipses, líneas y flechas; resaltar texto; ocultar texto o un área seleccionada; copiar texto; imprimir y exportar páginas.
- **Eliminar objetos insertados:** haz clic en una imagen, firma o forma insertada con la herramienta Seleccionar y pulsa Supr o Retroceso, o usa el menú contextual. Los gráficos originales del PDF no se modifican.
- **Gestión de páginas:** insertar una página en blanco, duplicar, eliminar o mover la página actual, y extraer o exportar páginas.
- **Esquema y marcadores:** el esquema integrado del PDF se muestra directamente; si no existe, se genera automáticamente a partir de los títulos de las páginas. También puedes añadir marcadores personales guardados localmente para cada archivo.
- **Interfaz en seis idiomas:** 简体中文, English, العربية (de derecha a izquierda), Deutsch, Français y Español. Al iniciar por primera vez, FarisPDF usa automáticamente el idioma del sistema macOS si está disponible; si no, usa inglés. El idioma elegido manualmente se recuerda.

## Descarga e instalación

Descargar la última versión: [FarisPDF 0.1.0 para Apple Silicon (arm64)](https://github.com/Kboushi/farispdf/releases/latest).

Aviso de instalación en español: [FarisPDF-0.1.0-arm64-es.dmg](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-es.dmg). La interfaz de la app sigue automáticamente el idioma de macOS; elegir un DMG solo cambia el texto de la ventana de instalación (otros idiomas: [English](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64.dmg), [简体中文](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-zh.dmg), [العربية](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-ar.dmg), [Deutsch](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-de.dmg), [Français](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-fr.dmg)).

1. Abre `FarisPDF-0.1.0-arm64-es.dmg`.
2. Arrastra **FarisPDF** a la carpeta **Aplicaciones** y expulsa la imagen de disco.
3. Abre FarisPDF desde Launchpad o desde la carpeta Aplicaciones.

Si macOS muestra una advertencia como **«Apple could not verify “FarisPDF” is free of malware…»**, haz clic en **Done** (no hagas clic en **Move to Trash**). Esto ocurre porque la app solo tiene firma ad-hoc y no está notarizada por Apple, no porque se haya detectado malware. Después de mover FarisPDF a Aplicaciones, ejecuta el siguiente comando en Terminal para quitar el atributo de cuarentena y vuelve a abrir la app:

```bash
xattr -dr com.apple.quarantine /Applications/FarisPDF.app
```

Requiere un Mac con Apple Silicon (M1/M2/M3/M4, arm64).

## Compilar desde el código fuente

```bash
uv sync
uv run farispdf
./packaging/build_dmg.sh
```

`uv` usa automáticamente Python 3.15 según `.python-version`. El script de compilación genera seis DMG: `dist/FarisPDF-<version>-arm64.dmg` (aviso en inglés) y las variantes localizadas `-zh`, `-ar`, `-de`, `-fr` y `-es`.

## Estructura del proyecto

```text
src/farispdf/__init__.py   Código de la aplicación
src/farispdf/i18n.py       Traducciones en seis idiomas
src/farispdf/assets/       Iconos de la aplicación
packaging/                 Scripts de compilación del DMG y notas de instalación
```

## Privacidad

FarisPDF funciona completamente en local. Los marcadores personales se guardan en `~/Library/Application Support/FarisPDF/bookmarks.json`; tus archivos PDF no se suben a ningún servidor.

## Licencia

Copyright © 2026 Kboushi.

Con licencia [Apache License, Version 2.0](LICENSE).
