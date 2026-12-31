# StudioPortal – Aufbau und Bestandteile

Die App zeigt diese Anleitung unter *Einstellungen → Übersicht*. Auf der Kommandozeile gibt
`studioportal info` sie aus. Alle Rechnerrollen, Pfade und Hardwareprofile sind Beispiele.

---

## 1. Was StudioPortal macht

Die macOS-App, die Kommandozeile und der MCP-Server senden Aufträge an einen Linux-GPU-Server.
Die Tabelle zeigt die Kartenverteilung im Beispielprofil. MI50 bezeichnet das unterstützte ROCm-Ziel
`gfx906`. Für eine einzelne CUDA-Karte siehe [Einrichtung](LIESMICH-ZUERST.md).

| Funktion | Modell / Programm | Karten | Ergebnis |
|---|---|---|---|
| Bilder (Text → Bild, Bearbeiten mit Referenzen) | MiniMax H3 Image (GGUF Q8) mit Qwen3-VL-32B als Textkodierer, eigener sd.cpp-Build | 3 | PNG im Bilder-Ordner |
| Musik | MiniMax Music 3 (`minimaxmusic.cpp`, `mm-synth`) | 1 | MP3/WAV im Musik-Ordner |
| Sprache (TTS & Voice Cloning) | Fish Audio Drama 3 V2 (GGUF Q4_K Experten / FP32 Router / Q8 Backbone) + Qwen3-TTS 1.7B Q8 (`0xShug0/audio.cpp`, HIP `gfx906`) | 1 | WAV im Sprach-Ordner + Live-Stream |
| Telefon-Test (Akquise-Simulator) | 2+1 Split: Qwen3.8 Flash (Strata 2-Karten) + Drama 3 / Qwen3-TTS (1 Karte) + Nemotron 3.5 ASR & Smart Turn v3.2 (CPU) | 2 + 1 | Live-Gespräch (AEC + Soft Barge-In) + Aufzeichnung |
| Video mit Ton | MiniMax H3 Video Turbo4 (GGUF Q6_K) + Audio-VAE | 2 (auf Wunsch 3) | MP4 im Video-Ordner |
| 3D aus 1–4 Ansichten | Hunyuan3D-2mv (Form) + eigene Farbprojektion | 1 + 3 | .blend im 3D-Ordner |
| Figur aus einem Bild | Hunyuan3D-Omni mit Skelett-Vorgabe (A-Pose) | 1 | .glb im 3D-Ordner |
| Blender-Sitzung | Blender 5.3 headless, bleibt zwischen Aufrufen offen | keine (CPU + Intel-Grafik) | Szene, Ansichten, Prüfungen |
| Blender-Render | Cycles auf den MI50 | 1–3 | PNG / MP4 |
| Modell-Import | Sketchfab, Poly Haven, Printables, Blendkit, Dateien → .blend (lokal, Blender auf dem Mac) | – | .blend |

---

## 2. Überblick

```
 Mac (App, CLI, MCP) ── SSH / JSONL ── GPU-Server (Worker und Broker)
        │                                     │
        └── SSH / rsync ── Zentrale           ├─ Bild, Video, Musik, Sprache
                               │              ├─ Strata
 iOS-App ─── Tailscale ─── Gateway            └─ 3D und Blender
```

Jeder Auftrag ist **eine** SSH-Verbindung: Die App schickt eine JSON-Zeile, der Worker antwortet mit JSON-Zeilen
(`status`, `waiting`, `progress`, Dateien als `begin`/`data`/`filedone`, `result`, `error`). Schließt die App die
Verbindung, bricht der Worker ab und gibt die Karten frei.

---

## 3. Die Teile im Einzelnen

### 3.1 Macs und Ablage
- **Mac** mit App, CLI und MCP. Standardordner sind `~/Pictures/H3 Studio/Bilder`, `~/Music/StudioPortal`,
  `~/Movies/StudioPortal` und `~/Downloads/3D-Modelle`.
- **Optionale Zentrale** unter `ZENTRALE-IP`. Der Sync-Dienst (`server/base/base_hub.py` als `~/.local/bin/studioportal`)
  verwaltet `/srv/studioportal/{media,chats,uploads,trash,sync,state,gateway}`. Die Macs synchronisieren Medien und
  Standard-Chats per SSH und rsync. Externe Chats bleiben lokal. Gelöschtes wandert in den Papierkorb.
- Das Gateway (`server/base/gateway.py`, Port 8791) nimmt Anfragen aus dem Tailnet an. Für Wake-on-LAN und
  Herunterfahren nach Leerlauf die lokalen Skripte und Schlüssel gemäß `server/base/` konfigurieren.
- Blender-Ansichten (`blender_look`) landen in `~/Library/Application Support/StudioPortal/Blender-Ansichten`
  (nur die letzten 60) und zusätzlich mit sprechendem Namen in `~/Pictures/H3 Studio/Bilder/Blender-Ansichten/<Tag>/`.

### 3.2 Die App (`src/*.swift`)
- SwiftUI-App, Bundle-ID `local.beispiel.studioportal`, installiert in `~/Applications/StudioPortal.app` auf jedem Mac.
- Bauen: `./build.sh` (Xcode Command Line Tools, Node ≥ 18; Node wird für die Import-Skripte eingebettet).
  Signiert wird mit dem „Apple Development“-Zertifikat dieses Macs (sonst ad-hoc): so behält macOS die Ordner-Freigaben
  (Downloads, SSD) über Updates hinweg; ad-hoc fragt nach jedem Build neu, und bis zur Antwort hängt der Ordnerzugriff.
- **CLI**: `~/.local/bin/studioportal` → die App-Binärdatei. `studioportal help` listet alles.
- **MCP**: `studioportal mcp` (stdio). Werkzeuge u. a. `guide`, `create_image`, `create_music`, `create_speech`, `speech`, `phone`, `create_video`,
  `image_to_3d`, `figure_3d`, `compare_images`, `blender_*`, `sync_files`, `get_job`, `status`, `list_library`, `llm_chat`, `llm`. Lange Aufträge mit `wait=false`.
- **Agenten können alles, was die App kann**: jeder Regler der App ist auch ein Parameter
  (Bild: `speed_lora`, `rng`, `flash_attention`, `vae_tiling`, `extra`; Musik: `preset`, `steps`, `lm_cfg`, `dit_cfg`,
  `top_k`, `sound_seed`), und `like=<frühere Datei>` (+ `new_seed`) entspricht „Übernehmen“/„Variieren“.
  **`guide topic=bild|musik|video|3d|figur|blender|vergleich`** (CLI `studioportal guide …`, `Guide.swift`) gibt das
  Bedienwissen der App aus: Ablauf, Prompt-/Songtext-Vorlage, alle Voreinstellungen mit ihren Werten, jeder Regler mit
  „was er tut / was am besten ist“ und die Tipps – erzeugt aus denselben Daten wie die ⓘ-Erklärungen, damit App und
  Agenten nie auseinanderlaufen. Die Werkzeugbeschreibungen und die Anleitung sagen „vorher guide lesen“.
- Wichtige Dateien: `Agent.swift` (CLI + MCP + Anleitung für Agenten), `BlenderVideo.swift` (Video, Blender-Fernsteuerung),
  `FigureRemote.swift` (Omni-Figuren), `H3Backend.swift` (SSH-Verbindung, `runWorker`), `Sync.swift`, `ModelManager.swift`
  (Ordner, Import), `SettingsView.swift`, `Presets.swift` (Voreinstellungs-Kacheln, ⓘ-Erklärungen, Vorher/Jetzt-Diagramm),
  `ImagePresets.swift`/`MusicPresets.swift`/`VideoPresets.swift` (Werte und Texte je Funktion), `BlenderTabView.swift`.
- **Bild, Musik und Video im gleichen Aufbau** (seit 17.11., Vorbild Mobbin: Artlist, OpenAI, Krea, Leonardo;
  `Composer.swift`):
  - In der Mitte steht das Ergebnis (Bild, Song mit Beschreibung/Text oder Video-Player).
  - Unten liegt die **Eingabe**: Prompt, bei Musik zusätzlich der einklappbare Songtext, bei „Bearbeiten“ die
    Referenzbilder. Darunter **Pillen**, die ihre Optionen als Popover öffnen (Voreinstellung, Format/Länge, Anzahl,
    Seed, „Mehr“), und der Startknopf (⌘↩).
  - Rechts steht der **Verlauf** als Feed mit Bild bzw. Poster, Prompt und Info-Chips (Format/MP, Voreinstellung,
    Seed, Dauer, Herkunft). Knöpfe: **Übernehmen** (Prompt und Einstellungen in die Eingabe) und **Variieren**
    (gleiche Einstellungen, neuer Seed, startet sofort).
  - Die Videos speichern dafür auch Schritte und Format in der Begleitdatei.
  - **Oben steht nur etwas, wenn man es auswählt** (seit 17.11. abends): Beim Öffnen und nach „×“/Esc zeigt die Mitte
    eine Start-Ansicht für etwas Neues (drei Schritte, bei Musik Beispiele aus den offiziellen Vorlagen, bei Bild der
    Prompt-Aufbau, bei Video ein Beispiel-Prompt). Ein Klick auf eine Karte rechts öffnet sie, ein zweiter schließt sie.
    Ein neu fertiges Ergebnis wird automatisch geöffnet.
  - Musik: „Mit Gesang / Ohne Gesang“ statt Songtext-Feld + „Instrumental“-Link; „Aufbau einfügen“ setzt die
    Abschnittsmarken. Ohne Gesang hängt die App „No vocals. Purely instrumental.“ erst beim Senden an.
  - Bild: „Zum Vergleich hinzufügen“ (Kartenmenü) sammelt 2–8 Bilder, „Erstellen“ macht dieselbe beschriftete Leiste
    wie `compare_images` und öffnet sie.
- **Musik-Cover** (`MusicCover.swift`), statt überall dasselbe lila Bild: Farbe = Beschreibung (alle Varianten und
  Vollversionen einer Beschreibung haben dieselbe Farbe), Balkenmuster = Melodie-Seed (Vorschau und ihre Vollversion
  sehen gleich aus, Varianten unterscheiden sich), Symbol = mit/ohne Gesang, Etikett = Vorschau/Voll. Titel aus der
  Beschreibung („Indie pop · bedroom pop · 104 BPM“).
- **Flüssiger Wechsel**: Die Bibliothek behält ihre Liste (`LibraryStore`) und lädt nur neu, wenn etwas erstellt,
  synchronisiert oder gelöscht wurde. Vorschaubilder werden abseits des Hauptthreads dekodiert (`AsyncThumbnail`),
  Songlängen gemerkt (vorher wurde bei jedem Öffnen der Musikseite jede Audiodatei geöffnet).
- **3D-Vorschaubilder**: Fehlt einem Modell (.blend oder .glb) die Vorschau, rendert die App sie einmal mit dem
  Blender auf dem Mac (Workbench, 512 px, ~3 s, keine gpu-Rechenzeit; `convert.py --thumbnail-only`), eins nach
  dem anderen mit niedriger Priorität; Fehlschläge werden gemerkt (`preview-failed`). Die Bibliothek zeigt jetzt
  auch .glb-Figuren.
