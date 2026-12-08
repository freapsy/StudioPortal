# LLM- & MI50-Benchmark-Log (Strata auf 3x AMD Instinct MI50)

Stand: 01.12.2026

Diese Datei ist das zentrale Experiment- und Benchmark-Protokoll für den lokalen LLM-Betrieb (**Qwen 3.8 Flash Next** auf **3x AMD Instinct MI50 32 GB, `gfx906`**) im StudioPortal-Repo. Sie gilt für Menschen und Agenten auf allen Rechnern (Mac mini, MacBook, `bigki`).

**Pflichtregel vor jeder LLM-/Strata-Optimierung:**
1. Zuerst Abschnitt **4 (Getestet & verworfen)** lesen, damit bereits widerlegte Ideen, Flags oder Fremd-Engines nicht erneut probiert werden.
2. Jede neue Messung, Entscheidung oder verworfene Idee nach Abschluss direkt hier und in `~/llm/MI50-Strata/README.md` auf `bigki` eintragen.
3. Nach Kernel- oder Versionsänderungen immer bit-exakte Parität (`temperature=0`, `first_diff=-1`) prüfen und das Binary mit SHA256 einfrieren.

---

## 1. Aktiver Produktionsstand (seit 01.12.2026)

| Eigenschaft | Produktiver Wert |
|---|---|
| Modell | `orcarouter-qwen3.8-flash-next-uncensored-iq3_m` (Qwen 3.8 Flash Next, ~84 GB GGUF, `qwen4exp`) |
| Engine | **Strata `v0.2.23`** (`strata 0.1.70`) mit 13 portierten MI50-/`gfx906`-Commits (Worktree `~/llm/strata-v0223-mi50`, Branch `mi50-v0223`, Commit `db1560564`) |
| Eingefrorenes Binary | `~/llm/strata-mi50-optimiert/20261201-v0223-mi50/strata` (SHA256 `7a6cc345917fd4d14466b8f2cb633d922e41eaa281f9d7aee5c0391d0fddb806`) |
| Server-Verzeichnis (`cwd`) | `~/llm/strata-v0223-mi50/terminal` (Agent Prompt Reuse aus `v0.2.21` + nativer Anthropic-Endpunkt `/v1/messages`) |
| Profil & Rückweg | `~/llm/strata-v0.2.7-mi50/strata-orca-iq3_m-mi50.json` (Backup `v0.2.16`: `.bak-20261201-v0216`, Backup `v0.2.13.1`: `.bak-20261120-vor-v216-mtp1`) |
| Kontext & Modus | **262.144 Token** nativ (int8 KV-Cache, kein YaRN), Vision über CPU-Encoder aktiv, OpenAI-API + Anthropic `/v1/messages` auf Port 8080 |
| GPU-Aufteilung | 3-Stufen-Pipeline, `layer_split: "17,33"`, `--pipeline-windows 2`, `--spec 3`, **MTP-Drafter auf Mittelkarte GPU 1 (`STRATA_MTP_STAGE=1`)** |
| Aktive Env-Flags | `STRATA_MTP_STAGE=1`, `STRATA_KEEP_WARM=40`, `STRATA_ATTN_MERGE_V2=1`, `STRATA_SIDE_MIXER=2`, `STRATA_QFUSE=1`, `STRATA_LFUSE=1`, `STRATA_SH_STREAM=1`, `STRATA_MMVF_ROWS=1` |
| Build-Flags (`gfx906`) | ROCm `7.14` (`~/.local/opt/rocm-gfx906-7.14`), `-DSTRATA_HIP_GFX906=ON -DSTRATA_BUILD_INKLING=OFF -DSTRATA_BUILD_INKLING2=OFF -DSTRATA_BUILD_HY4=OFF` |

---

## 2. Feste Hardware-Grenzen von `bigki`

Diese Grenzen sind physikalisch bzw. systembedingt und erklären, warum manche externe Benchmarks (z. B. MI100/xGMI oder 32-GiB-BAR0-Server-Boards) nicht übertragbar sind:

