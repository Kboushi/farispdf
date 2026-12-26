# FarisPDF

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | **Deutsch** | [Français](README.fr.md) | [Español](README.es.md)

<img src="src/farispdf/assets/icon.png" width="120" alt="FarisPDF-Symbol">

FarisPDF ist ein PDF-Betrachter und -Editor für macOS, entwickelt mit Python, PySide6 und PyMuPDF. Die App läuft nativ auf Macs mit Apple Silicon und bietet eine vollständige Oberfläche in sechs Sprachen.

![FarisPDF-Hauptfenster](docs/screenshot.png)

## Funktionen

- **Lesen und Navigieren:** PDFs öffnen, Einzelseiten- und Endlosmodus, Seitenminiaturen, Zoomen und An-Fensterbreite-Anpassen, Vollbild, Textsuche mit vorherigem/nächstem Treffer, Seiten drehen, zuletzt geöffnete Dateien und passwortgeschützte PDFs.
- **Bearbeiten und Kommentieren:** Text hinzufügen, ändern und löschen; Bilder und handschriftliche Unterschriften einfügen; Rechtecke, Ellipsen, Linien und Pfeile zeichnen; Text markieren; ausgewählten Text oder einen ausgewählten Bereich schwärzen; Text kopieren; Seiten drucken und exportieren.
- **Eingefügte Objekte löschen:** Klicken Sie mit dem Auswahlwerkzeug auf ein eingefügtes Bild, eine Unterschrift oder eine Form und drücken Sie Delete oder Backspace – oder verwenden Sie das Rechtsklick-Menü. Originale Grafiken im PDF bleiben unverändert.
- **Seitenverwaltung:** Leere Seite einfügen, aktuelle Seite duplizieren, löschen oder nach oben/unten verschieben sowie Seiten extrahieren und exportieren.
- **Gliederung und Lesezeichen:** Das eingebettete Inhaltsverzeichnis des PDFs wird direkt angezeigt; fehlt es, wird automatisch eine Gliederung aus den Seitenüberschriften erzeugt. Zusätzlich können persönliche Lesezeichen pro Datei lokal gespeichert werden.
- **Oberfläche in sechs Sprachen:** 简体中文, English, العربية (von rechts nach links), Deutsch, Français und Español. Beim ersten Start verwendet FarisPDF automatisch die unterstützte macOS-Systemsprache, andernfalls Englisch; eine manuell gewählte Sprache wird gespeichert.

## Download und Installation

Neueste Version herunterladen: [FarisPDF 0.1.0 für Apple Silicon (arm64)](https://github.com/Kboushi/farispdf/releases/latest).

Deutscher Installationshinweis: [FarisPDF-0.1.0-arm64-de.dmg](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-de.dmg). Die App-Oberfläche folgt automatisch Ihrer macOS-Sprache; die Wahl des DMG ändert nur den Hinweistext im Installationsfenster (weitere Sprachen: [English](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64.dmg), [简体中文](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-zh.dmg), [العربية](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-ar.dmg), [Français](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-fr.dmg), [Español](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-es.dmg)).

1. Öffnen Sie `FarisPDF-0.1.0-arm64-de.dmg`.
2. Ziehen Sie **FarisPDF** in den Ordner **Programme** und werfen Sie das Disk-Image anschließend aus.
3. Starten Sie FarisPDF über Launchpad oder den Ordner Programme.

Wenn macOS eine Warnung wie **„Apple could not verify ‘FarisPDF’ is free of malware…“** anzeigt, klicken Sie auf **Done** (nicht auf **Move to Trash**). Das liegt daran, dass die App nur ad-hoc signiert und nicht von Apple notarisiert ist – es wurden keine Schadprogramme gefunden. Führen Sie nach dem Kopieren von FarisPDF in den Ordner „Programme“ folgenden Befehl im Terminal aus, um das Quarantäne-Flag zu entfernen, und öffnen Sie die App erneut:

```bash
xattr -dr com.apple.quarantine /Applications/FarisPDF.app
```

Erfordert einen Mac mit Apple Silicon (M1/M2/M3/M4, arm64).

## Aus dem Quellcode bauen

```bash
uv sync
uv run farispdf
./packaging/build_dmg.sh
```

`uv` verwendet automatisch Python 3.15 gemäß `.python-version`. Das Build-Skript erzeugt sechs DMGs: `dist/FarisPDF-<version>-arm64.dmg` (englischer Hinweis) sowie die lokalisierten Varianten `-zh`, `-ar`, `-de`, `-fr` und `-es`.

## Projektstruktur

```text
src/farispdf/__init__.py   Anwendungscode
src/farispdf/i18n.py       Übersetzungen für sechs Sprachen
src/farispdf/assets/       Anwendungssymbole
packaging/                 DMG-Build-Skripte und Installationshinweise
```

## Datenschutz

FarisPDF arbeitet vollständig lokal. Persönliche Lesezeichen werden in `~/Library/Application Support/FarisPDF/bookmarks.json` gespeichert; Ihre PDF-Dateien werden nirgendwohin hochgeladen.

## Lizenz

Copyright © 2026 Kboushi.

Lizenziert unter der [Apache License, Version 2.0](LICENSE).