- Bibliothek: Kacheln als feste Quadrate mit Bild-Overlay. Vorher ließ ein `scaledToFill`-Bild das Raster in
  schmalen Fenstern unter die Seitenleiste rutschen. Die Kopfzeile ist jetzt flexibel.
- Jede Funktion hat **Voreinstellungen** (getestete Werte zum Anklicken) und ein **ⓘ** mit Erklärung jedes Reglers.
  Was für die MI50 optimiert wurde (Punkte + gemessene Vorher/Jetzt-Werte), steht **nur** in Einstellungen → Übersicht
  bei der jeweiligen Funktion, nicht in den Werkzeugen.
  Tab **Blender**: zeigt jede Sitzung (auch die der Agenten) live – laufender Aufruf, Speicher, Autosave, letzte Aufrufe,
  Objekte – und holt auf Wunsch eine Vorschau; Rechtsklick auf ein Mesh → „Automatisch riggen“ (UniRig, 3.13).
- **Rechner**-Seite: je Karte Temperatur, Last, Speicher und **wer sie nutzt** („Du (diese App)“, „Agent auf dem Mac“,
  bei fremden Programmen Name + Linux-Benutzer, z. B. „Blender · gpu“), die Warteschlange mit Herkunft und alle
  laufenden **Blender-Sitzungen** (wem sie gehören, ob sie gerade arbeiten, Arbeitsspeicher, Objekte). Die Seitenleiste
  zeigt dasselbe kurz. Agenten bekommen es über `status` (`foreign_by`, `blender_sessions`).
- **Bibliothek** lädt Bilder/Musik/Video sofort und die 3D-Modelle danach (deren Ordner liegt auf dem Mac in
  Downloads, wo macOS den ersten Zugriff bis zur Freigabe anhalten kann).

### 3.3 Verbindung: Tailscale und SSH
- Im Beispiel verbindet Tailscale die Clients mit dem GPU-Server (`GPU-SERVER-IP`). Im LAN kann die App auch `GPU-SERVER-LAN-IP` nutzen.
- Jeder Mac hat einen eigenen Schlüssel `~/.ssh/3d-modelle-gpu`. Auf dem GPU-Server ist er mit `from="<Tailscale-IP>",restrict,command="…/worker.py"`
  eingetragen: Der Schlüssel kann **nur** den Worker starten, nichts anderes.
- Neue Worker-Version einspielen: `python3 setup_gpu.py --files-only` (legt `~/.local/share/3d-modelle-app/<version>/`
  an und stellt alle StudioPortal-Schlüssel auf die neue Version um; alte Versionsordner bleiben liegen).
- Für die Installation ist ein separater SSH-Zugang erforderlich. Im Beispiel heißt sein Alias `gpu-ts`
  und seine Konfiguration liegt in `~/.ssh/gpu-admin-config`.

### 3.4 GPU-Server – Beispielkonfiguration
| Teil | Aufgabe |
|---|---|
| CPU | Rechenintensive Hilfsschritte mit `nice 15` und bis zu sechs Threads |
| RAM und SSD | Modelle laden und Ergebnisse bis zur Übertragung auf den Mac vorhalten |
| Optionale integrierte Grafik | Blender-Vorschau ohne Belegung der Rechenkarten |
| ROCm-GPUs | Das mitgelieferte Profil ist für gfx906 mit 32 GB pro Karte ausgelegt. |

### 3.5 Die MI50 – Einzelkarte und Zusammenspiel
- Das ROCm-Beispiel nutzt drei GPUs. Die genaue Zuordnung von Indizes und Sensoren vor dem Start prüfen.
  Bei ungleicher Kühlung erhält die wärmere Karte einen kleineren Anteil am Videomodell (`HOT_CARD`).
- **Schutz**: Karten nur unter **92 °C** vergeben, Musik und Video erst unter **65 °C** starten.
- **Anbindung**: Ohne direkte GPU-Verbindung laufen Transfers über PCIe.
  Deshalb verteilt StudioPortal Arbeit lieber **parallel auf unabhängige Teile** statt ein Modell eng über Karten zu koppeln:
  - Bild: ein Prozess über 3 Karten (Modellteile verteilt, VAE-Tiling).
  - 3D: Form auf 1 Karte, Oberfläche (Decoding in Blöcken) auf 3 Karten parallel.
  - Video: 2 Karten, Modell aufgeteilt (heiße Karte kleinerer Anteil), die dritte bleibt für andere frei.
  - Blender-Render: 2 Cycles-Prozesse je Karte, jeder rendert eigene Bilder/Kameras.
  - Musik, Omni-Figur: je 1 Karte.
- **ROCm**: eigener Build für gfx906 in `~/.local/opt/rocm-gfx906-7.14` (offiziell nicht mehr unterstützt).

### 3.6 GPU-Server – Linux
- Linux mit ROCm und systemd. Kühlung und Leistungsgrenzen werden außerhalb der App konfiguriert.
- Sperrdateien in `gpu_broker.py` mit den anderen Programmen abstimmen. Der Broker darf fremde Jobs nicht unterbrechen.

### 3.7 Worker und Karten-Broker (`src/gpu_worker.py`, `src/gpu_broker.py`)
- Liegen versioniert in `~/.local/share/3d-modelle-app/<version>/` (Version = Hash der Dateien).
- **Broker**: vergibt einzelne Karten streng in Startreihenfolge; startet bei Bedarf, beendet sich nach 5 min Leerlauf.
  Regeln: fremde Prozesse werden **nie** angefasst; taucht ein fremder Prozess (z. B. Blender-Render) auf einer Karte auf,
  wird nur unser Prozess dort gestoppt und später automatisch neu gestartet. Hotspot ≥ 92 °C oder unlesbarer Sensor
  stoppt unseren Prozess. Musik hält zusätzlich die paiton-Sperre.
- **Wer nutzt was**: Der Broker liest für fremde Prozesse auf einer Karte Programmname und Benutzer aus `/proc`
  (`foreign_by`, z. B. „Blender · gpu“, „ComfyUI · paiton“); der Worker meldet laufende Blender-Sitzungen
  (`sessions`: Name, RAM, aktueller Befehl, letzter Aufruf, Objekte). Beides kommt mit `operation: machine`.
- **Worker**: prüft jede Anfrage (Größen, Pfade, erlaubte Werte), legt Aufträge in eigenen Ordnern an, schickt
  Ergebnisse zurück und räumt auf.
- **Verbindungsabbruch / Abbrechen**: Schließt die App die Verbindung ohne Absicht (Tailscale-Hänger), stoppt der
  Worker den Auftrag. Ausnahme Blender-Render: Er trägt einen Abholschein (`ticket`), rendert weiter und legt das
  Ergebnis in `blender/<sitzung>/abholung/<ticket>/` ab (12 h); die App holt es mit `abholen` und meldet `abgeholt`.
  Echtes Abbrechen schickt ausdrücklich `abbrechen` über stdin und stoppt auch einen abgekoppelten Render.
  Lange Aufträge halten die SSH-Verbindung bis ~6 min Funkstille (sonst 90 s).
- **Fehlerprotokolle**: Figur-Aufträge schreiben `figur/jobs/<auftrag>/omni.log` (bleibt bei Fehlern 2 Tage).

### 3.8 Modelle und Programme auf dem GPU-Server
| Zweck | Ort |
|---|---|
| H3 Image | `~/h3-image/models/`, Ostris-VAE unter `~/.local/share/3d-modelle-app/h3-assets/vae/`, Programm bevorzugt `~/.local/share/3d-modelle-app/sdcpp-upstream/build-hip/bin/sd-cli` (Fallback `~/sdcpp-h3image/…/sd-cli`) |
| H3 Video | `~/sdcpp-mi50/models/` (Turbo4 Q6_K), nicht-destilliertes Q8_0 + unquantisierte FP16-Video-VAE unter `~/.local/share/3d-modelle-app/h3-assets/`, Audio-VAE in `~/.local/share/paiton/minimax-h3/` |
| Musik | `~/minimaxmusic.cpp` (`build-hip906/mm-synth`), Ausgaben `~/music3/output/studioportal` |
| Hunyuan3D-2mv | `~/hunyuan3d-2mv` (eigene venv, Torch 2.11 + ROCm 7.1 aus `~/music3/.venv`) |
| Figuren | `~/.local/share/3d-modelle-app/figur/`: `omni/` (Code), `hf/` (Gewichte: Omni, DINOv2, UniRig), `omni-venv` (nutzt Torch der 2mv-venv nur lesend), `unirig/` + `unirig-venv` (CPU) |
| Python-Zusatz für Blender | `~/.local/share/3d-modelle-app/pylib/py313` (scipy, libigl, robust_laplacian) |
| Blender | 5.3-Build unter `~/blender-r9700/…`, für StudioPortal verlinkt als `~/.local/share/3d-modelle-app/bin/studioportal-blender`; Render über `~/blender-mi50` |

### 3.9 Blender-Sitzung (`src/blender_session.py`, `src/studio_figur.py`, `src/studio_helfer.py`)
- **Was es tut**: eine dauernd offene Blender-5.3-Sitzung ohne Bildschirm, die Agenten (und die App) Schritt für
  Schritt bedienen: Python ausführen, ansehen, prüfen, rendern. Eine Sitzung je Mac (`mac-mobil`, `mac-desktop`), Ordner
  `~/.local/share/3d-modelle-app/blender/<name>/`.
- **Weg**: Agent/App → `studioportal` (MCP/CLI) → SSH → Worker → Unix-Socket → Blender 5.3 (CPU + **Intel-Grafik**)
  → Render: Cycles (HIP) auf den **MI50**
- **Normal**: Blender läuft mit Fenster an einem Rechner; ein Skript wird einmal ausgeführt und Blender beendet sich.
  Headless greift Blender 5.3 über Vulkan automatisch die erste GPU.