- **3x AMD Instinct MI50 32 GB (`gfx906` / Vega 20):** 60 CUs, HBM2 ~750 bis 910 GB/s real, FP16 ~26 TFLOPS, **keine Matrix-/MFMA-Kerne** (keine Hardware-WMMA/BF16-MMA).
- **Kein PCIe-P2P (`hipDeviceCanAccessPeer == 0`):** Der Intel-i5-11600K-Root-Complex unterstützt kein GPU-zu-GPU-P2P; KFD-`p2p_links` sind leer. Jeder Kartenaustausch läuft über Host-RAM.
- **16-GiB-BAR0 statt 32-GiB-BAR0:** Alle drei MI50 (`03:00.0`, `06:00.0`, `0a:00.0`) melden 16 GiB BAR0. Engines, die 32 GiB Large-BAR0 plus P2P für `TP=2`/`TP=3` voraussetzen, laufen hier nicht.
- **OCuLink auf PCIe Gen3 fixiert:** Die dritte Karte läuft über OCuLink stabil auf Gen3 (`mi50-oculink-gen3`; Gen4 erzeugte Empfangsfehler).
- **150-W-Leistungslimit & Thermik:** Alle drei Karten laufen fest auf 150 W (`mi50-*-safe-profile`) mit eigenen Lüfterkurven und 91-°C-/95-°C-Thermal-Guard. Mehr Watt (220 W getestet) brachte nur ~1 %.
- **Taktregler-Falle (`amdgpu auto`):** Eine wartende Pipeline-Stufe fällt in ~1 ms auf 925 MHz ab. `STRATA_KEEP_WARM=40` (pausiert automatisch ab 80 °C) verhindert diesen Einbruch.
- **Echter Engpass ist Kernel-Latenz, nicht HBM-Bandbreite:** Bei 1 Token (T1) braucht Stufe 0 ~285 us je GDN-Schicht und ~395 us je Attention-Schicht (Bandbreiten-Untergrenze ~40 us). Große Gewinne entstehen primär durch weniger Kernel-Launches (Fusion) oder Parallelität, nicht durch isolierte Bandbreiten-Tricks.

---

## 3. Verifizierter Messverlauf

### 3.1 Langzeit-Entwicklung (Standard-10k-Bench auf 3x MI50)

| Datum | Stand | Code | Prosa | long10k | 10k-Prompt | Anmerkung |
|---|---|---:|---:|---:|---:|---|
| 10.11.2026 | 2 Karten (`f27`) | 115,0 t/s | 74,0 t/s | 83,0 t/s | k. A. | Ausgangsbasis vor 3. Karte |
| 10.11.2026 | 3 Karten ohne Keep-Warm | 121,0 t/s | 76,1 t/s | 87,3 t/s | k. A. | Taktregler bremst wartende Stufe |
| 10.11.2026 | 3 Karten `v0.2.13.1` + `KEEP_WARM=40` | 131,8 t/s | 84,9 t/s | 94,7 t/s | k. A. | Erster stabiler 3-Karten-Stand |
| 18.11.2026 | `v0.2.15` `best1` (`SIDE_MIXER=2`, `QFUSE`, `LFUSE`, `SH_STREAM`) | 137,9 t/s | 88,3 t/s | 102,5 t/s | k. A. | Ohne Debug-Flags |
| 20.11.2026 | `v0.2.16` `mtp1` (`STRATA_MTP_STAGE=1`, Split `17,33`) | **140,0 t/s** | **89,7 t/s** | **~104,0 t/s** | **931 t/s** | Live über StudioPortal: Code ~149 t/s, Prosa ~101 t/s |

### 3.2 Upgrade-A/B `v0.2.16` vs. `v0.2.23` (01.12.2026)

Gemessen direkt auf 3x MI50 (`layer_split=17,33`, `--pipeline-windows 2`, `--spec 3`, `temperature=0`, 4 Prompts / 481 Token, **481/481 Token 100 % bit-identisch**, `first_diff=-1`, Spitzentemperaturen 55 bis 65 °C):

| Prompt | Metrik | `v0.2.16` | `v0.2.23` (aktiv) | Differenz |
|---|---|---:|---:|---:|
| Modell-Start | Ladezeit | 49,7 s | **48,6 s** | -1,1 s |
| `prose_de` (58 -> 128 tok) | Prefill / Decode | 61,8 / 69,7 t/s | 62,0 / 69,3 t/s | +0,3 % / -0,6 % |
| `code_edit` (330 -> 256 tok) | Prefill / Decode | 194,7 / 159,8 t/s | **224,6** / 159,0 t/s | **+15,4 %** / -0,5 % |
| `agent_t1` (1.910 -> 65 tok) | Prefill / Decode | 448,3 / 101,0 t/s | **470,1** / 100,1 t/s | **+4,9 %** / -0,9 % |
| `agent_t2_reuse` (1.915 -> 32 tok) | Prefill / Decode | 451,4 / 74,5 t/s | **469,1** / 73,6 t/s | **+3,9 %** / -1,2 % |

Zusätzliche Gewinne in `v0.2.23`: Agent Prompt Reuse (`terminal/serve/server.py` ab `v0.2.21`) und nativer Anthropic-Endpunkt `/v1/messages`.

