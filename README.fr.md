# FarisPDF

[English](README.md) | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | **Français** | [Español](README.es.md)

<img src="src/farispdf/assets/icon.png" width="120" alt="Icône FarisPDF">

FarisPDF est un lecteur et éditeur de PDF pour macOS, développé avec Python, PySide6 et PyMuPDF. Il fonctionne nativement sur les Mac équipés d'une puce Apple Silicon et propose une interface complète en six langues.

![Fenêtre principale de FarisPDF](docs/screenshot.png)

## Fonctionnalités

- **Lecture et navigation :** ouvrir des PDF, modes page unique et défilement continu, miniatures des pages, zoom et ajustement à la largeur, plein écran, recherche de texte avec résultat précédent/suivant, rotation des pages, fichiers récents et PDF protégés par mot de passe.
- **Édition et annotation :** ajouter, modifier et supprimer du texte ; insérer des images et des signatures manuscrites ; dessiner des rectangles, ellipses, lignes et flèches ; surligner du texte ; masquer du texte ou une zone sélectionnée ; copier du texte ; imprimer et exporter des pages.
- **Suppression des objets insérés :** cliquez sur une image, une signature ou une forme insérée avec l'outil Sélectionner, puis appuyez sur Suppr ou Retour arrière, ou utilisez le menu contextuel. Les dessins d'origine du PDF ne sont jamais modifiés.
- **Gestion des pages :** insérer une page vierge, dupliquer, supprimer ou déplacer la page courante, extraire et exporter des pages.
- **Sommaire et signets :** le sommaire intégré du PDF s'affiche directement ; s'il est absent, un sommaire est généré automatiquement à partir des titres des pages. Vous pouvez aussi ajouter des signets personnels enregistrés localement pour chaque fichier.
- **Interface en six langues :** 简体中文, English, العربية (de droite à gauche), Deutsch, Français et Español. Au premier lancement, FarisPDF utilise automatiquement la langue système de macOS si elle est prise en charge, sinon l'anglais ; toute langue choisie manuellement est mémorisée.

## Téléchargement et installation

Télécharger la dernière version : [FarisPDF 0.1.0 pour Apple Silicon (arm64)](https://github.com/Kboushi/farispdf/releases/latest).

Invite d'installation en français : [FarisPDF-0.1.0-arm64-fr.dmg](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-fr.dmg). L'interface de l'application suit automatiquement la langue de macOS ; le choix du DMG modifie uniquement le texte affiché dans la fenêtre d'installation (autres langues : [English](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64.dmg), [简体中文](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-zh.dmg), [العربية](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-ar.dmg), [Deutsch](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-de.dmg), [Español](https://github.com/Kboushi/farispdf/releases/latest/download/FarisPDF-0.1.0-arm64-es.dmg)).

1. Ouvrez `FarisPDF-0.1.0-arm64-fr.dmg`.
2. Faites glisser **FarisPDF** dans le dossier **Applications**, puis éjectez l'image disque.
3. Lancez FarisPDF depuis Launchpad ou le dossier Applications.

Si macOS affiche un avertissement du type **« Apple could not verify ‘FarisPDF’ is free of malware… »**, cliquez sur **Done** (ne cliquez pas sur **Move to Trash**). Cela se produit parce que l'application n'est signée qu'en ad-hoc et n'est pas notariée par Apple, et non parce qu'un malware a été détecté. Après avoir placé FarisPDF dans Applications, exécutez la commande suivante dans le Terminal pour retirer l'attribut de quarantaine, puis rouvrez l'application :

```bash
xattr -dr com.apple.quarantine /Applications/FarisPDF.app
```

Nécessite un Mac avec Apple Silicon (M1/M2/M3/M4, arm64).

## Compiler depuis les sources

```bash
uv sync
uv run farispdf
./packaging/build_dmg.sh
```

`uv` utilise automatiquement Python 3.15 comme indiqué dans `.python-version`. Le script de compilation génère six DMG : `dist/FarisPDF-<version>-arm64.dmg` (invite en anglais) ainsi que les variantes localisées `-zh`, `-ar`, `-de`, `-fr` et `-es`.

## Structure du projet

```text
src/farispdf/__init__.py   Code de l'application
src/farispdf/i18n.py       Traductions en six langues
src/farispdf/assets/       Icônes de l'application
packaging/                 Scripts de création du DMG et notes d'installation
```

## Confidentialité

FarisPDF fonctionne entièrement en local. Les signets personnels sont enregistrés dans `~/Library/Application Support/FarisPDF/bookmarks.json` ; vos fichiers PDF ne sont envoyés nulle part.

## Licence

Copyright © 2026 Kboushi.

Sous licence [Apache License, Version 2.0](LICENSE).