- **Auf der MI50 angepasst**:
  - Die Sitzung zeichnet über OpenGL auf der Intel-iGPU (`--gpu-backend opengl`, Intel-Vulkan-Treiber erzwungen) –
    sonst belegt jeder Blender-Prozess ~1,2 GB auf MI50 Karte 0 und blockiert den Karten-Broker.
  - Endgültige Renders laufen als eigene Prozesse mit Cycles/HIP (`~/blender-mi50`) über den Broker: **zwei Blender je
    Karte**, jede Kamera/Bildfolge parallel; bei Verbindungsabbruch rendert der GPU-Server weiter (Abholschein).
  - Speicherwächter (Standardgrenze 40 GB): stoppt die Sitzung mit Grund (`absturz.json`) um ein Einfrieren des Servers zu verhindern.
  - Automatisches Speichern nach jedem Aufruf (sobald 1,5 s Ruhe ist), damit ein Absturz höchstens einen Aufruf kostet.
  - `status.json`/`laeuft.json`: die App sieht ohne zu warten, was gerade läuft (Tab **Blender**).
  - **Kein Auftrag geht verloren**: Jeder Sitzungsaufruf (python, look, check, scene, tools, snapshot …) trägt wie der
    Render einen Abholschein. Reißt die SSH-Verbindung ab, wartet der Worker weiter auf die Sitzung, legt die Antwort
    (mit Bild) in `abholung/<ticket>/` ab und die App holt sie automatisch (bis 10 min Versuche, 12 h liegen lassen;
    Agenten: `blender_session action=abholen ticket=…`). Lange Aufrufe melden alle 60 s „Blender arbeitet noch“.
  - **Hängende Vorschau**: Läuft `look` länger als 240 s, beendet der Worker genau diesen Sitzungsprozess (Prüfung über
    `/proc/<pid>/cmdline`), schreibt den Grund in `absturz.json` und meldet ihn; der nächste Aufruf startet neu. Vor jedem
    `look` mit ungespeicherten Änderungen wird zuerst gespeichert, damit dabei nichts verloren geht. **Echter Test 17.11.**
  (`render_pre`-Handler, der 400 s schläft): nach 245 s beendet, Meldung an den Aufrufer, nächster Aufruf mit Grund im
  `hinweis` und allen Objekten bis vor der Vorschau.
  - **Echter Verbindungsabbruch** (SSH nach 10 s hart getrennt, Aufruf mit 45 s Rechenzeit): Die App verbindet sich
    selbst neu und holt das Ergebnis ab, insgesamt 47 s.
  - **Neustart ohne Gedächtnisverlust**: Funktionen, Klassen und Imports aus erfolgreichen `blender_python`-Aufrufen
    (`sitzung_defs.json`, je Name die neueste Fassung) und einfache Variablen (Zahlen, Text, Listen, Dicts, Vektoren,
    Matrizen, Blender-Objekte/Pose-Knochen per Name; `sitzung_variablen.json`, beim Speichern geschrieben) werden nach
    einem Neustart automatisch wiederhergestellt; der `hinweis` nennt, was zurück ist und was nicht ging. `reset` löscht beides.
  - **Neustartgrund**: Beim regulären Ende schreibt die Sitzung `ende.json` (quit, 30 min Leerlauf, Stoppsignal). Der
    `hinweis` nach dem Neustart nennt den echten Grund. Fehlt die Datei und gibt es keinen Absturzbericht, steht dort
    „von außen beendet (z. B. Neustart vom GPU-Server oder kill)“.
- **Werkzeuge**: `python` (mit `LOG`-Zeilen, `persist`, `script` = Datei auf dem Mac oder `gpu:~/…`; dauert ein
  Aufruf > 50 s, kommt eine `job_id` → `get_job wait=45`), `scene` (warnt bei Objekten > 10 m), `look` (Raster,
  Fokus, Einfärben, Vorlage daneben, Zoom/Ausschnitt; meldet `im_bild`, warnt bei „nur im Viewport ausgeblendet“ und bei
  identischem Bild; Kopie in `Bilder/Blender-Ansichten/<Tag>/`), `check` (lose Teile zählen/löschen, Löcher, Dicke,
  Schichten, Boden, Kontakt, **Ausreißer-Punkte**), `snapshot`/`restore`, `tools` (`werkzeuge.py` + ganze
  Skriptdateien als `werkzeuge/<name>.py`, bei jedem Start geladen), `open`/`save`, `render`, `status` (sofort).
- **Bausteine**: `helfer.*` (kamera, punkte, glaetten, **groesse_pruefen**, remesh mit Größenprüfung, dezimieren) und
  `figur.*` (mensch/MPFB, porzellan, studio_licht, scan_aufraeumen, abgleichen, gewichte_uebertragen, arm_ik/bein_ik,
  objekt_in_hand, hand_greifen, **handy_griff**, anhaengen, aufstellen, kleid_anlegen, kleid_simulieren,
  **schnell_posieren**, **bvh_laden**, auto_rig). Python-Pakete: numpy, scipy,
  igl, robust_laplacian (`pylib/py313`).
- Neu nach Agenten-Rückmeldung (17.11.):
  - `gewichte_uebertragen(…, modus='naechster')`: Gewichte direkt vom nächsten Hautpunkt (baryzentrisch, ohne
    Auffüllen) – ruhig auf dichten Netzen; Standard in `kleid_anlegen` (das robuste Auffüllen ließ Kleider reißen).
    Gewichte werden gebündelt geschrieben (1,2 Mio. Punkte in 6,6 s).
  - `handy_griff(rig, 'R')`: Handy hochkant – Rücken auf der Handfläche, vier Finger um die ferne Kante, Daumen an der
    nahen Kante (Vorlage: Skript `griff_pose.py` des Agenten); Abstandsfeld eines abgerundeten Quaders, Daumen per
    Rastersuche. Test: 28 s, kleinster Abstand Hand↔Handy 0,8 mm.
  - `schnell_posieren(True/False)`: nimmt schwere, geriggte Meshes aus der Auswertung und zeigt einen leichten
    Stellvertreter (~60 000 Punkte, gleiche Gewichte) – Test 1,2 Mio. Punkte mit Corrective Smooth: 10 Knochenänderungen
    2,5 s → 0,03 s. Zustand steht in der Szene und übersteht Neustarts.
  - `bvh_laden(datei, rig)`: BVH (CMU u. a.) oder Mixamo-FBX → MPFB-Skelett. Namen werden zugeordnet (Mixamo/BVH-Standard,
    eigene per `zuordnung`). Gliedmaßen folgen der Knochenrichtung der Quelle (Schwenk Ruhe-Richtung Quelle → Ziel;
    ein T-Pose-Bild der Quelle ergibt also eine T-Pose). Rumpfknochen (root, spine, neck, head) bekommen **keinen**
    Schwenk: Der Hüftknochen aus dem BVH-Import zeigt je nach Proportionen nach unten, und der Schwenk hatte das Becken
    um 180° gedreht (Codex-Test: Kopf 55 cm unter der Hüfte). Schwenks über 100° werden verworfen (`ohne_ausrichtung`).
    Knochen mit verworfenem Schwenk (z. B. CMU-Hände, Länge 0) übernehmen die Korrektur des Elternknochens
    (`ausrichtung_vom_elternknochen`). Außerdem werden die Blickrichtung angeglichen und die Hüftbewegung auf die
    Beinlänge skaliert. **Hüfthöhe** über den Knöcheln des Clips (nicht der Ruhepose – beim CMU-BVH hängt das Ruhe-Skelett
    unter einer Wurzel im Ursprung, die Figur schwebte sonst ~1 m hoch); waagerecht startet die Figur an ihrem Platz.
    **Bodenkontakt**: Eine Gerade durch die tiefsten Punkte des Clips gleicht unterschiedliche Bein-Proportionen und
    schiefe Mocap-Böden aus. Die Schlüssel gehen direkt in die F-Kurven. Die Antwort enthält `pruefung`:
    `kopf_ueber_huefte_cm`, `boden_abstand_cm`, `boden_korrigiert_cm`, `boden_neigung_ausgeglichen_cm`, `weg_m`.
    Test 17.11. mit CMU 02_01 (Gehen, 344 Bilder @120 fps): 3,15 m geradeaus in Blickrichtung (0,6° Abweichung),
    Hüfte 0,89–0,90 m, Knöchel im Standbein 7 cm, Boden −6,4 cm und Neigung 5,3 cm ausgeglichen, Hände natürlich.
- Rezept für Figuren: **A-Pose → aufräumen → riggen/Gewichte → Kleidung anlegen → posieren → Material/Licht**, nach jedem
  Schritt `check` + `look`, vor riskanten Schritten `snapshot`.
- **Vergleichsleiste** (`compare_images` / `studioportal vergleich`, `src/Compare.swift`, läuft auf dem Mac):
  - 2–8 Bilder nebeneinander. Über jedem stehen Titel und Fakten aus der Begleitdatei (Kamera, Auflösung, Samples,
    Quelldatei, Dauer).
  - `regions` erzeugt gleiche Detailausschnitte aus allen Bildern in voller Auflösung als weitere Zeilen und markiert
    sie gelb im ganzen Bild.
  - Ablage: `Bilder/Vergleiche/<Tag>/`.
  - Damit die Fakten da sind, liefert `render` jetzt Kamera, Auflösung, Samples und Quelldatei an die Begleit-JSON.
- **Gemessen**: Vorschau belegt 0 GB auf den MI50 (vorher 1,2 GB je Prozess); Render nach hartem SSH-Abbruch wurde nach
  weiteren 468 s abgeholt.

### 3.10 Bilder
- **Was es tut**: Text → Bild (1–16 MP, bis 4 Bilder) und Bearbeiten mit bis zu 16 Referenzbildern.
- **Weg**: App/Agent → SSH → Worker → Broker (alle 3 Karten) → **sd-cli** (stable-diffusion.cpp, eigener
  gfx906-Build) → MiniMax H3 Image Q8 → PNG zurück zum Mac → `~/Pictures/H3 Studio/Bilder`
- **Normal**: MiniMax H3 Image läuft in ComfyUI/PyTorch auf einer großen NVIDIA-Karte (CUDA) mit 6 Schritten, CFG 1.
- **Auf der MI50 angepasst**:
  - Statt PyTorch läuft **stable-diffusion.cpp** (ggml), mit HIP für gfx906 gebaut (`~/sdcpp-h3image`, Compiler und
    Bibliotheken aus dem eigenen ROCm-7.14-Build – AMD unterstützt gfx906 offiziell nicht mehr).
  - Das Bildmodell passt nicht auf eine 32-GB-Karte: es wird **schichtweise auf alle drei GPUs** verteilt
    (`--split-mode layer`), die VAE liegt auf Karte 2, das Textmodell Qwen3-VL-32B wird bei Bedarf **von der SSD
    gestreamt** (`--params-backend te=disk`) statt dauerhaft Grafikspeicher zu belegen.
  - Flash-Attention im gfx906-Build (`--diffusion-fa`), VAE in Kacheln (ab ~2 MP sonst zu wenig Speicher), Zufall auf der
    CPU (`--rng cpu`: gleicher Seed = gleiches Bild).
  - Die Karten tauschen nur über PCIe aus (keine Infinity-Fabric-Brücke) – darum Schichten statt enger Kopplung.
- **Voreinstellungen** (Testreihe 17.11., gleicher Prompt/Seed): Schnell 1 MP, Foto 4 MP (1:1), Porträt 4 MP 3:4 mit
  `lcm`+`simple`+Rauschplan (natürliche Haut), Landschaft 4 MP 16:9, Maximal 16 MP (native Größe), Bearbeiten 4 MP im Format von
  Picture 1. ⓘ erklärt jeden Regler. Ergebnis der Tests: 6 Schritte/CFG 1/euler/H3-Zeitplan sind richtig; mehr Pixel
  bringen echte Poren und Haare; ein langer Kamera-Prompt steuert Ort, Licht und Kleidung.