### 3.3 Flag-Benchmark auf `v0.2.23` (01.12.2026, alle 100 % bit-identisch)

| Variante | Laden | `prose_de` Decode | `code_edit` Decode | `agent_t1` Decode | Entscheidung |
|---|---:|---:|---:|---:|---|
| **`v0.2.23` Basis (Standard)** | 48,6 s | **69,3 t/s** | 159,0 t/s (`acc=191/165`) | **100,1 t/s** | **Aktiv behalten** |
| `+ STRATA_GDN_SPLIT=1` | 48,6 s | 69,9 t/s | 156,1 t/s (-1,8 %) | 96,5 t/s (-3,6 %) | **Verworfen** |
| `+ --lookup-max-t 12` | 47,2 s | 67,4 t/s (-2,7 %) | **169,8 t/s (+6,8 %, `acc=207/185`)** | 97,3 t/s (-2,8 %) | **Trade-off (nicht Standard)** |
| `+ --lookup-chain 4` | 47,1 s | 66,8 t/s (-3,6 %) | 169,8 t/s (+6,8 %, `acc=207/185`) | 97,4 t/s (-2,7 %) | **Verworfen** |

---

## 4. Getestet & verworfen (nicht nochmal probieren!)

### 4.1 Externe Engines & andere Architekturen

| Projekt / Ansatz | Datum | Ergebnis & konkreter Grund gegen Einsatz auf `bigki` |
|---|---|---|
| **VegaJet `v0.1.2`** (`VelaguezSzpiech/vegajet`) | 01.12.2026 | **Komplett inkompatibel mit unserem Modell & Board:** (1) `models/qwen4exp` ist nur ein leerer Metadaten-Stub ohne GPU-Executor (GPU-Plugin unterstützt nur `Ornith-122B` / `qwen35moe`). (2) `TP=2`/`TP=3` verlangt 32-GiB-BAR0 und KFD-P2P (`bigki` hat 16-GiB-BAR0 und kein P2P). (3) Kein Expert-Caching/`--mmap-experts` für 84-GB-GGUF. (4) Server-Loop ohne Prefix-Cache, ohne Sampling (nur Greedy) und ohne Vision. **Einzelteile geprüft:** `VERIFY_FAST` (grouped expert weight reuse) hat Strata in `iq_kernels.cu` bereits; `LumoTree`/Split-V-GDN (`STRATA_GDN_SPLIT=1`) war auf MI50 langsamer; `q4_dot8` gilt nur für Q4_K (VegaJets eigenes `SUB4_DOT8=q3` war -47 % und verlustbehaftet); Persistent Megakernel (`VEGAJET_MEGA=1`) war selbst in VegaJet -13 % langsamer; `/v1/messages` hat Strata `v0.2.23` bereits nativ; direkter KFD-Dispatch wäre ein kompletter Engine-Neubau gegen Stratas bestehende HIP Graphs (~1,5 us/Launch). |
| **`strata-split-3` (`TP=3` über Host-RAM auf `gfx906`)** | 19.11.2026 | Auf 3x MI50 portiert und von 100,6 auf **133,3 / 74,5 / 74,6 t/s** (10k-Prompt 475,1 t/s) hochoptimiert, bleibt aber wegen fehlendem PCIe-P2P (Host-RAM-Ring kostet ~8 ms/Schritt) deutlich hinter der 3-Stufen-Pipeline (140+ / 89+ / 104 t/s, 931 t/s Prompt). |
| **vLLM-MI100-Forks** | 11.2026 | Setzen MFMA-Kerne (CDNA / MI100) und xGMI voraus; auf Vega 20 (`gfx906`) nicht sinnvoll. |
| **DFlash2 seriell (`--spec 6`, `--draft-conf 0.35`)** | 19.11.2026 | Starke Code-Akzeptanz (4,57 tok/Fenster), aber serieller Verify ohne Pipeline & Keep-Warm bremst auf **101,9 / 60,5 / 66,6 t/s** ab. Gegen 3-Stufen-Pipeline nicht konkurrenzfähig. |

### 4.2 Strata-Flags, Splits & Hardware-Schalter (auf MI50 getestet)

