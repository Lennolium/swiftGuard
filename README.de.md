<!-- markdownlint-disable MD033 -->
<div align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="src/swiftguard/resources/assets/branding/app-icon.svg">
    <source type="image/png" srcset="docs/branding/swiftguard-sheen-hd.png">
    <img src="src/swiftguard/resources/assets/branding/app-icon.svg" alt="" width="106" height="106" align="middle">
  </picture><picture><source media="(max-width: 480px)" srcset="docs/branding/header-spacer-mobile.svg"><img src="docs/branding/header-spacer.svg" alt="" width="1" align="middle"></picture>
  &nbsp;&nbsp;&nbsp;
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/branding/banner-dark.svg">
    <img src="docs/branding/banner-light.svg" alt="swiftGuard" width="336" align="middle">
  </picture>
  <br><br>
  <p>Überwachung physischer Veränderungen für macOS</p>
  <a href="https://github.com/Lennolium/swiftGuard/commits/main"><img src="https://img.shields.io/github/last-commit/Lennolium/swiftGuard?label=Last%20Updated&amp;style=flat-square&amp;color=orange" alt="Letzte Aktualisierung"></a>
  <a href="https://github.com/Lennolium/swiftGuard/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Lennolium/swiftGuard/ci.yml?branch=main&amp;event=push&amp;style=flat-square&amp;label=CI" alt="CI-Status des Main-Branches"></a>
  <!-- ci:coverage --><a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Coverage-92.4%25-brightgreen?style=flat-square" alt="ARM coverage snapshot: 92.4 percent"></a><!-- /ci:coverage -->
  <!-- build:version --><img src="https://img.shields.io/badge/Version-1.0.2-brightgreen?style=flat-square" alt="Source version 1.0.2"><!-- /build:version -->
  <br>
  <a href="INSTALL.md#before-installing"><img src="https://img.shields.io/badge/macOS-15%2B-236aa6?style=flat-square&amp;logo=apple" alt="macOS 15 und neuer"></a>
  <!-- build:app-size --><a href="#installation"><img src="https://img.shields.io/badge/App%20size-131.6%20MiB-yellow?style=flat-square" alt="App size: 131.6 MiB"></a><!-- /build:app-size -->
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-blueviolet?style=flat-square" alt="Lizenz GPL-3.0-only"></a>
</div>
<!-- markdownlint-enable MD033 -->

<!-- README-I18N:START -->

<div align="center">
  <a href="./README.md">English</a> | <strong>Deutsch</strong>
</div>

<!-- README-I18N:END -->

<div align="center">
  <h1></h1>
</div>

<div align="center">
  <p>swiftGuard überwacht USB-, Bluetooth-, WLAN- und Stromänderungen an deinem
  Mac. Wähle vertrauenswürdige Geräte und Netzwerke und richte über die
  Menüleiste einen Countdown, eine optionale E-Mail-Benachrichtigung mit
  Webcam-Foto und eine lokale Reaktion ein. Du kannst auch Dateien und Ordner
  zum Schreddern auswählen. Bei aktivem Schutz können überwachte Geräte- und
  Netzwerkänderungen entsprechend deinen Sensor- und Freigabeeinstellungen
  die konfigurierte Reaktion auslösen.</p>
  <p>Du möchtest verstehen, wie swiftGuard funktioniert, statt dich auf mein
  Wort zu verlassen? Das <a href="WHITEPAPER.md">WHITEPAPER</a> erklärt
  Architektur, Bedrohungsmodell und Grenzen im Detail.</p>
</div>

<div align="center">
  <a href="https://www.paypal.me/smogg"><img src="https://img.shields.io/badge/Donate-Paypal-blue?style=flat-square&amp;logo=paypal" alt="Mit PayPal spenden"></a>
  <a href="https://buymeacoffee.com/lennolium"><img src="https://img.shields.io/badge/Buy%20me%20a-Coffee-f5d132?style=flat-square&amp;logo=buymeacoffee" alt="Buy me a coffee"></a>
</div>

&nbsp;

## Inhalt