- **Gemessen**: 1 MP 75 s, 4 MP 136 s (4× Pixel für 1,8× Zeit), 16 MP ~10¾ min Rechnen (~12 min mit Laden).
- **Internet-Abgleich** (17.11.; ComfyUI-Doku/-Wiki, Unsloth, Template-Gist, Pixelailabs): übereinstimmend 6 Schritte, CFG 1,
  euler + H3-Zeitplan, `--rng cpu`, ab ~4 MP (darunter leiden Gesichter/Zähne), bestens um 16 MP, Prompt 80–150 Wörter,
  4–8 Seeds pro Prompt; beim Bearbeiten nie Seed+Größe des Ausgangsbilds. Deshalb: „Schnell“ nur noch zum Prüfen des
  Bildaufbaus, „Bearbeiten“ jetzt 4 MP. Test 16 MP euler vs. lcm (gleicher Seed, je ~10¾ min): euler rauer und
  überschärft mit allen Sommersprossen, lcm klarere Augen und natürlichere Haut – „Porträt“ bleibt lcm, „Maximal“ euler.
- **Speed-LoRA** (pDMD 2 Schritte, Apache-2.0, `akhaliq/minimax-h3-image-pdmd-2step`, ComfyUI-Datei): liegt als
  `~/.local/share/3d-modelle-app/loras/pdmd2fix.safetensors` auf dem GPU-Server (Metadaten-Eintrag „alpha“ entfernt, den sd.cpp nicht
  lesen kann; die Alpha-Tensoren bleiben). Die App setzt `<lora:pdmd2fix:1>` vor den Prompt und `--steps 2 --scheduler simple
  --flow-shift 12 --lora-model-dir …`. Voreinstellung „Schnell“: 4 MP in 76 s statt 136 s (Rechnen 50 statt 110 s), sauber,
  Haut etwas glatter. Bei 16 MP (272 s statt 640 s) Mosaik-Artefakte → App erlaubt sie nur bis ~5 MP. Ohne LoRA sind 2 Schritte
  verschwommen. Andere LoRAs: fast alle für H3 Video, nicht für H3 Image.
- **Porträt-Rezept & Upstream-Upgrade:** `sdcpp-upstream` (`f93d45b`, ROCm 7.14) nutzt jetzt die verlustfreie **2+1-VRAM-Topologie** (`diffusion=ROCm0&ROCm1 --split-mode layer`, `vae=ROCm1`, `te=ROCm2` resident im HBM2 statt `te=disk`-Streaming), `--flash-attn on`, die **Ostris FP16-Image-VAE** (`ostris_h3_image_vae_fp16.safetensors`, glattere/natürlichere Hautporen ohne „crunchy skin“) und **`vaeTiling = false`** als Standard (`sd.cpp` nutzt nativ `256x256` mit `0,25` Overlap = `112` statt `220` Tiles: 100 % gitterfrei und halbierte VAE-Zeit `4,82 s` statt `9,62 s`; größere `--vae-tile-size` als `256` erzeugt am festen ViT-Window-Decoder ein `16x16`-Gitter und wird vermieden). Das Porträt-Preset nutzt jetzt `lcm` + `--sigmas minimax-h3-image` + `--extra-sample-args noise_scale_start=1.0,noise_scale_end=0.86,noise_clip_std=0` (4,2 MP `2752x1536`: `126 s` Cold-CLI, `107,9 s` über `sd-server --conditioning-cache-size 16`). Für Qualität bleibt die Speed-LoRA nur in „Schnell“; alle anderen Voreinstellungen rechnen mit 6 Schritten.

### 3.11 Musik
- **Was es tut**: Song mit Gesang (oder instrumental) aus Beschreibung + Songtext (MiniMax Music 3), MP3/WAV.
- **Weg**: App/Agent → SSH → Worker → Broker (1 Karte je Variante) → **mm-synth** (minimaxmusic.cpp, gfx906-Build)
  → Sprachmodell schreibt Audio-Codes → DiT malt den Klang in 8-s-Fenstern → MP3 + Replay-Datei zum Mac
- **Normal**: MiniMax Music 3 läuft mit PyTorch/Diffusers auf einer CUDA-Karte (~22 GB), ein Song nach dem anderen.
- **Auf der MI50 angepasst**:
  - **minimaxmusic.cpp** (ggml/C++) statt PyTorch, mit HIP für gfx906 gebaut (`build-hip906`, ROCm-7.14-Umgebung).
  - Ein Song passt auf eine Karte → **bis zu drei Varianten gleichzeitig** auf den drei GPUs (Seed, Seed+1, Seed+2).
  - **Zweistufig mit gespeicherten Audio-Codes**: Skizzen mit 8 Diffusionsschritten, „In voller Qualität“ rechnet nur
    den Klang mit 30 Schritten neu – Melodie und Aufbau bleiben gleich, das Sprachmodell läuft nicht noch einmal.
  - Start erst unter 65 °C (lange Songs halten die Karte minutenlang voll), hält die gemeinsame paiton-GPU-Sperre.
- **Voreinstellungen**: Skizzen (3 × 8 Schritte), Song fertig (30), Klare Stimme (DiT-CFG 1,5), Instrumental
  (`[intro] [instrumental] [solo] [instrumental] [outro]` + „No vocals“), Mehr Abwechslung (Top-K 100, LM-CFG 1,5);
  Längen-Vorschlag ≈ 6 s je gesungener Zeile. Werte aus der Modellkarte, dem ComfyUI-Knoten und dem Fuser-Guide.
- **Gemessen** (60-s-Song, 17.11.): eine Skizze 203 s, drei Skizzen parallel 284 s (nacheinander wären es ~610 s),
  „In voller Qualität“ 379 s (ohne erneutes Sprachmodell; komplett neu wären es geschätzt ~480 s).

### 3.12 Video
- **Was es tut**: Text → Video mit Ton (MiniMax H3 Video Turbo4, 24 fps, bis ~9 s).
- **Weg**: App/Agent → SSH → Worker → Broker (2 kühlste Karten) → **sd-cli** Video-Build (`~/sdcpp-mi50`) mit
  Token-Aufteilung → AVI → ffmpeg (H.264/AAC) → MP4 zum Mac
- **Normal**: H3 Video läuft in ComfyUI/LightX2V auf einer großen CUDA-Karte; Turbo4 = 4 Schritte, euler, simple,
  Shift 6, CFG 1 (Empfehlung lightx2v).
- **Auf der MI50 angepasst**:
  - Eigener sd.cpp-Video-Build für gfx906 mit **Token-Aufteilung** (`SD_H3_TOKEN_SPLIT`): jede Karte rechnet einen Teil
    der Bild-Tokens, pro Schritt werden Zwischenergebnisse über PCIe getauscht.
  - Die heißere Karte bekommt nur **42,5 %** der Tokens, damit beide Karten gleichzeitig fertig sind.
  - Zwei Karten statt drei: drei sind kaum schneller (~25 s Austausch je Schritt), die dritte bleibt frei.
  - Textmodell von der SSD (`te=disk`), VAE auf beide Karten verteilt, Start unter 65 °C, Zufall auf der CPU.
  - Sampler-Werte fest auf die Turbo4-Empfehlung; Länge rastet auf das 17n+5-Raster ein (56/124/192/226 Bilder);
    **6 Schritte als Standard** (4 nur für Entwürfe).
- **Gemessen (17.11., 124 Bilder, gleicher Seed)**: 4 Schritte 280 s, 6 Schritte 462 s (+65 %). 6 Schritte sind sichtbar
  schärfer (Gesichter, Hände, Stoff), deshalb Standard – die Qualität geht vor.
- **Upstream-Upgrade, Keyframe-First & BUG-01-Fix:** Wenn `~/.local/share/3d-modelle-app/sdcpp-upstream/build-hip/bin/sd-cli` vorhanden ist, nutzt der Video-Worker den frischen Upstream-Build (`--flash-attn on`: 34 % schneller als `off`), die echte **unquantisierte FP16-Video-VAE** (`minimax_h3_video_vae_fp16.safetensors`, beseitigt den violetten Augen-Farbstich der alten INT8-dequantisierten VAE) und behebt `BUG-01` (Schwarzbild + 50-Hz-Brummton bei dunklen Nachtszenen; zusätzlich schützt ein automatischer `ffmpeg signalstats`/`astats`-Guard vor dem Upload). Neu unterstützt werden **`--init-img` (I2VA)** und **`--end-img` (FL2VA)** mit automatischem externem `ffmpeg`-Lanczos-Prescaling (umgeht `sd-cli` Nearest-Neighbor-Downsampling), **`--cards 1|2|3`** (`3` = 2+1 mit residentem TE auf `ROCm2`, `2` = Layer-Split, `1` = Einzelkarte), **`--quality standard|hq`** (`hq` nutzt das nicht-destillierte `minimax_h3_fl2va_pruned-Q8_0.gguf` ohne LoRA mit `12/16/20` Schritten `euler`/`discrete`) sowie **`--film-finish`** (Trim der ersten 4 Frames gegen Start-Starre + subtiles 35mm-Filmkorn). **Gemessen (02.12.2026, `1280x704` HD, 73 Frames / 3,04 s FL2VA, FP16-Video-VAE):** `standard` (`Turbo4 Q6_K`, 6 Schritte) = `1198 s` (`180,8 s/it`, sehr gut, aber leichte Zwischenframe-Weichzeichnung bei schnellen Drehungen); `hq` (`Q8_0` ohne LoRA, 20 Schritte, 532/532 Tensoren) = `3551 s` (`171,8 s/it`, sogar 5 % schneller pro Schritt als `Q6_K`, 100 % morphing- und artefaktfrei über alle Frames auf Kinoniveau). Die ungeprunte 8-Step-v1.2-LoRA wird bewusst nicht auf gepruntem `Q8_0` eingesetzt (überspringt 50 `adaln_proj`-Layer und erzeugt Mosaik-Körnung bei schnellen Drehungen).
- **Voreinstellungen**: Entwurf (2 s, 4 Schritte), Clip 5 s (6), Schnell 5 s (4), Hochkant 9:16, HD 1280×704, Lang 8 s.

### 3.13 3D und Figuren
- **Was es tut**: 3D-Modell aus 1–4 Ansichten (Hunyuan3D-2mv) und realistische Figur aus **einem** Bild in A-Pose
  (Hunyuan3D-Omni mit Skelett-Vorgabe), danach Weiterarbeit in der Blender-Sitzung.
- **Weg**: App/Agent → SSH → Worker → rembg (CPU) → Form auf 1 Karte (PyTorch/ROCm) → Oberfläche (Volumen →
  Marching Cubes) → GLB zum Mac → Blender
