# Strata mit ROCm konfigurieren

Das Beispielprofil für Qwen 3.8 Flash Next IQ3_M nutzt drei gfx906-GPUs mit je 32 GB.
Die Einstellungen sind Ausgangswerte für eigene Messungen. Bei anderer Hardware müssen
Speicherbedarf, unterstützte Kernel und die Kommunikation zwischen Karten neu geprüft werden.

## Beispielprofil

- ROCm 7.14, CMake mit `-DSTRATA_HIP_GFX906=ON`. Der Worker erwartet eine separate Strata-Installation.
- Kontext bis 262.144 Token mit int8-KV-Cache. Bei Speicherknappheit den Kontext reduzieren.
- Drei Pipeline-Stufen mit `layer_split: "17,33"`, `--pipeline-windows 2` und `--spec 3`.
- `STRATA_MTP_STAGE=1` legt den MTP-Drafter auf die mittlere Karte.
- Optionale Schalter einzeln testen, sofern die Engine sie unterstützt:
  `STRATA_KEEP_WARM=40`, `STRATA_ATTN_MERGE_V2=1`, `STRATA_SIDE_MIXER=2`,
  `STRATA_QFUSE=1`, `STRATA_LFUSE=1`, `STRATA_SH_STREAM=1`, `STRATA_MMVF_ROWS=1`.

## Vergleichen

Modell, Quantisierung und Prompts konstant halten. Bei Temperatur 0 die erzeugten Token
vor und nach jeder Änderung vergleichen. Ladezeit, Prefill und Decode getrennt erfassen.
Code, Prosa und lange Eingaben separat prüfen, da die Wirkung eines Schalters vom Text abhängt.
Ohne Peer-to-Peer-Zugriff laufen Kartentransfers über den Host.

[Worker und Strata einrichten](../LIESMICH-ZUERST.md#56-strata)
