# PlaudeReverse

Vývojová dokumentace a testovací nástroje k původnímu **PLAUD Note Pro PN0300 s profilem 883, firmwarem V1.1.6 a oznámeným protokolem P22**.

- [Technická dokumentace po kapitolách](research/883/kapitoly/README.md) pokrývá zařízení, BLE, USB, firmware, SDK, klienty a možnosti offline práce.
- [Audit historie výzkumu](research/883/historie-vyzkumu.md) ukazuje, kde jsou dřívější výsledky doložené a co se při srovnání doplnilo.
- [Matice zjištění](research/883/matice-883.csv) a [deník měření](research/883/mereni.csv) obsahují odkazy na podklady a výsledky.
- [Zkušební skripty a výstupy](research/883/tests/) obsahují izolované kontroly kódu a měření.
- [Podklady a fotografie hardwaru PN0300](research/PN0300/README.md) obsahují úplné dokumenty a detailní snímky laboratorního vzorku.

Už spárovaná Plaud Mobile na testovaném kusu převzala čerstvý klip bez internetu a přehrála ho po restartu aplikace s vypnutým Bluetooth. Samostatný offline export a kompletní přenos nezávislým autorizovaným klientem zatím na tomto kusu nebyly ověřené.

## Místní práce

Přehled lze otevřít přímo z `research/883/index.html`. Po úpravě dokumentace se znovu sestaví pomocí Pythonu a balíku Markdown.

```sh
python3 -m pip install Markdown
python3 research/883/build_report.py
```

Skripty závislé na Bluetooth nebo USB spouštějte nad vlastním přístrojem se souhlasem vlastníka. Požadavky jednotlivých testů jsou uvedené u příslušných kapitol. Práce s veřejnými šablonami SDK může vyžadovat autorizovaný partnerský účet. Projekt je nezávislý na společnosti PLAUD.