- **Normal**: Hunyuan3D läuft mit PyTorch auf CUDA, nutzt Flash-Attention und CUDA-Erweiterungen (Textur-Rasterizer).
- **Auf der MI50 angepasst**:
  - PyTorch 2.11 mit ROCm 7.1 in eigener venv; rocBLAS mit den gfx906-Kernelbibliotheken des eigenen ROCm-Builds.
  - 2mv: Form auf 1 Karte, das Dekodieren der Oberfläche **in Blöcken parallel auf drei Karten**; Farben werden ohne
    CUDA-Rasterizer per eigener Projektion auf der CPU übertragen.
  - Omni: gfx906 hat keinen Flash-/Mem-Efficient-Attention-Kernel → Omni wird auf den Mathe-Pfad umgebogen, und die
    Oberfläche wird mit **FlashVDM** dekodiert (nur Voxel nahe der Oberfläche statt des ganzen 512³-Gitters, Blöcke
    à 20 000 Punkte).
  - Freistellen mit rembg auf der CPU, Schwebeteile und kaputte Flächen werden entfernt; Fehlerprotokoll je Auftrag.
- **Gemessen**: Omni-Figur 413 s statt Abbruch nach > 30 min (volles Gitter mit Mathe-Attention).
- **In der App**: Tab „Bild zu 3D“ → Art „Figur mit Pose“: ein Foto, Pose A-Pose / Hand hoch / Arme hoch, derselbe
  Aufruf wie `figure_3d`; eigener Verlauf der Figuren (.glb).
- **Automatisch riggen (UniRig)**: `figur.auto_rig(objekt)` in der Blender-Sitzung (oder Rechtsklick im Blender-Tab) –
  exportiert das Mesh als GLB, UniRig erzeugt Skelett (~8 min) und Gewichte (~1 min) **auf der CPU**, Ergebnis kommt als
  `<objekt>_Rig` + `<objekt>_rigged` zurück (Ort/Größe bleiben, Materialien übernommen, Original ausgeblendet).
  Test 17.11.: 2-Mio-Vertex-Figur, 52 Knochen, 491 s gesamt.
  - **Sprechende Namen**: `auto_rig` benennt die Knochen danach wie bei Rigify (`figur.knochen_benennen(rig)` auch
    einzeln): hips, spine…, neck, head, shoulder/upper_arm/forearm/hand.L|R, thumb…pinky.01.L,
    pelvis/thigh/shin/foot/toe.L|R, tail.NN, head_extra.NN.
  - Die Zuordnung kommt aus Aufbau und Lage: Die Wirbelsäule ist die Kette nach oben. Ellbogen und Knie liegen auf
    halber Strecke zum Handgelenk bzw. Knöchel, Zwischenknochen bekommen .001. Finger werden von vorn (Daumen) nach
    hinten sortiert, die Blickrichtung kommt aus den Füßen.
  - Die Vertexgruppen werden mit umbenannt.
  - Test am anonymisierten MPFB-Rig (163 Knochen): Körper, Arme, Beine und alle Finger richtig. Gesichtsknochen
    landen in head_extra.
  Angepasst für den GPU-Server: venv `figur/unirig-venv` mit eigenen Shims (`figur/unirig-shims`: `flash_attn` → SDPA je Segment),
  spconv rechnet den Bias auf der CPU nach der Faltung, open3d-cpu statt pyrender/EGL, Konfigurationen
  `cpu_skeleton`/`cpu_skin`. Belegt keine MI50.

---

### 3.14 Sprachmodell (LLM-Chat, `src/LLM.swift`, Worker `operation: llm`)
- **Qwen3.8 Flash Next** (OrcaRouter IQ3_M) mit **Strata** auf drei GPUs. Der Worker liest Modell, Port und
  API-Schlüssel aus `STRATA_PROFILE` und ruft `STRATA_START` mit `--start` auf. Profil, Startskript und
  systemd-Unit an die Installation anpassen. Den Schlüssel nie ausgeben. Die API ist
  OpenAI-kompatibel auf Port 8080.
- Der Worker startet Strata **bei Bedarf**: Er holt sich alle drei Karten über die Broker-Warteschlange (wartet also
  auf laufende Bild-/Musik-/Fremdjobs) und **behält sie, bis Strata antwortet** (~75 s), damit kein Auftrag in den Start
  rutscht. Die gemeinsame MI50-Sperre nimmt eine `llm`-Belegung nicht – die holt sich Stratas Starter
  (`strata-guarded.py`) selbst und bricht sonst ab. Läuft Strata, sieht der Broker es auf allen drei Karten (fremder
  Prozess „Sprachmodell (Strata)“ + MI50-Sperre) und vergibt keine Karte: Bild/Musik/Video warten bis zum Stopp. Marker
  `llm/started-by-studioportal`; ein abgekoppelter Wächter (`worker.py --llm-idle-watch`) stoppt Strata nach
  **20 min ohne Anfrage**, aber nur, wenn StudioPortal es gestartet hat. Der Wächter berücksichtigt laufende,
  wartende und abgeschlossene Anfragen aller Clients anhand von Stratas `/metrics/prometheus`. Ein von Hand/Desktop gestartetes Strata stoppt
  `stop` nur mit `force`.
- Chat streamt Tokens (alle ~80 ms gebündelt) sowie bei aktivem Denken die Gedanken (`reasoning`); das Ergebnis enthält
  `tokens_per_second`, `prompt_tokens_per_second` (aus den Server-Timings), `completion_tokens`, `first_token_s`,
  `seconds`, `reasoning` und `reasoning_effort`. Die App zeigt Geschwindigkeit (inkl. Prompt-t/s) und Denkstufe unter
  jeder Antwort sowie den Gedankengang einklappbar über der Antwort.
- **Denkstufen (`reasoning_effort` / `thinking`)**: Qwen3.8 Flash Next unterstützt über Strata vier Stufen:
  `none` (Aus, Standard – direkte Antwort), `low` (Niedrig), `medium` (Mittel, auch bei `thinking=true`) und
  `high` (Hoch / `xhigh`). Wählbar im Composer der macOS- und iPhone-App, per CLI (`--thinking none|low|medium|high`)
  und per MCP (`reasoning_effort`).
- Beispiel für die Pipeline mit drei GPUs und Strata v0.2.16: `STRATA_MTP_STAGE=1`, Split `17,33`.
  Die Geschwindigkeit hängt von Kontext, Modell und GPU-Anbindung ab.
- **Live-Anzeige** (Mac-Chat, `src/StrataLive.swift`): Solange eine Antwort läuft, fragt die App jede Sekunde Stratas `GET /metrics`
  (LAN, sonst Tailscale; Schlüssel aus `~/.pi/agent/models.json`) und zeigt über dem Eingabefeld „Liest Prompt · 19,1k · 17,9k aus dem
  Zwischenspeicher · 930 t/s“ bzw. „Schreibt · 116 t/s · 300 Token“; die Kontextzahl läuft mit. Pi/PhotoCraft-Antworten bekommen am Ende das
  Tempo des letzten Schritts angehängt. Ohne Schlüssel oder Verbindung fehlt die Zeile einfach.
- **Kontext und Auto-Compact** (Mac-Chat): Strata hat **262.144 Token** (`--max-context`, `llm status` meldet `context`) –
  die nativ trainierte Länge von Qwen3.8 Flash Next (kein YaRN). Strata belegt den ganzen KV-Speicher beim Start (int8,
  12 QSA-Schichten): gemessen VRAM frei 8,7 → 8,2 GB, weiter alle 24.576 Experten im Cache, Code ~129 t/s.
  Über dem Eingabefeld steht „Kontext 52k / 262k · Compact ab 246k“; ein Klick darauf wählt, **ab wann automatisch
  zusammengefasst wird** (kurz vor der Grenze oder ab 32k … 240k, UserDefaults `llmCompactAt`, gilt für Chat und Pi;
  an Pi gehen Kontextfenster und `reserveTokens = Fenster − Grenze` beim Start der Sitzung, ändern beendet die laufende
  Pi-Sitzung). Im selben Menü wählt „Bei Auto-Compact wörtlich behalten“ 20k (Standard), 30k oder 40k
  (`llmCompactKeep`). Die Änderung startet Pi beim nächsten Auftrag mit dem neuen `keepRecentTokens`.
  Bei frühem Auto-Compact gilt höchstens ein Drittel der Grenze, und das Menü zeigt den wirksamen Wert.
  Orange ab 20k vor der Grenze. Strata hält den laufenden Chat im Zwischenspeicher
  (gemessen: 13.700 Token Verlauf → Folgefrage liest 20 neue Token, 0,4 s statt 14 s; bis zu 4 Unterhaltungen geparkt),
  ein langer Verlauf kostet also kaum Zeit. Erst an der gewählten Grenze (Standard: 16k vor Schluss, ~246k) fasst Qwen die älteren
  Nachrichten zusammen. Die gewählte Menge bleibt ungefähr wörtlich (Mac-Chat und Pis eingebaute Compaction,
  gemeinsame Obergrenze in `src/ChatCompaction.swift`). Das kostet einmal ein volles Neulesen (~2,5 min). Die
  Zusammenfassung wird mit gespeicherten Chats gesichert. Das iPhone und CLI/MCP schicken den Verlauf weiter ungekürzt.
- CLI `studioportal llm "Frage" [--thinking none|low|medium|high]` bzw. `llm status|start|stop`; MCP `llm_chat`, `llm`.

#### Pi und PhotoCraft im Mac-Chat
- **Pi** aktiviert den Coding-Modus im LLM-Chat. Bei ausgeschaltetem PhotoCraft stehen `read`, `write`, `edit`,
  `bash`, `ls`, `find` und `grep` zur Verfügung. Projektdateien und Befehle verwenden den ausgewählten Arbeitsordner
  als Startverzeichnis. Lokale Laufzeiten wie `python3` können Skripte und Tests ausführen. Eine einzeln ausgewählte
  Datei wird als Kopie bereitgestellt. Ohne Projektordner schreibt Pi Ergebnisse unter `Pi-Ergebnisse`. Die
  vorhandene Dateifreigabe und optional die Websuche gelten auch für Pi. Der Pi-Modus wird mit gespeicherten Chats
  wiederhergestellt.
- **Websuche:** Fehlen passende Treffer, soll Pi den Suchbegriff ändern oder die Lücke melden. Nach drei
  identischen Suchversuchen innerhalb eines Auftrags beendet StudioPortal die laufende Antwort mit einer Meldung.
- **Arbeitsordner** (Knopf oben rechts im Chat, immer sichtbar) wie bei Coding-Agenten: Ordner oder einzelne Datei, wird über
  Neustarts und „Neuer Chat“ gemerkt (UserDefaults `llmWorkFolder`). PhotoCraft verwendet dauerhaft
  `<Arbeitsordner>/PhotoCraft-Ergebnisse/` (bei einer Einzeldatei neben der Datei). Die vorhandenen datierten
  Unterordner bleiben les- und beschreibbar. Der Ergebnisordner wird vor dem Arbeitsordner als Lesewurzel geprüft,
  damit geöffnete Ergebnisse denselben Schreibpfad behalten. Pro Ergebnisordner läuft jeweils ein Auftrag.
  Versteckte Arbeitsstände `.studioportal-stand-<id>.psd` anderer Sitzungen, die älter als 7 Tage sind, legt der Start einer
  Sitzung in den Papierkorb (`src/Checkpoints.swift`); gespeicherte Chats haben ihre eigene Kopie im Archiv.