| Schalter / Einstellung | Datum | Gemessener Effekt / Grund für Verwerfung |
|---|---|---|
| `STRATA_GDN_SPLIT=1` | 01.12.2026 | Auf `v0.2.23` langsamer (`code_edit` -1,8 %, `agent_t1` -3,6 %). |
| `--lookup-chain 4` | 01.12.2026 | Kostet -3,6 % auf deutscher Prosa und -2,7 % auf Agent-Prompts. |
| `--lookup-max-t 12` | 01.12.2026 | Reiner Coding-Trade-off (+6,8 % auf repetitivem Code, aber -2,7 % Prosa / -2,8 % Agent). Nicht als Standard aktiv. |
| `STRATA_PIPELINE_LAZY_CHAIN=1` | 19.11.2026 | Kostet -14 t/s auf Code (124,4 statt 138,8 t/s). |
| `STRATA_HIT_MIN=0.0` | 19.11.2026 | Schlechter auf Prosa (86,0) und long10k (95,8). |
| `layer_split=18,35` oder `20,34` | 18./19.11.2026 | Stufe 0 wird Flaschenhals (`18,35`: 130,3 / 81,5 t/s). **`17,33`** bleibt optimal. |
| `--spec 4` | 18.11.2026 | Langsamer (122,5 / 83,3 / 89,8 gegen 131,7 / 84,6 / 98,0). **`--spec 3`** bleibt optimal. |
| MTP-Q4 (`--mtp-draft-vocab` aus) | 18.11.2026 | MTP-Q4 langsamer (126,3 / 82,5); ohne `--mtp-draft-vocab` fällt Prosa von 88 auf 72 t/s. |
| `STRATA_GR_SPLIT=1` / `STRATA_HC_Q8=1` / `--prefill-pipe 1024` | 18.11.2026 | Andere Text-Hashes (nicht bit-identisch) und langsamer (`hc` ist latenz-, nicht bandbreitengebunden). |
| `Q6_PACKED`, `EXPERT_V2`, `B6_MMVQ_ROWS`, `STRATA_ATTN_LANECELL=1` | 18.11.2026 | Alle messbar langsamer auf `gfx906` (111,7 bis 122,6 t/s Code bzw. schlechteres long10k). |
| R9700- (`gfx12`) / Strix- (`gfx1151`) Defaults & Kleinschalter (`HC_UPMIX`, `SPEC_COST`, `FUSE_DECODE`, `FUSE_WAIT=2`, `GR_UP75`, `HC_PERSIST=1/3`, `FUSE_HEAD_GR`, `GU_SWIGLU`, `QSA_ROWS`, `ATTN_DAILY`, `GRAPH_PRIO`, `PLE_BATCH`, `TSUM`, `EXPDEC`, `SMALL_UNR`, `Q8_PFS`, `Q8_PACKED`, `Q32_G`) | 18.11.2026 | Alle innerhalb des Messrauschens (±0,3 %) ohne echten Gewinn. |
| Keep-Warm auf eigenem Stream / niedrige Stream-Priorität / `STRATA_MTP_STAGE0=1` | 11.2026 | Blockiert Drafter (Einbruch auf 3 bis 20 t/s) oder langsamer. |
| 220-W-Powercap / fixer HBM-Takt / `GPU_MAX_HW_QUEUES=24` | 11.2026 | Nur ~1 % Gewinn bei deutlich höherer Hitze/Lautstärke bzw. kein Effekt. |
| `rocprofv3` auf `bigki` | 11.2026 | Hängt zuverlässig (Signal-Interposition blockiert KFD-Doorbells). |

---

## 5. Verbleibende realistische Ideen (bewusst zurückgestellt)

Nur falls gezielt weiterer Entwicklungsaufwand für spürbare Code-Sprünge investiert werden soll:

1. **Zero-Tax Suffix-Automaton-Kaskade (Idee aus VegaJet `core/suffix_trie.hpp` + `spec_cascade.hpp`):** Bei deterministischem Suffix-Treffer (`degree == 1`, >= 4 Token) den GPU-MTP-Launch überspringen. Realistischer Nutzen in Strata: ca. **+5 bis +15 % ausschließlich auf stark repetitivem Code/JSON**, **0 % auf Prosa/Chat/neuem Code**, kleinerer Effekt als in VegaJet wegen Stratas parallelem `STRATA_MTP_STAGE=1`.
2. **Keep-Warm im Prefill / PLE-Gather-Optimierung / 3. Pipeline-Fenster (`ver_c`):** Engine-seitige C++/HIP-Umbauten mit moderatem Potenzial (+3 bis +8 %), hoher Testaufwand.
3. **2-Karten-Telefon-Profil (`~/drama3/strata-phone-2gpu.json`):** Läuft aktuell noch auf dem eingefrorenen `v0.2.16`-Binary; bei Bedarf separat auf `20261201-v0223-mi50/strata` nachziehen und per Live-Anruftest verifizieren.