- [Funktionen](#funktionen)
- [Warum dich das interessieren sollte](#warum-dich-das-interessieren-sollte)
- [Screenshots](#screenshots)
- [Installation](#installation)
- [Verwendung](#verwendung)
- [Datenschutz und Netzwerkzugriffe](#datenschutz-und-netzwerkzugriffe)
- [Entwicklung](#entwicklung)
- [Roadmap](#roadmap)
- [Sicherheit und Codequalität](#sicherheit-und-codequalität)
- [Community](#community)
- [Danksagung](#danksagung)
- [Lizenz](#lizenz)

&nbsp;

## Funktionen

- **Überwachung:** USB-, Bluetooth-, WLAN- und Stromänderungen kontinuierlich beobachten.
- **Freigaben:** Vertrauenswürdige Geräte und Netzwerke freigeben und Dead-Man-Switches einrichten.
- **Schutzreaktionen:** Countdown und eine Reaktion wie Herunterfahren oder Ruhezustand wählen, optional mit E-Mail-Benachrichtigung, Webcam-Foto und Dateischreddern.
- **Anpassbar:** Biometrische Authentifizierung (TouchID), Tastenkürzel und Countdown-Töne konfigurieren.
- **Ressourcenschonend:** Auf geringen Ressourcenverbrauch für gute Leistung und Akkulaufzeit ausgelegt.
- **Unauffällig:** Läuft in der macOS-Menüleiste und hält Unterbrechungen gering.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/branding/readme/protection-flow-de-dark.svg">
  <img src="docs/branding/readme/protection-flow-de.svg" alt="Bei aktivem Schutz bewertet swiftGuard überwachte Änderungen anhand deiner Einstellungen. Eine auslösende Änderung startet einen Countdown; wird er nicht entschärft, wird die konfigurierte Reaktion angefordert.">
</picture>

&nbsp;

## Warum dich das interessieren sollte

Einige Gründe, swiftGuard zu nutzen:

- **Anti-Forensik:** An einen unbeaufsichtigten Mac kann ein Gerät angeschlossen
  werden, etwa ein [Mouse Jiggler](https://en.wikipedia.org/wiki/Mouse_jiggler),
  der eine Sitzung aktiv hält. swiftGuard kann auf erkannte, nicht freigegebene
  Geräteänderungen reagieren.
- **Datenabfluss:** Du möchtest nicht, dass jemand über USB Dokumente auf
  deinen Computer überträgt oder von ihm kopiert.
- **Öffentliche Orte:** In Bibliotheken, Cafés oder anderen gemeinsam genutzten
  Räumen können Geräte- und Netzwerkänderungen Hinweise liefern, wenn du deinen
  Mac nicht ständig beobachten kannst. Die
  [Beschlagnahmung des Silk-Road-Laptops](https://www.ccn.com/fbi-illegally-stole-ross-ulbrichts-laptop-brought-silk-road/)
  zeigt, warum ein entsperrter Computer an einem öffentlichen Ort verwundbar
  sein kann.
- **Whistleblower:** Wer mit vertraulichen Dokumenten arbeitet, kann swiftGuard
  so konfigurieren, dass es bei einer Polizeirazzia oder anderen Vorfällen
  versucht, ausgewählte Dateien zu schreddern.
- **Ein entfernbares Anwesenheitssignal:** Ein vertrauenswürdiges USB-Gerät lässt sich als
  Dead-Man-Switch einrichten. Bei seiner Trennung startet swiftGuard einen
  Countdown und führt die gewählte Reaktion aus.
- **Verwaltete Umgebungen:** Die Überwachung kann bestehende physische
  Sicherheitsmaßnahmen ergänzen, auch auf einem Mac als Server.

> **Tipp:** Befestige ein USB-Gerät mit einem Kabel an dir und richte es als
> Dead-Man-Switch ein. Wenn du ausgeraubt oder anderweitig von deinem Mac
> getrennt wirst, führt swiftGuard die konfigurierte Reaktion aus.

&nbsp;

## Screenshots

<p align="center">
  <a href="docs/SCREENSHOTS.md#protection-overview">
    <picture>
      <source media="(max-width: 767px) and (prefers-color-scheme: dark)" srcset="docs/screenshots/01-overview-dark.png">
      <source media="(max-width: 767px)" srcset="docs/screenshots/01-overview-light.png">
      <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/01-overview-dark-desktop.png">
      <img src="docs/screenshots/readme/01-overview-light-desktop.png" alt="swiftGuard-Schutzübersicht" width="100%">
    </picture>
  </a>
</p>

<p align="center">
  <a href="docs/SCREENSHOTS.md#devices-and-approvals">
    <picture>
      <source media="(max-width: 767px) and (prefers-color-scheme: dark)" srcset="docs/screenshots/readme/03-devices-dark-mobile.png">
      <source media="(max-width: 767px)" srcset="docs/screenshots/readme/03-devices-light-mobile.png">
      <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/03-devices-dark-desktop.png">
      <img src="docs/screenshots/readme/03-devices-light-desktop.png" alt="Gerätefreigaben und USB-Dead-Man-Switch" width="50%"></picture></a><a href="docs/SCREENSHOTS.md#incident-countdown"><picture><source media="(max-width: 767px) and (prefers-color-scheme: dark)" srcset="docs/screenshots/readme/04-countdown-dark-mobile.png"><source media="(max-width: 767px)" srcset="docs/screenshots/readme/04-countdown-light-mobile.png"><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/04-countdown-dark-desktop.png"><img src="docs/screenshots/readme/04-countdown-light-desktop.png" alt="Vorfall mit Countdown und Entschärfung" width="50%">
    </picture>
  </a>
</p>

Weitere Detailansichten der Oberfläche findest du in der [Screenshot-Galerie](docs/SCREENSHOTS.md).

&nbsp;

## Installation

**Geführte Installation:** Kopiere diesen Befehl ins macOS-Terminal.
Er lädt [`install.sh`](install.sh) herunter und führt es aus. Das Skript
wählt das passende Paket, prüft den Download und fragt vor dem Öffnen des
Installationsprogramms nach.

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Lennolium/swiftGuard/main/install.sh)"
```

Prüfe das [Skript](install.sh), bevor du den Befehl ausführst. Voraussetzungen und
die Prüfung des Signierschlüssels stehen in der [Skriptanleitung](INSTALL.md#guided-download-script).

Für den manuellen Download und die Prüfung:

1. **Herunterladen:** Öffne [GitHub Releases](https://github.com/Lennolium/swiftGuard/releases)
   und lade `swiftGuard-arm64.pkg` für Apple Silicon oder
   `swiftGuard-x86_64.pkg` für Intel herunter. Wenn du nicht sicher bist,
   welchen Mac du hast, schau unter **Apple-Menü → Über diesen Mac** nach.
2. **Überprüfen (empfohlen):** Lade die passenden Dateien `SHA256SUMS` und
   `SHA256SUMS.asc` zusammen mit dem Paket herunter. Lade den
   [öffentlichen Release-Schlüssel von keys.openpgp.org](https://keys.openpgp.org/vks/v1/by-fingerprint/F452A2521A91043CA02D4C065BE3C31EF9DFCEA7)
   herunter und speichere ihn als `swiftguard-release-key.asc`. Sein vollständiger
   Fingerabdruck lautet `F452 A252 1A91 043C A02D 4C06 5BE3 C31E F9DF CEA7`.
   Dieser Download ist von GitHub getrennt, ein Schlüsselserver bestätigt aber
   nicht die Identität des Inhabers: Authentifiziere den Fingerabdruck unabhängig,
   bevor du den Schlüssel verwendest. Mit installiertem GnuPG
   und allen Dateien im Downloads-Ordner beispielsweise so:

   ```bash
   cd ~/Downloads
   gpg --import ~/Downloads/swiftguard-release-key.asc
   gpg --fingerprint
   gpg --verify SHA256SUMS.asc SHA256SUMS
   shasum -a 256 -c --ignore-missing SHA256SUMS
   ```

   Prüfe, ob die Signatur zum
   unabhängig authentifizierten Schlüssel gehört und dein ausgewähltes Paket
   `OK` meldet; die Prüfsummendatei kann beide Architekturen enthalten.
   Schlägt die Prüfung fehl oder lässt sich der Schlüssel nicht
   authentifizieren, installiere das Paket nicht. Die
   [Prüfanleitung](INSTALL.md#verify-the-download) erklärt die einzelnen Schritte.
3. **Installieren:** Melde dich als die Person an, die swiftGuard verwenden
   wird. Öffne das PKG und folge den Installer-Anweisungen einschließlich der
   Administratorfreigabe. Das PKG ist nicht mit einer Apple Developer ID
   signiert oder notarisiert; App und Helper sind selbstsigniert. Falls macOS
   das überprüfte PKG oder die App blockiert, lies die Warnung und suche unter
   **Systemeinstellungen → Datenschutz & Sicherheit** nach **Dennoch öffnen**.
   PKG und App benötigen möglicherweise separate Freigaben. Siehe die
   [Anleitung zum sicheren Öffnen](INSTALL.md#macos-security-warnings).
4. **Öffnen:** Starte swiftGuard aus dem Programme-Ordner.
5. **Einrichten:** Folge der [Anleitung für den ersten Start](INSTALL.md#first-launch-and-setup).
   Prüfe Geräte, Sensoren und Reaktionen, bevor du den Schutz aktivierst:
   Ein nicht freigegebenes angeschlossenes Gerät kann sofort einen Vorfall
   auslösen.

Die Überprüfung ist optional, aber empfohlen; ohne sie lässt sich nicht
feststellen, ob ein Download authentisch und unverändert ist. Die
[ausführliche Installationsanleitung](INSTALL.md) behandelt Kompatibilität,
Schlüsselbund- und WLAN-Berechtigungen, Updates und Fehlerbehebung.

&nbsp;

## Verwendung

Öffne swiftGuard über die Menüleiste und passe die Überwachung an deine
Nutzung an:

1. **Geräte:** Prüfe angeschlossene Geräte und gib nur vertrauenswürdige
   Identitäten frei. Vertrauenswürdige USB- und Bluetooth-Geräte oder
   WLAN-Netzwerke kannst du auch als Dead-Man-Switches einrichten.
2. **Sensoren:** Wähle aus, welche USB-, Bluetooth-, WLAN- und Stromänderungen
   überwacht werden sollen. Bei neuen Konfigurationen ist nur USB aktiviert;
   bestehende Einstellungen bleiben erhalten. Für die WLAN-Überwachung wird
   die macOS-Standortfreigabe zum Lesen der SSID benötigt.
3. **Reaktionen:** Stelle einen Countdown ein und wähle eine lokale Reaktion,
   etwa Herunterfahren oder Ruhezustand. E-Mail-Benachrichtigungen,
   Dateischreddern und ein Webcam-Foto sind optional.
4. **Schutz aktivieren:** Prüfe deine Auswahl vor der Aktivierung. Wenn ein
   Vorfall beginnt, kannst du den Countdown mit der eingestellten
   Authentifizierungsmethode entschärfen, falls aktiviert. Das Pausieren des
   Schutzes beendet keinen bereits laufenden Countdown, erlaubt dir aber,
   Geräte- oder Netzwerkänderungen ohne neue Reaktion freizugeben.
5. **Ereignisse:** Sieh erkannte Änderungen und gemeldete Ergebnisse von
   Reaktionen ein.

Schritt-für-Schritt-Anleitungen und Hilfe bei Problemen findest du im
[swiftGuard-Wiki](https://github.com/Lennolium/swiftGuard/wiki) auf Englisch.

Im Hintergrund läuft ein separater privilegierter Helper, der Reaktionen wie
Herunterfahren und das Schreddern von Dateien und Ordnern ausführt. Details
stehen in der [Laufzeitreferenz](docs/reference/RUNTIME-REFERENCE.md).

&nbsp;

## Datenschutz und Netzwerkzugriffe

Automatische Update-Prüfungen sind **standardmäßig ausgeschaltet** und lassen
sich in den Einstellungen aktivieren. Auch *Jetzt prüfen* kontaktiert
GitHub. Jede Prüfung sendet eine HTTPS-Anfrage an die GitHub-Release-API;
GitHub erhält deine IP-Adresse und einen festen `User-Agent`-Header im
Browserformat, aber nicht deine installierte App-Version, Einstellungen oder
Gerätedaten. Wenn aktiviert, erfolgen Prüfungen beim Start und ungefähr
wöchentlich während des Betriebs. Updates werden nicht automatisch
heruntergeladen oder installiert. Es werden **keine Nutzungsanalysen** oder 
Telemetriedaten gesammelt oder an einen Server gesendet. 
Die App benötigt keine Internetverbindung, um zu funktionieren.

**WLAN:** macOS verlangt die Berechtigung für Ortungsdienste, um den
WLAN-Namen (SSID) zu lesen. swiftGuard fordert keine Koordinaten an und sendet
keinen geografischen Standort. Ohne die Berechtigung meldet ein aktivierter
WLAN-Sensor eine unvollständige Überwachung; andere Sensoren laufen unabhängig
weiter.

**E-Mail und Kamera:** E-Mails sind optional und verwenden den von dir
eingerichteten SMTP-Server. Für Gmail findest du eine
[SMTP-Einrichtungsanleitung](INSTALL.md#gmail-smtp-setup).
Wenn du auch ein Webcam-Foto aktivierst, kann es
einer Benachrichtigung angehängt werden. Eine Release-Seite wird im Browser
geöffnet. Der [Berechtigungsleitfaden](INSTALL.md#permissions-and-network-access)
erklärt die einzelnen Berechtigungen und Netzwerkverbindungen.

&nbsp;

## Entwicklung

Beide Verzeichnisse müssen unter `src/` nebeneinander liegen: Der
Produktionsbuilder und der Helper-Build verwenden Dateien des jeweils anderen
Verzeichnisses.

- [`src/swiftguard/`](src/swiftguard/README.md): App sowie Installations-,
  Entwicklungs- und Sicherheitsdokumentation.
- [`src/swiftguardhelper/`](src/swiftguardhelper/README.md): Helper-Quellcode,
  Protokoll, Bereitstellung und Betriebsanforderungen.

Normale Quellcode-Starts und `--dev` überwachen echte Hardware; sie sind keine
isolierten Vorschauen. Nutze die Tests und Fixtures aus der
[Entwicklungsreferenz](docs/reference/DEVELOPMENT-REFERENCE.md) und lies den
[Beitragsleitfaden](.github/CONTRIBUTING.md), bevor du Änderungen vorschlägst.

Für einen lokalen Release-Build richte die Build-Voraussetzungen ein und führe
`./build.command` im Repository-Root aus. Fehlende Python-Build- und
Analyseumgebungen werden automatisch erstellt; Python 3.15 und die übrigen
Systemvoraussetzungen müssen bereits installiert sein. Die
[Build-Referenz](docs/reference/BUILD-REFERENCE.md) beschreibt Signierung und geänderte
Dateien. Der Build installiert die App nicht, sondern erstellt ein
`.pkg`-Installationspaket im Verzeichnis `dist/`.

&nbsp;

## Roadmap

| **Jetzt** | **Als Nächstes** | **Später** |
| --- | --- | --- |
| Linux-Unterstützung hinzufügen | Weitere Übersetzungen hinzufügen | Unabhängige professionelle Sicherheitsprüfung |
| Auf Post-Quantum-Verschlüsselung umstellen | Automatische Updates und geführte Upgrades (aktuell: Benachrichtigung) | Apple Developer ID-Signierung und Notarisierung |
| Homebrew Installation anbieten| Benutzerdefinierte lokale Gegenmaßnahmen hinzufügen | Leistungsbenchmarks |

&nbsp;

## Sicherheit und Codequalität

<a href="https://github.com/Lennolium/swiftGuard/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Lennolium/swiftGuard/ci.yml?branch=main&amp;event=push&amp;style=flat-square&amp;label=CI%20checks" alt="Status der CI-Prüfungen auf Main"></a> <a href="https://github.com/Lennolium/swiftGuard/actions/workflows/codeql.yml"><img src="https://img.shields.io/github/actions/workflow/status/Lennolium/swiftGuard/codeql.yml?branch=main&amp;event=push&amp;style=flat-square&amp;label=CodeQL" alt="Status des CodeQL-Workflows auf Main"></a> <!-- ci:coverage-quality --><a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Coverage-92.4%25-brightgreen?style=flat-square" alt="ARM coverage snapshot: 92.4 percent"></a><!-- /ci:coverage-quality --> <a href="https://app.codacy.com/gh/Lennolium/swiftGuard/dashboard?utm_source=gh&amp;utm_medium=referral&amp;utm_content=&amp;utm_campaign=Badge_grade"><img src="https://app.codacy.com/project/badge/Grade/bf661c0886f84827a19e198e617f2206" alt="Codacy-Codequalitätsbewertung"></a>

<!-- markdownlint-disable MD033 -->
<!-- ci:analysis -->
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Ruff%20sec-passing-brightgreen?style=flat-square" alt="Ruff sec: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Semgrep-passing-brightgreen?style=flat-square" alt="Semgrep: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Gitleaks-passing-brightgreen?style=flat-square" alt="Gitleaks: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Pysa-passing-brightgreen?style=flat-square" alt="Pysa: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/PMD%20CPD-passing-brightgreen?style=flat-square" alt="PMD CPD: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50084925885"><img src="https://img.shields.io/badge/Trivy-passing-brightgreen?style=flat-square" alt="Trivy: 0 findings"></a>
<!-- /ci:analysis -->
<!-- markdownlint-enable MD033 -->

<!-- ci:date -->Coverage und Befunde sind Momentaufnahmen des CI-Laufs vom 2026-12-17. Die Coverage kombiniert Python-Anweisungen und Rust-Zeilen, gewichtet auf ARM.<!-- /ci:date -->

Das [WHITEPAPER](WHITEPAPER.md) beschreibt Bedrohungsmodell und
Designgrenzen. Release-Builds führen isolierte Python- und Rust-Tests mit
Coverage aus, formatieren Python mit Ruff und melden Befunde von
Ruff-Sicherheitsregeln, Semgrep, Gitleaks, Pysa, PMD CPD und Trivy.
Befunde der Ruff-Sicherheitsregeln lassen die CI-Analyse und Release-Builds mit
aktivierter Quellcodeanalyse fehlschlagen; andere Scannerbefunde werden als
Warnungen gemeldet.
Separate Entwicklungsprüfungen umfassen Ruff-Linting, mypy-Typprüfung sowie Rusts
`cargo fmt` und Clippy. Die [Entwicklungsreferenz](docs/reference/DEVELOPMENT-REFERENCE.md#checks-and-previews)
und die [Helper-README](src/swiftguardhelper/README.md) enthalten die Befehle.
Automatisierte Prüfungen ersetzen keine unabhängige Sicherheitsprüfung.
Ich bin offen für eine Zusammenarbeit mit Sicherheitsforschenden und plane,
in Zukunft eine professionelle Sicherheitsprüfung durchführen zu lassen.

&nbsp;

## Community

Fehlerberichte, Verbesserungen der Dokumentation, Übersetzungen und
Codebeiträge sind willkommen. Wenn du das Projekt unterstützen möchtest,
findest du die [Unterstützungsmöglichkeiten](.github/FUNDING.yml).

- **Fehlerbericht:** Melde Probleme über ein [Issue](https://github.com/Lennolium/swiftGuard/issues/new/choose).
- **Funktionswunsch:** Reiche einen [Funktionswunsch](https://github.com/Lennolium/swiftGuard/discussions/2) ein.
- **Dokumentation:** Verbessere die Dokumentation mit einer [Wiki-Seite](https://github.com/Lennolium/swiftGuard/wiki).
- **Community-Support:** Hilf anderen in [GitHub Discussions](https://github.com/Lennolium/swiftGuard/discussions).
- **Sicherheitsmeldung:** Melde kritische Sicherheitsprobleme vertraulich gemäß der [Sicherheitsrichtlinie](.github/SECURITY.md).
- **Pull Request:** Lies den [Beitragsleitfaden](.github/CONTRIBUTING.md), forke das Repository und reiche deine Änderungen als Pull Request ein.

&nbsp;

### Mitwirkende

Danke an alle, die Feedback geben, Funktionen beitragen und den Code sowie
das Projekt verbessern!

<a href="https://github.com/Lennolium/swiftGuard/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Lennolium/swiftguard" alt="Mitwirkende an swiftGuard">
</a>

&nbsp;

## Danksagung

swiftGuard wurde stark von [usbkill](https://github.com/hephaest0s/usbkill) von
Hephaestos und [BusKill](https://github.com/BusKill/buskill-app) von Michael
Altfield inspiriert. Ich danke beiden und allen weiteren Mitwirkenden von
usbkill und BusKill für ihre großartige Arbeit, Inspiration und ihr Feedback.
Ich glaube fest an die Grundsätze der Open-Source-Community, nach denen wir
unsere Arbeit teilen und gemeinsam verbessern.

Die [Danksagungen](ACKNOWLEDGEMENTS.md) enthalten Informationen zu
Drittanbieter-Software und deren Lizenzen.

&nbsp;

## Lizenz

swiftGuard steht unter der [GNU GPL-3.0-only](LICENSE) © Lennart Haack.

Der vollständige Lizenztext steht in [LICENSE](LICENSE), Drittanbieter-Lizenzen
in [ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md).