- **Speichern:** Bei `doc_save` und `doc_export` legt `pi-photocraft-save.mjs` fehlende Unterordner innerhalb des
  Ergebnisordners an, z. B. bei `Jahr/Art/Person/Periode/Neu.psd`. Ein versehentlich vorangestellter relativer
  Ergebnisordner-Präfix wird entfernt. Symbolische Links als Zielordner und Pfade aus dem Ergebnisordner hinaus
  werden abgewiesen. Die erste Speicherung einer Vorlage oder Dokumentkopie braucht einen neuen relativen Zielpfad.
  Zum Aktualisieren einer vorhandenen PSD ihren absoluten Ergebnispfad öffnen und `doc_save` ohne `path` verwenden.
  Ein expliziter Zielpfad weist vorhandene Ergebnisse ab. Jeder Chat hat einen eigenen versteckten Zwischenstand.
- **PhotoCraft-Werkzeugaufrufe:** `photocraft-stdio.mjs` leitet pro Sitzung jeweils nur einen `tools/call`
  an PhotoCraft weiter. So wird etwa Schließen → Öffnen → Prüfen auch dann der Reihe nach verarbeitet, wenn
  Qwen diese Calls gemeinsam sendet. Bereits laufende Calls dürfen vor dem nächsten abschließen.
- **PSD-Ergebnisse prüfen:** Speicherantworten liefern `absolutePath`. Über diesen Pfad erneut öffnen und die
  Änderung mit `type.info` auf der gespeicherten Ebene nachlesen. Ein relativer Pfad, der sowohl in den Vorlagen
  als auch im Ergebnisordner vorkommt, wird als mehrdeutig gemeldet. Textersetzungen per `command_batch` arbeiten
  auf derselben aktiven Ebene. Nach dem Batch den tatsächlich geänderten Text mit `type.info` prüfen.
  `doc_inspect.clippedTextLayers` meldet sichtbare Textebenen mit Grenzen außerhalb der Leinwand.
  Bei Rechnungen zusätzlich die Summenzeile in der gerenderten Vorschau und die Tabulatoranzahlen zur Vorlage prüfen. Lokale
  Kantenretusche an einer Pixelebenen-Kopie läuft über `layer_soften_corner`. Das Werkzeug sucht einen deckenden
  Pixel der gewählten Ecke und verifiziert die Abnahme von Alpha an diesem Pixel. Erst danach verschieben/drehen.
  Die unveränderte Quelle bleibt bei Bedarf ausgeblendet.
- **PSD-Texte:** Nach jedem Öffnen die aktuelle Ebene prüfen und bevorzugt mit `layer.select` über ihren eindeutigen
  Namen wählen. Bei formatierten Vorlagen nur die betroffenen Textstellen auf der gewählten Ebene ersetzen und
  Absätze, Einzüge, Tabs, Position und Vorschau vergleichen. `type.info` liefert die Absatzanzahl unter
  `paragraphCount` und die Tabulatoranzahl je Absatz unter `tabsByParagraph` (auch bei `type.setStyle`/`type.edit` und in `command_batch` unter `results[].result`). Das Feld
  `paragraphs` beschreibt die Formatläufe: PhotoCraft 0.24.3 fasst gleiche Nachbarn zusammen (Photoshop-PSDs: ein Lauf je
  Absatz), daher z. B. 42 → 1 Lauf nach dem Speichern ohne Verlust; unterschiedliche Absatzformate bleiben erhalten (getestet).
  Pi kürzt MCP-Antworten über 20 KB in der Mitte (Datei mit voller Antwort in `details.fullOutputPath`); dann liest
  `pi-photocraft-save.mjs` die volle Fassung und stellt eine Zeile „Textinfo …: paragraphCount N, K Formatläufe, L Zeilen“ mit Tabulatoranzahlen voran. Bei `doc_inspect` bleibt eine Kurzfassung mit Leinwandmaßen und überbreiten Ebenen erhalten.
  `type.edit.replace` verwendet nullbasierte
  Unicode-Codepunkt-Indizes mit exklusivem Ende, z. B. `start: 4, end: 7` für drei Zeichen. Den Bereich vorher
  gegen den aktuellen Text prüfen: PhotoCraft 0.24.3 kann zu große Indizes ans Textende verschieben.
  Vollständiger Textersatz mit `type.edit` und dem Parameter `text` behandelt bei getrennten Änderungen alles zwischen der ersten und
  letzten Änderung als einen Bereich. Dabei können auch unveränderte Absätze innerhalb dieses Bereichs ihr Format
  verlieren. `type.resolveMissingFonts` ohne Parameter listet fehlende Schriften.
- **Folgerechnungen:** Die letzte fertige PSD als bearbeitbare Kopie öffnen (`image.duplicate` mit `mergedOnly: false`).
  Zuerst fehlende Schriften prüfen. Jede Datumsstelle mit `type.info` ermitteln und mit `type.edit.replace` im selben
  Format und mit gleicher Codepunktzahl ersetzen. Bei gemischten Schriftformaten die betroffenen Zeichen je Formatlauf
  bearbeiten. Unter einem neuen Pfad speichern und die Vorschau mit der Ausgangsdatei vergleichen.
  Beim Test mit einer anonymisierten Rechnungs-PSD blieben nach dem gezielten Ersatz und PSD-Rundlauf alle 44
  Tabulatorpositionen und alle 28 Schriftformatläufe erhalten. Beim Volltextersatz änderten sich alle 44
  Tabulatorpositionen und es blieben 24 Schriftformatläufe. PhotoCraft rendert die Textebene beim ersten Eingriff neu.
  Deshalb kann sich die Vorschau selbst bei gleichen Schriftformaten und gleicher Ebenenposition gegenüber der
  ursprünglichen PSD ändern.
- **Werkzeuge:** PhotoCraft ist nur das Standardwerkzeug. Pi hat zusätzlich `read`, `write`, `edit`, `bash`, `ls`, `find`,
  `grep` und erledigt damit auch Nicht-Bild-Aufträge (z. B. eine `.md` anlegen oder bearbeiten). Die Sandbox erlaubt Schreiben
  nur im Arbeitsordner und im Ergebnisordner, kein Netz. Originale ändert er nur auf ausdrücklichen Auftrag.
- **Sicherheitsstufen** (Knopf neben dem Arbeitsordner, gemerkt in `llmFileMode`, ändern startet Pi neu):
  **Sandbox** (Standard): Löschen/Verschieben/Umbenennen im Arbeitsordner gesperrt (`file-write-unlink`, nur im eigenen
  Ergebnisordner erlaubt); Qwen schreibt stattdessen einen Plan. **Fragen**: die Sperre fällt, dafür lädt Pi die
  Erweiterung `src/pi-permissions.mjs`, die vor jedem nicht rein lesenden bash-Befehl (alles außer einzelnen Lesebefehlen
  wie `ls`, `find` ohne `-delete/-exec`, `stat`; keine Umleitung/Verkettung) und vor `write`/`edit` außerhalb des
  Ergebnisordners fragt; die App zeigt eine Karte über dem Eingabefeld (Pi `extension_ui_request` confirm, der Wächter
  wartet) mit den Antworten wie bei Claude Code: **Ja** (einmal), **Ja, in diesem Chat: mv, mkdir** (bis „Neuer Chat“),
  **Ja, immer hier: mv, mkdir** (je Arbeitsordner gemerkt, UserDefaults `llmAllowRules`) und **Nein** mit optionalem
  „stattdessen …“ (geht als Grund an Qwen). Regeln gelten je Programm (`src/CommandRules.swift`, wie `Bash(mv:*)`): ein
  Befehl läuft ohne Karte, wenn alle Teile (`&&`, `;`, `|`) freigegeben sind; `>` ist eine eigene Regel, für write/edit gibt
  es „Dateiänderungen“. Befehle mit `$(…)`/Backticks oder Wrappern (`xargs`, `sh`, `find`, `python` …) sind nur einzeln
  freigebbar. Das Sicherheitsmenü zeigt die Freigaben und setzt sie zurück. Stopp lehnt ab; jede Entscheidung steht im Verlauf. **Alles erlauben**: ohne Sperre und
  ohne Rückfrage. In allen Stufen: kein Netz, nichts außerhalb von Arbeits- und Ergebnisordner. iPhone: immer Sandbox.
- **Steuern während der Arbeit:** „Senden“ während eines Pi-Auftrags schickt Pis `steer`: Qwen liest die Nachricht nach dem
  aktuellen Werkzeugschritt und macht weiter (kein Abbruch). Kommt sie zu spät (Pi schon fertig), holt StudioPortal sie mit
  `clear_queue` zurück, nachdem Pi sie bestätigt hat (Pi bearbeitet Befehle nebenläufig), und sendet sie als nächsten Auftrag.
  **„Danach“** (⇧⌘↩) legt Folgeprompts in eine Warteschlange über dem Eingabefeld (einzeln entfernbar); sie gehen nach
  jeder fertigen Antwort einzeln los, nach Stopp/Fehler zurück ins Eingabefeld. Im normalen Chat landet „Senden“ dort auch.
- **Verlauf:** Unter jeder Pi-Antwort stehen Denken, jeder Werkzeugschritt mit Argumenten (Datei, Ebenen-ID, Befehl) und
  Fehler untereinander, live während der Arbeit, danach aufklappbar. **Stopp** behält Text, Denken und Schritte; Pi behält
  seinen Verlauf, „weiter“ setzt fort (eine neue Pi-Sitzung bekommt die Schritte als Kontext).
- **PhotoCraft verwenden** aktiviert Pi im RPC-Modus mit Bildwerkzeugen. Ein Pi-Prozess und ein lokaler
  PhotoCraft-MCP-Prozess bleiben für Folgeaufträge im selben Chat offen. Das Modell erhält einen kurzen Systemprompt und
  die ausgewählten MCP-Werkzeuge. Standard für PhotoCraft ist **Mittel**, unabhängig von der Denkstufe des normalen Chats.
  Beim Musterdokument mit Textänderung, Stempelkopie, Drehung und Export war Mittel bei gleicher Ergebnisqualität
  schneller als Niedrig und Hoch.
- StudioPortal startet Strata wie beim normalen Chat. Pi und PhotoCraft laufen mit einer macOS-Prozesssandbox.
  Nur ein lokaler Port ist für Pi erreichbar. StudioPortal leitet diesen Port an Strata auf gpus LAN-Adresse weiter, ist sie nicht erreichbar (Mac unterwegs),
  über Tailscale (`GPU-SERVER-IP:8080`). Die Sandbox bekommt echte Pfade (`realpath`, auch `/private/tmp`).
  In der Sandbox stehen systemweit installierte Schriften aus `/Library/Fonts` zur Verfügung. Einzeldateien werden in
  die private Sitzung kopiert. Einen ausgewählten Arbeitsordner kann Pi direkt lesen und auflisten (`list_documents` über das gebündelte Node).
  Nur wenn der Ordner nicht beschreibbar ist oder die Vorlage aus einem gespeicherten Chat stammt, landen Ergebnisse in
  `~/Library/Application Support/StudioPortal/PhotoCraft-Ergebnisse`. Die App zeigt Exporte und Vorschauen im Chat an (alle Vorschauen eines Auftrags, je Dokument die neueste, mit Dateinamen).
