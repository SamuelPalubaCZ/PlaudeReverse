# Izolované testy profilu 883

Spuštěno 20. 12. 2026 na macOS. Vstupy jsou syntetické. Testy nevolají BLE, účet PLAUD ani síťová API. Skript nic nestahuje. Vyžaduje místní kopie sedmi projektů v přesných revizích podle [revize.csv](../revize.csv), se strukturou vlastník/repozitář, včetně velikosti písmen. Neprovádí build celých aplikací.

- maxx1337/offscribe
- byescaleira/plaud-bridge (revize vývojové větve)
- RemiPelloux/OpenPlod
- Nurozen/plaudio
- vkotios/plaud-local-assistant
- jeanmartina/meeting-rec-studio
- audiobridge-ai/recdock

Ve společném adresáři vedle složek vlastníků použít adresář jars s těmito Maven artefakty: org.jetbrains.kotlin kotlin-compiler-embeddable, kotlin-stdlib, kotlin-script-runtime, kotlin-test a kotlin-test-junit 1.9.24, kotlin-reflect 1.6.10, org.jetbrains.intellij.deps trove4j 1.0.20200330, org.jetbrains annotations 13.0, junit junit 4.13.2, org.hamcrest hamcrest-core 1.3. Použitá prostředí zahrnují Java 8, Swift, Node 26.8.2 a Python 3.15. Spouštět pouze s důvěryhodnými zdroji a bez dalších JAR v této složce.

Z kořene PlaudeReverse:

```sh
bash research/883/tests/run.sh /cesta/ke/zdrojum
```

[run.sh](run.sh) kontroluje SHA-256 konkrétních vstupů a sestaví vybrané části bez Gradlu a bez platformních závislostí. Dvě datové třídy Offscribe (DeviceRecording, TranscriptSegment) se přebírají po řádcích z původních zdrojů. Androidový test přebírá jen funkci advertisement a dva číselné pomocníky. Swift pracuje s původním parserem a jeho rozšířením Data. JavaScript načítá jedinou zkontrolovanou funkci TypeScriptu přes experimentální stripTypeScriptTypes. Python používá pouze vymezené bloky pro čtení oznámení ze tří projektů. Pro P22 se nepoužívají žádné reálné identifikátory vlastníka.

[Offscribe](Profile883.kt) · [Android](Android883.kt) · [Swift](Bridge883.swift) · [TypeScript](OpenPlod883.mjs) · [Python](Parsers883.py) · [Výstup](results.txt)

Výstup Offscribe uvádí případ, diagnostický výsledek, projekt, protokol, usesVerifiedProtocol. Dva řádky Swiftu uvádějí délku, model, verzi, protokol a isSupported. TypeScript uvádí projekt, protokol, příznak encrypted a přítomnost pole firmware. Poslední tři řádky jsou společné kontroly tří Python parserů. Doba běhu JUnit se může lišit. Při změně revize nejprve zkontrolovat rozsahy řádků a závislosti.

## Kontrola zvuku

Běh zahrnuje 98 testů JUnit, z toho 48 z původního auditu a 50 dalších pro OggOpusDemuxer, Pcm16Wav, WavReader a Waveform. Navíc [Playback883.kt](Playback883.kt) zpracuje třisekundový tón 445 Hz. Vyžaduje FFmpeg s lavfi a libopus. FFmpeg vyrobí Ogg a nezávisle z něj dekóduje WAV. Kotlin kontroluje obě větve zvlášť, včetně odmítnutí zkráceného Ogg. Počet paketů závisí na kodéru. Test nezahrnuje zařízení, převod plaud.bin ani nativní přehrávač.

## Srovnání čtyř kontrol Ogg

Aktuální běh navíc potřebuje sedmý projekt audiobridge-ai/recdock v revizi z revize.csv. [compare.sh](compare.sh) se spouští na konci run.sh a používá jeho pracovní adresář. Vstupy ověřuje inputs.sha256. [Compare883.kt](Compare883.kt) volá Offscribe. Swift používá OggValidator.duration z vývojové větve Plaud Bridge. TypeScript volá veřejnou funkci playableRecording RecDocku. Z Plaudio se v dočasné složce sestaví jen datové typy a funkce pro běžné Ogg. Žádné účty ani BLE.

Šest souborů vychází ze stejného třisekundového tónu. changed změní jeden bit na konci, cut zkrátí o 13 bajtů, duplicate zopakuje třetí stránku, gap vynechá čtvrtou, missingEnd vynechá celou poslední a full je kontrolní originál. Těchto 24 pozorování není zahrnuto v počtu 98 testů JUnit. Výpis FFmpeg počítá dekódované mono vzorky při 16 kHz. Počet u neúplných souborů může záviset na verzi kodeku a dělení na stránky. Výstup je srovnání, shoda rozhodnutí není podmínkou úspěchu.

## Samostatný běh bez zařízení

Z adresáře research/883 spustit `bash tests/offline/run.sh /cesta/ke/korenovemu-adresari`. Kořen obsahuje pouze potřebné maxx1337/offscribe v revizi 5bb1010 a jars podle seznamu výše. Skript kontroluje [vstupy](offline/inputs.sha256), vytváří dočasné výřezy parserů a používá JUnit. Síť, Bluetooth a účet nejsou potřeba. [Výstup](offline/results.txt) uvádí sedm skupin. Pět testů seznamu a přenosu je odvozeno z původních příkladů pro P20 změnou parametru na 22. Osm testů hlavičky používá nově vytvořená data bez zvukového obsahu. Zbývajících 26 testů jsou původní obecné kontroly. EccSessionTest a PlaudAudioV2Test nejsou součástí tohoto běhu.
