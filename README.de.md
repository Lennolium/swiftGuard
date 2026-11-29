<div align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="src/swiftguard/resources/assets/branding/app-icon.svg">
    <source type="image/png" srcset="docs/branding/swiftguard-sheen-hd.png">
    <img src="src/swiftguard/resources/assets/branding/app-icon.svg" alt="" width="90" height="90" align="middle">
  </picture>
  &nbsp;&nbsp;&nbsp;
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/branding/banner-dark.svg">
    <img src="docs/branding/banner-light.svg" alt="swiftGuard" width="285" align="middle">
  </picture>
  <p>Überwachung physischer Veränderungen für macOS</p>
  <a href="https://github.com/Lennolium/swiftGuard/commits/main"><img src="https://img.shields.io/github/last-commit/Lennolium/swiftGuard?label=Last%20Updated&amp;style=flat-square&amp;color=orange" alt="Letzte Aktualisierung"></a>
  <a href="https://app.codacy.com/gh/Lennolium/swiftGuard/dashboard"><img src="https://app.codacy.com/project/badge/Grade/7e4271efc8894c9fab80e2f27f896a87" alt="Codacy-Codequalität"></a>
  <!-- build:version --><img src="https://img.shields.io/badge/Version-1.0.0-brightgreen?style=flat-square" alt="Source version 1.0.0"><!-- /build:version -->
  <br>
  <a href="INSTALL.md#before-installing"><img src="https://img.shields.io/badge/macOS-14%2B-236aa6?style=flat-square&amp;logo=apple" alt="macOS 14 und neuer; unterstützt ab macOS 26"></a>
  <!-- build:app-size --><a href="#project-status"><img src="https://img.shields.io/badge/App%20size-146.2%20MiB-yellow?style=flat-square" alt="App size: 146.2 MiB"></a><!-- /build:app-size -->
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-blueviolet?style=flat-square" alt="Lizenz GPL-3.0-only"></a>
</div>

<!-- README-I18N:START -->

<div align="center">
  <a href="./README.md">English</a> | <strong>Deutsch</strong>
</div>

<!-- README-I18N:END -->

# swiftGuard

swiftGuard überwacht USB-, Bluetooth-, WLAN- und Stromänderungen an deinem Mac.
Wähle vertrauenswürdige Geräte und Netzwerke und richte über die Menüleiste
einen Countdown, eine optionale E-Mail mit Webcam-Foto und eine lokale Reaktion
ein. Anders als bei reiner USB-Überwachung kannst du auch ein getrenntes Gerät
oder eine Netzwerkänderung als Signal nutzen.

Du möchtest verstehen, wie swiftGuard funktioniert, statt dich auf mein Wort
zu verlassen? Das [WHITEPAPER](WHITEPAPER.md) erklärt Architektur,
Bedrohungsmodell und Grenzen im Detail.

<div align="center">
  <a href="https://www.paypal.me/smogg"><img src="https://img.shields.io/badge/Donate-Paypal-blue?style=flat-square&amp;logo=paypal" alt="Mit PayPal spenden"></a>
  <a href="https://buymeacoffee.com/lennolium"><img src="https://img.shields.io/badge/Buy%20me%20a-Coffee-f5d132?style=flat-square&amp;logo=buymeacoffee" alt="Buy me a coffee"></a>
</div>

&nbsp;

## Inhalt