- **Viele Dateien:** Im Arbeitsordner listet `list_documents` Dateien und Unterordner (80 je Seite, `recursive: true` für alle
  Unterordner) mit `modified`/`created` (Ortszeit; auch für Ordner und den abgefragten Ordner selbst, Feld `folder`) und `bytes` – so findet Qwen z. B. „alle Dateien von 2026“ ohne sie zu öffnen. Qwen öffnet jede Datei,
  sieht sie über `doc_render_preview` an, liest Ebenen/Texte mit `doc_inspect` und schließt sie mit `doc_close` (sonst
  bleiben alle offen). Ein Auftrag bricht nur ab, wenn Pi 5 min nichts meldet oder nach 60 min insgesamt.
  Beispielmessung: 43 Bilder prüfen 614 s, 53k Kontext, alle 6 zu dunklen gefunden, von 6 gedrehten nur 1 (runde
  Motive schwer); 5 PSDs (bis 53 MB, CMYK, Smart Objects) mit Ebenen, Texten und einem Widerspruch zwischen zwei Dateien
  in 87 s, PhotoCraft höchstens ~950 MB RAM; Textebene in einer PSD geändert und als PSD + PNG gespeichert in 44 s.
  Fallen-PSD (20 Ebenen: 2 Gruppen, 2 ausgeblendet, 3 Masken, Schatten/Kontur, Multiplizieren 60 %, Einstellungs- und
  Füllebene; Referenz mit `psd-tools` ausgelesen): Beschreibung fehlerfrei. Aufträge ohne Werkzeugnamen gelöst: Ebene
  einblenden + Text ändern, Effekt entfernen/hinzufügen, Textfarbe, Smart-Filter auf die per Lage beschriebene Ebene,
  Bild auf 50 %, Zuschnitt, Formebene, Ebenen einzeln exportieren (`doc_export_layers`), Abbrechen und Weiterarbeiten,
  Wiederaufnahme aus gespeichertem Stand. Schwächen: Qwen legt teils Zwischen-/Fehlversuchsdateien ab und landet beim
  Speichern manchmal in einem Unterordner `PhotoCraft-Ergebnisse/` des Ergebnisordners (der Chat zeigt Ergebnisse in
  Unterordnern mit an).
- **/compact [Schwerpunkt]** im Eingabefeld fasst den Verlauf sofort zusammen (während einer Antwort: kommt in die
  Warteschlange). Mit PhotoCraft/Websuche: Pis `compact` in der laufenden Sitzung (Pi behält die letzte Runde und ~20k Token
  wörtlich; bei kleinerem Verlauf meldet es „Noch nichts zum Zusammenfassen“). Normaler Chat: dieselbe Zusammenfassung wie
  Auto-Compact, aber über den ganzen bisherigen Verlauf. Die letzte Antwort bekommt den Vermerk „Verlauf zusammengefasst“.
- **Automatisch gespeichert** wird jeder Chat nach jeder Antwort (auch nach Stopp), außer solange **„Temporär“** oben
  eingeschaltet ist. Antworten werden als Markdown dargestellt (Tabellen, Listen, Code) und haben einen Kopieren-Knopf.
  Angehängte Textdateien (`.md`, `.txt`, `.csv`, `.json`) haben eine aufklappbare Vorschau (Markdown gerendert); die
  gerenderte PhotoCraft-Bildvorschau erscheint nur, wenn die Antwort Bilder/PSDs (oder gar keine Datei) enthält.
- **Chats verwalten, verschieben, löschen & externe Speicherorte (z. B. USB-Stick):** Über **Chats → Chat speichern** (`⌘S`), **Chat öffnen …** (`⌘O`), **Speicherort wählen … / Chat verschieben …**, **Aktuellen Chat löschen …** und **Chats verwalten …** lassen sich Chats im Standard-Ordner (`~/Library/Application Support/StudioPortal/Chats`) oder an einem frei gewählten externen Ordner (z. B. auf einem USB-Stick) speichern. Externe Chats liegen vollständig selbstständig in einem FAT32/ExFAT-sicheren Ordner (`<Titel> (<Datum>)/` mit `chat.json` + aktuellem Snapshot inkl. Vorlage und `bearbeitungsstand.psd`), hinterlassen beim Verschieben oder Löschen keine Kopie auf der internen SSD und werden nach dem Öffnen automatisch weiter an genau diesem Speicherort gesichert (inkl. sichtbarem Speicherort-Badge im Header und klarer Fehlermeldung, falls ein USB-Stick abgezogen wurde). `ChatArchive.swift` erkennt über `isInsideArchive` sowohl Standard- als auch externe Chat-Archive für PhotoCraft.
- **Websuche** ist für neue und wieder geöffnete Chats ausgeschaltet. Eingeschaltet kann Pi bei Bedarf öffentliche
  Suchbegriffe direkt an Bing senden. Der gebündelte Helfer läuft nur während einer freigegebenen Pi-Sitzung und fragt per HTTPS die RSS-Ergebnisse ab. Er bekommt ausschließlich Werkzeugaufrufe über lokale Pipes. Pi selbst behält seine Netzwerksperre. Kein Container, API-Schlüssel oder dauerhaft laufender Suchdienst erforderlich.

#### Diktat im Mac-Chat (`src/Dictation.swift`)
- Mikrofonknopf neben dem Eingabefeld: klicken, sprechen, nochmal klicken. Der Text wird ans Eingabefeld angehängt und
  kann vor dem Senden korrigiert werden. Funktioniert im normalen Chat und im PhotoCraft-Modus.
- Erkennung **nur lokal** mit `whisper-cli` (Homebrew `whisper-cpp`, Metal) und **Whisper large-v3-turbo German**
  (primeline, ggml q5_0 von `cstr/whisper-large-v3-turbo-german-ggml`, Apache-2.0, 574 MB) unter
  `~/Library/Application Support/StudioPortal/Modelle/whisper-turbo-de-q5_0.bin`. Fehlt die Datei, lädt die App sie
  einmalig und prüft SHA-256. Die Aufnahme (16 kHz mono WAV im Temp-Ordner) wird nach der Erkennung gelöscht; Audio
  verlässt den Mac nicht. Apple-Spracherkennung wird bewusst nicht genutzt.

### 3.15 iPhone-App und iPhone-Dienst (`ios/`, `src/Gateway.swift`)
- **iPhone-App** (SwiftUI, `ios/project.yml` → `xcodegen generate`, Bundle-ID `local.beispiel.studioportal.iphone`):
  Erstellen (Bild, Musik, Video, 3D aus Foto), Chat, Bibliothek, Rechner. Erstellen folgt seit 18.11. dem Mac-Aufbau:
  Ergebnis-Feed in der Mitte (Karten mit Einstellungszeile, „Übernehmen“, „Variieren“), Composer unten (Text, Options-Pills
  als Menüs: Stil, Format, Länge, Gesang/Liedtext-Blatt, Foto; runder Senden-Knopf), Art-Umschalter oben. Mehrere Aufträge
  laufen parallel im Feed; der Feed gilt nur für die laufende Sitzung. Bewusst ohne Seeds/CFG/Steps. Ergebnisse lassen sich aufs
  iPhone holen, teilen und in Fotos sichern. Funktioniert, sobald Tailscale auf dem iPhone an ist.
- **iPhone 1.1:** App-Icon aus dem Mac-Symbol. Gemeinsame Bibliothek mit Filter „Auf dem iPhone“. Bilder, Musik und Videos
  werden beim Öffnen heruntergeladen. Cache und explizite Offline-Dateien haben getrennte Status. Downloads lassen sich nach
  Dateityp, Anzahl, WLAN und Speicherlimit automatisch aktualisieren, solange iOS die App aktiv hält. Pro Dateityp einzeln
  löschbarer Cache und optionales Entfernen beim Verlassen der Dateiansicht.
- **iPhone 1.1:** Erweiterte Optionen für Bild, Musik, Video und 3D. Der Werkzeug-Tab bietet Modellimport per Link,
  Bildvergleiche sowie Datei öffnen, Szenendaten, Mesh-Prüfung, Vorschau, Einzelbild-Render und Speichern in einer separaten
  Blender-Sitzung auf dem GPU-Server. Der Chat kann Textverläufe im Mac-Archiv ablegen und auf beiden Geräten öffnen. PhotoCraft
  bearbeitet ein ausgewähltes Bibliotheksbild oder Foto über den Mac. Websuche bleibt pro neuem Chat ausgeschaltet.
  Das Diktat sendet seine WAV per Tailscale an den Mac. Whisper erkennt sie dort lokal und die WAV wird gelöscht.
- **iPhone-Dienst** `studioportal serve` auf dem Mac: HTTP nur auf 127.0.0.1:8791 (LaunchAgent
  `local.beispiel.studioportal.gateway`), ins Tailnet gebracht mit `tailscale serve --bg --https=8790 http://127.0.0.1:8791` →
  `https://DEIN-MAC.DEIN-TAILNET.ts.net:8790` (nur Tailnet, gültiges Zertifikat). Schlüssel (Bearer) in
  `~/Library/Application Support/StudioPortal/iphone-token`; `studioportal setup-iphone` richtet alles ein und zeigt ihn.
- Endpunkte: `/api/ping|status|presets|library`, `POST /api/upload` (Foto → PNG in den iPhone-Uploads),
  `POST /api/run {tool,args}` → Job, `/api/job/<id>` (Fortschritt, Teiltext beim Chat), `/cancel`, `/api/file` (nur
  Bibliotheksordner, Range für Audio/Video), `/api/thumb`. Die Aufträge laufen über dieselben `AgentOps` wie CLI/MCP.

