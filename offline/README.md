# Order Desk Triage — versione offline

Script Python standalone che girano sul tuo PC Windows (con Outlook installato), **senza connessione internet** e senza Mistral Cloud.

## Cosa fanno

- `triage_orders.py poll` — legge la casella di Outlook via MAPI (pywin32), salva gli allegati PDF degli ordini non ancora processati, li parsa, valida l'ordine, calcola i parametri per il License Editor, scrive un report in `output/` e (se l'ordine è invalido) crea una **bozza** di reply in Outlook da rivedere e inviare a mano.
- `triage_orders.py file <pdf>` — processa un singolo PDF.
- `--dry-run` — non aggiorna il registro e non crea bozze.

## Requisiti

- Windows con Outlook installato e profilo MAPI configurato
- Python 3.12+
- `pip install -r requirements.txt` (pywin32 serve solo su Windows)

## Struttura

- `orderdesk_core.py` — regole di validazione, mappatura Feature Code → Transport/Extension, calcolo serial number e parametri (registro in `state/registry.json`)
- `parse_order_form.py` — estrazione testo PDF (pdfplumber) e parsing a regole delle 6 sezioni dell'Order Form
- `triage_orders.py` — pipeline completa (MAPI → PDF → report → bozza)
- `tests/test_offline.py` — test offline

## Test

```
pip install -r requirements.txt reportlab pytest
python -m pytest tests/test_offline.py -q
```

## Limiti rispetto alla versione cloud

- Niente LLM/OCR cloud: il parsing è a regole (l'Order Form ha struttura fissa a tabelle, quindi funziona; un PDF scannerizzato come immagine non è leggibile senza OCR locale).
- Le bozze mail vengono create in Outlook ma **mai inviate in automatico**.