- [Funktionen](#funktionen)
- [Warum swiftGuard?](#warum-swiftguard)
- [Screenshots](#screenshots)
- [Installation](#installation)
- [Verwendung](#verwendung)
- [Datenschutz und Netzwerkzugriffe](#datenschutz-und-netzwerkzugriffe)
- [Entwicklung](#entwicklung)
- [Roadmap](#roadmap)
- [Projektstatus](#project-status)
- [Sicherheit und Codequalität](#sicherheit-und-codequalität)
- [Community](#community)
- [KI-Unterstützung](#ki-unterstützung)
- [Danksagung](#danksagung)
- [Lizenz](#lizenz)

&nbsp;

## Funktionen

- **Überwachung:** USB-, Bluetooth-, WLAN- und Stromänderungen kontinuierlich beobachten.
- **Freigaben:** Vertrauenswürdige Geräte und Netzwerke freigeben und Dead-Man-Switches einrichten.
- **Schutzreaktionen:** Countdown und eine Reaktion wie Herunterfahren oder Bildschirmsperre wählen, optional mit E-Mail-Benachrichtigung, Webcam-Foto und Dateischreddern.
- **Anpassbar:** Biometrische Authentifizierung, Tastenkürzel und Countdown-Töne konfigurieren.
- **Ressourcenschonend:** Auf geringen Ressourcenverbrauch für gute Leistung und Akkulaufzeit ausgelegt.
- **Unauffällig:** Läuft in der macOS-Menüleiste und hält Unterbrechungen gering.

&nbsp;

## Warum swiftGuard?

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
- **Ein entfernbares Anwesenheitssignal:** Ein vertrauenswürdiges USB-Gerät lässt sich als
  Dead-Man-Switch einrichten. Bei seiner Trennung kann swiftGuard einen
  Countdown starten und die gewählte Reaktion anfordern.
- **Verwaltete Umgebungen:** Die Überwachung kann bestehende physische
  Sicherheitsmaßnahmen ergänzen, auch auf einem Mac als Server. Sie ersetzt
  keine Zugriffskontrollen und stellt keine regulatorische Konformität her.

> **Tipp:** Befestige ein USB-Gerät mit einem Kabel an dir und richte es als
> Dead-Man-Switch ein. Wenn du ausgeraubt oder anderweitig von deinem Mac
> getrennt wirst, fordert swiftGuard die konfigurierte Reaktion an.

&nbsp;

## Screenshots

Die Menüleistenoberfläche bündelt Gerätefreigaben, Ereignisse,
Sensoreinstellungen und Reaktionen.

![swiftGuard-Hauptfenster und Gerätefreigaben mit Beispielgeräten](docs/screenshots/device-overview.png)

*Beispieloberfläche mit synthetischen Geräten; keine Live-Überwachung.*

![Reaktionseinstellungen mit Countdown und Benachrichtigungen](docs/screenshots/response-options.png)

&nbsp;

## Installation

**Geführte Installation:** Speichere [`install.sh`](install.sh) im Downloads-Ordner,
prüfe das Skript und führe `bash ~/Downloads/install.sh` im Terminal ohne `sudo`
aus. Es wählt das passende Paket, prüft den Download und führt dich durch die
Installation. Voraussetzungen und die Prüfung des Signierschlüssels stehen in
der [Skriptanleitung](INSTALL.md#guided-download-script).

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

   Der Schlüsseldateiname ist ein Beispiel. Prüfe, ob die Signatur zum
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
   [Anleitung zum sicheren Öffnen](INSTALL.md#macos-security-warnings); umgehe
   keine Warnungen über Malware, widerrufene, beschädigte oder veränderte Dateien.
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
   Identitäten frei. Ein vertrauenswürdiges USB-Gerät kannst du auch als
   Dead-Man-Switch einrichten.
2. **Sensoren:** Wähle aus, welche USB-, Bluetooth-, WLAN- und Stromänderungen
   überwacht werden sollen.
3. **Reaktionen:** Stelle einen Countdown ein und wähle eine lokale Reaktion.
   E-Mail und Webcam-Foto sind optional.
4. **Schutz aktivieren:** Prüfe deine Auswahl vor der Aktivierung. Wenn ein
   Vorfall beginnt, kannst du den Countdown mit der eingestellten
   Authentifizierungsmethode entschärfen. Das Pausieren des Schutzes beendet
   keinen bereits laufenden Countdown.
5. **Ereignisse:** Sieh erkannte Änderungen und gemeldete Ergebnisse von
   Reaktionen ein.

Helper-gestützte Reaktionen benötigen den Helper; eine konfigurierte Aktion
ist kein Nachweis ihrer erfolgreichen Ausführung. Einstellungen und Freigaben
werden verschlüsselt und authentifiziert gespeichert; der Ereignisverlauf
wird separat gespeichert und ist weder verschlüsselt noch manipulationssicher.
Details stehen in der [Laufzeitreferenz](docs/reference/RUNTIME-REFERENCE.md).

&nbsp;

## Datenschutz und Netzwerkzugriffe

Automatische Update-Prüfungen sind **standardmäßig ausgeschaltet** und lassen
sich in den Einstellungen aktivieren. Auch **Jetzt prüfen** kontaktiert
GitHub. Jede Prüfung sendet eine HTTPS-Anfrage an die GitHub-Release-API;
GitHub erhält deine IP-Adresse und einen festen `User-Agent`-Header im
Browserformat, aber nicht deine installierte App-Version, Einstellungen oder
Gerätedaten. Wenn aktiviert, erfolgen Prüfungen beim Start und ungefähr
wöchentlich während des Betriebs. Updates werden nicht automatisch
heruntergeladen oder installiert. Gespeicherte Einstellungen bleiben erhalten.

**WLAN:** macOS verlangt die Berechtigung für Ortungsdienste, um den
WLAN-Namen (SSID) zu lesen. swiftGuard fordert keine Koordinaten an und sendet
keinen geografischen Standort. Ohne die Berechtigung ist die WLAN-Überwachung
unvollständig.

**E-Mail und Kamera:** E-Mails sind optional und verwenden den von dir
eingerichteten SMTP-Server. Wenn du auch ein Webcam-Foto aktivierst, kann es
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
Dateien. Der Build installiert die App nicht.

&nbsp;

## Roadmap

| Jetzt | Als Nächstes | Langfristige Ziele |
| --- | --- | --- |
| Paketinstallationen und Berechtigungen beim ersten Start auf unterstützten Macs prüfen | Übersetzungen und Barrierefreiheit verbessern | Unabhängige Sicherheitsprüfung |
| Regressionstests erweitern und gemeldete Fehler untersuchen | Installations- und Upgrade-Anleitung anhand von Feedback verbessern | Apple Developer ID-Signierung und Notarisierung |

Dies sind Arbeitsbereiche und Überlegungen, kein verbindlicher Zeitplan oder
Funktionsversprechen. Ideen können in
[GitHub Discussions](https://github.com/Lennolium/swiftGuard/discussions)
besprochen werden.

&nbsp;

<a id="project-status"></a>
## Projektstatus

Das Projekt wurde bisher keiner unabhängigen Sicherheitsprüfung unterzogen.
Funktionswünsche und Verbesserungen können in
[GitHub Discussions](https://github.com/Lennolium/swiftGuard/discussions)
besprochen werden.

Das Größen-Badge zeigt die unkomprimierte Größe der zuletzt erfolgreich
erstellten Apple-Silicon-`.app`, nicht die Größe des Repositorys oder des
Installer-Downloads. Der Build aktualisiert Größen- und Versions-Badge nach der
Prüfung; die Größe variiert je nach Build und Architektur.

&nbsp;

## Sicherheit und Codequalität

Das [WHITEPAPER](WHITEPAPER.md) beschreibt Bedrohungsmodell und
Designgrenzen. Release-Builds führen isolierte Python- und Rust-Tests mit
Coverage aus, formatieren Python mit Ruff und melden Befunde von
Ruff-Sicherheitsregeln, Pysa, PMD CPD und Trivy.
Separate Entwicklungsprüfungen umfassen Ruff-Linting, mypy-Typprüfung sowie Rusts
`cargo fmt` und Clippy. Die [Entwicklungsreferenz](docs/reference/DEVELOPMENT-REFERENCE.md#checks-and-previews)
und die [Helper-README](src/swiftguardhelper/README.md) enthalten die Befehle.
Automatisierte Prüfungen ersetzen keine unabhängige Sicherheitsprüfung.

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

### Mitwirkende

Danke an alle, die Feedback geben, Funktionen beitragen und den Code sowie
das Projekt verbessern!

<a href="https://github.com/Lennolium/swiftGuard/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Lennolium/swiftguard" alt="Mitwirkende an swiftGuard">
</a>

&nbsp;

## KI-Unterstützung

KI-Werkzeuge wurden bei der Entwicklung vereinzelt als Unterstützung beim
Schreiben und Prüfen von Code und Dokumentation eingesetzt. Jede Codezeile
wurde überprüft, insbesondere im Hinblick auf sicherheitskritisches Verhalten,
Fehlerbehandlung und die Konventionen des Projekts.

Der Quellcode kann von allen eingesehen, diskutiert und verbessert werden.
Das [Whitepaper](WHITEPAPER.md) und die technischen Referenzen erklären Aufbau
und Grenzen für alle, die sich näher mit der Implementierung befassen möchten.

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