### 3.16 Sprache (Fish Audio Drama 3) & Telefon-Test (2+1 GPU-Split)
- **Engine auf dem GPU-Server (`~/drama3/audio.cpp`)**: `0xShug0/audio.cpp` (GGML, C++/HIP `gfx906`, HIP Graphs aktiviert, `-march=native` AVX-512), kompiliert mit den Modellen `fish_drama3`, `qwen3_tts`, `nemotron_asr`, `qwen3_asr`, `smart_turn`, `firered_vad`.
- **Auf der MI50 (`gfx906`) angepasst**:
  - Drei `CUDA`-exklusive Pfade in `audio.cpp` auf `uses_ggml_cuda_or_hip_backend` freigeschaltet (`fish_drama3/backbone.cpp` Identity-Reshape-Elision, `activation_modules.cpp` fusionierte `SnakeBeta1dModule`-Kette für den Fish-DAC-Codec, `attention_internal.h` `FastPackedProjection4Module`).
  - Modellwahl für `gfx906`: `Jmica/Drama-3-GGUF` V2 (Checkpoint `78e5ab7`) → `drama-3-backbone-8bit-F32-routers-experts-Q4_K_S.gguf` (22,97 GiB: Q4_K Experten, FP32 Router, Q8_0 Backbone/Embedding/Head statt BF16 ohne Vega20-Hardware-Support, FP16 Tower/Codec; `moe_cpu_expert_layers=0`, komplett resident in 1× 32 GB MI50).
  - Gemessene Werte auf **einer GPU (GPU 1)** mit `fish_drama3.perf_mode=cuda_perf` (`fused_moe`, `device_sampling`, `kv_cache_alignment=256`, `codec_async_decode=true`, `codec_batch_frames=2`):
    - **Fish Audio Drama 3 V2:** Load **23,5 s**, **TTFA 202 ms (warm)**, **RTF 0,641× (1,56× schneller als Echtzeit)**, **23,13 GiB VRAM**, **73–91 W / 79–82 °C** (deutlich unter 150 W Cap).
    - **Qwen3-TTS 1.7B CustomVoice Q8 (`perf_mode=cuda_perf`, Sprecher `Ryan`):** Load **2,3 s**, **TTFA 34–75 ms (warm)**, **RTF 0,230× (4,35× schneller als Echtzeit)**, **~2,7 GiB VRAM**.
  - **STT & Turn-Detection auf AVX-512 CPU (0 MB VRAM, null GPU-Konflikt):**
    - **Nemotron 3.5 ASR Streaming 0.6B Q8 (`de-DE`):** 888 MB RAM, **~190 ms** für reale deutsche Telefon-Äußerung (~21× schneller als Echtzeit).
    - **Pipecat Smart Turn v3.2 (F32):** 31 MB RAM, **25–36 ms** auf CPU (erkennt deutsche Satzmelodie für Turn-Ende vs. Denkpause).
- **2+1 GPU-Split im Telefon-Test (`operation: "phone"`):**
  - **GPU 0 + GPU 2:** Strata `v0.2.16` `mtp1` (`~/drama3/strata-phone-2gpu.json`, ohne Vision-Encoder, Port 8081, 32k Kontext, `layer_split: "24"`, `24576` Experten-Slots = 100 % resident, `reasoning_effort: "none"` + `enable_thinking: false`; **113–150 t/s Prefill / 86–91 t/s Decode**).
  - **GPU 1 (einstellbar über `STUDIOPORTAL_SPEECH_GPU`):** `audiocpp_server` (Port 8035) für Streaming-TTS (`Drama 3` oder `Qwen3-TTS`) per HTTP SSE (`/v1/audio/speech`, `pcm_s16le`). **Drei gecastete deutsche B2B-Vertriebsstimmen (`~/drama3/voices/{laura,lukas,jonas}-de.wav`, ~3,0–3,15 s):** *Laura · Warm & Souverän* (Standard, warme weibliche Bruststimme mit leichtem Lächeln), *Lukas · Warm & Locker* (entspannter männlicher Gründer-Ton) und *Jonas · Tief & Ruhig* (souveräner Bariton) – automatisch über `voice_preset` + kurzes Drama-3-Regietag `[calm, warm]` (ohne Murmel-Artefakte) und `reference_cache_slots` (0 ms Re-Encoding, **~430–560 ms TTFA / 0,58–0,61× RTF**) gesteuert. Satz-Splitting trennt sauber an Satzenden (`.!?`).
  - **CPU:** `audiocpp_server` (Port 8036) für `nemotron-asr` + `smart-turn`.
  - **Persistente Telefon-Sitzung (`action: "session"`) & KV-Cache-Anker (`warmup`):** Beim Klick auf *Anruf simulieren* öffnet `PhoneSessionClient` **eine** offene SSH-JSONL-Verbindung für den gesamten Anruf (0 ms SSH-/Python-Startzeit je Zug, sofortiger Barge-In-Abbruch via `cmd: "cancel"` ohne Verbindungsabbau) und wärmt Stratas KV-Cache mit dem Systemprompt vor. Jede Sprachäußerung läuft in einem Schritt (`cmd: "converse"`: Smart Turn → Nemotron ASR → `transcript` → Strata ohne Reasoning → Drama 3 mit gecachter Stimme).
  - Parallelstart aller Komponenten in **~51 s**, automatischer Leerlauf- & 91-°C-Temperatur-Stopp nach 15 min; beim Wechsel zu 3-Karten-LLM stoppt der Worker eigene Sprach-/Telefon-Server automatisch.
- **macOS-App (`SpeechStudio.swift`, `SpeechToolView.swift`, `PhoneCallStudio.swift`, `LiveKitPhoneStudio.swift`, `PhoneCallView.swift`):**
  - Tab **„Sprache“**: Live-Streaming-Wiedergabe (`AVAudioEngine` + `AVAudioPlayerNode`), Regie-Tags (`[laughs]`, `[sighs]`, `[whisper]`, `<|speaker:0|>`), Voice Cloning (WAV/M4A/MP3-Konvertierung), Ablage in `~/Music/StudioPortal-Sprache` (in Bibliothek & Mac-Sync integriert).
  - Tab **„Telefon-Test“** mit Umschalter **„LiveKit Agent“** *(Standard)* vs. **„Klassisch (Backup)“**:
    - **LiveKit Agent (`LiveKitPhoneStudio.swift`, `src/livekit_phone_agent.py`, `src/livekit_web_bridge.py`):** Lokaler `livekit-server` (`127.0.0.1:7880`, Homebrew `livekit`) + isolierte Python-3.12-Venv (`~/Library/Application Support/StudioPortal/livekit-venv`, `livekit-agents 1.8.13`, `silero`, `openai`, `elevenlabs`, `deepgram`) + eingebettete WebRTC-Oberfläche (`WKWebView` über `127.0.0.1:7891` mit echtem WebRTC-AEC/NS/AGC, Silero VAD, `resume_false_interruption` und „Im Browser öffnen“). Vier umschaltbare Profile: **100 % Lokal (`gpu`)** über `phone/session` (`llm_stream`/`tts_stream`/`listen`), **Hybrid (`gpu` Qwen-LLM + ElevenLabs-Stimme)**, **Cloud (`ElevenLabs + OpenAI`)** und **Cloud (`OpenAI Realtime`, Audio→Audio)**. API-Schlüssel bleiben strikt lokal unter `~/Library/Application Support/StudioPortal/livekit-keys.json` (`0600`).
    - **Klassisch (Backup) (`PhoneCallStudio.swift`):** Bisherige native Swift-`AVAudioEngine`-/`VoiceProcessingIO`-Pipeline bleibt vollständig als umschaltbares Backup erhalten. Aufzeichnungen beider Modi landen unter `~/Music/StudioPortal-Sprache/Anrufe/`.
  - CLI/MCP: `studioportal speech …`, `studioportal phone status|start|stop`, MCP `create_speech`, `speech`, `phone`, `guide topic=sprache|telefon`.

## 4. Regeln, die immer gelten
- Fremde Jobs nie beenden; Blender und fremde GPU-Jobs haben Vorrang.
- Keine Änderungen an Systemdiensten, den `mi50-*`-Diensten oder Skripten/Projekten anderer (z. B. `h3.sh`,
  `~/hunyuan3d-2mv`, `~/blender-mi50`, `~/blender-live`, Dateien anderer Agenten). Neues nur unter `~/.local/share/3d-modelle-app`.
- Auf dem GPU-Server nur eigene Dateien löschen.
- Lizenzen: KI-Musik bei Veröffentlichung kennzeichnen. Fish Audio Drama 3 (Fish Audio Community License v1.0, „Built with Fish Audio“): frei für Forschung/Privat & kommerziell unter 500.000 US-$/Jahr, kein gehosteter TTS-/Cloning-API-Dienst für Dritte, kein Voice Cloning realer Personen ohne Einwilligung. MiniMax H3 (Bild/Video): nur privat, nicht in der EU veröffentlichen,
  nicht für Werbung. Hunyuan3D-Omni / -2mv (Tencent-Community-Lizenz): gilt nicht in EU, UK, Südkorea – nur privat.

## 5. So wird geändert und ausgerollt
1. Code in `src/` ändern. Python-Teile für den GPU-Server: `gpu_worker.py`, `gpu_broker.py`, `prepare_views.py`,
   `blender_session.py`, `studio_figur.py`, `studio_helfer.py`, `omni_figur.py` (Liste in `setup_gpu.py`).
2. Mit `./build.sh` in ein leeres Ziel bauen. Nach der ersten Einrichtung aktualisiert
   `python3 setup_gpu.py --files-only` die Worker-Dateien.
3. Die App nach `~/Applications/StudioPortal.app` kopieren und neu starten.
4. Bei Schnittstellenänderungen die jeweiligen Abschnitte aktualisieren.
5. **Tests**: `python3 -I tests/test_worker.py` (Worker + Broker auf einem Testserver, ohne GPU, ~25 s),
   `python3 -I tests/test_agent.py` (CLI prüft Parameter vor dem Versand, < 1 s), `python3 -I tests/test_compaction.py`
   (Auto-Compact des Mac-Chats, ~2 s), `python3 -I tests/test_photo_folder.py` (Arbeitsordner-Helfer, Datum, rekursiv),
   `python3 -I tests/test_chat_archive.py` (Pi-Modus und bestehende Chat-Archive),
   `node --test tests/test_photo_save.mjs` (Unterordner für PhotoCraft-Speicherpfade, begrenzt auf den Ergebnisordner),
   `python3 -I tests/test_pi_steer.py` (echtes Pi mit Fake-Modell: Steuern, Stopp + Weiter, verspätete Nachricht, /compact, Rückfrage im Modus „Fragen“ inkl.
   „Nein, stattdessen“, ~8 s), `python3 -I tests/test_command_rules.py` (Freigabe-Regeln je Programm, ~2 s), `python3 -I tests/test_checkpoints.py` (alte Arbeitsstände in den Papierkorb, ~2 s; legt eine Testdatei in den Papierkorb), `tests/run_blender_tests.sh`
   (Figurtest in Blender auf dem GPU-Server: `mensch` + `bvh_laden` mit CMU-Referenzclip, Füße/Hüfte/Laufrichtung; `--lang` +
   `auto_rig`, ~10 min CPU).
   Änderungen am Chat, Pi oder PhotoCraft zusätzlich im sichtbaren StudioPortal-Fenster mit Qwen prüfen.
   Bei Schreibvorgängen die erzeugte Datei unabhängig von der Modellantwort kontrollieren.
6. Zugangsdaten nur auf dem jeweiligen Rechner hinterlegen. Die Serverkomponenten für Gateway, 3D-Modelle,
   Figuren und Blender stehen unter `server/`. Installationsschritte und Platzhalter beschreibt
   [LIESMICH-ZUERST.md](LIESMICH-ZUERST.md).
