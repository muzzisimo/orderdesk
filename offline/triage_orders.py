"""Triage Order Desk offline: legge le mail da Outlook via MAPI, processa gli Order Form PDF,
scrive il report e crea le bozze di risposta. Nessuna connessione internet richiesta.

Uso:
  python triage_orders.py poll [--max 10] [--dry-run]
  python triage_orders.py file <percorso.pdf> [--dry-run]
"""

import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from orderdesk_core import (  # noqa: E402
    build_report,
    compute_license_params,
    load_registry,
    save_registry,
    validate_order,
)
from parse_order_form import parse_order_form  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(BASE_DIR, "state")
INBOX_DIR = os.path.join(BASE_DIR, "ordini_in_arrivo")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
REGISTRY_PATH = os.path.join(STATE_DIR, "registry.json")


def _ensure_dirs():
    for d in (STATE_DIR, INBOX_DIR, OUTPUT_DIR):
        os.makedirs(d, exist_ok=True)


def fetch_new_order_pdfs(max_messages, registry):
    """Legge la inbox di Outlook via MAPI e salva gli allegati PDF non ancora processati."""
    import win32com.client

    outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
    inbox = outlook.GetDefaultFolder(6)
    processed = set(registry.get("processed_message_ids", []))
    saved = []
    for msg in inbox.Items:
        entry_id = msg.EntryID
        if entry_id in processed:
            continue
        has_pdf = False
        for i in range(1, msg.Attachments.Count + 1):
            att = msg.Attachments.Item(i)
            if att.FileName.lower().endswith(".pdf"):
                has_pdf = True
                path = os.path.join(INBOX_DIR, f"{entry_id[:40]}_{att.FileName}")
                att.SaveAsFile(path)
                saved.append({
                    "message_id": entry_id,
                    "from": msg.SenderEmailAddress,
                    "subject": msg.Subject,
                    "pdf_path": path,
                })
        registry.setdefault("processed_message_ids", []).append(entry_id)
        if len(saved) >= max_messages:
            break
    return saved


def create_reply_draft(from_addr, subject, body):
    """Crea una bozza di risposta in Outlook (da rivedere e inviare a mano)."""
    import win32com.client

    outlook_app = win32com.client.Dispatch("Outlook.Application")
    mail = outlook_app.CreateItem(0)
    mail.To = from_addr
    mail.CC = "orderdesk@primeur.com"
    mail.Subject = f"R: {subject}"
    mail.Body = body
    mail.Save()


def process_pdf(pdf_path, sender, subject, registry, now, dry_run):
    order = parse_order_form(pdf_path)
    validation = validate_order(order, now)
    license_params = None
    if validation["valid"] and (order.get("licence") or "").strip().upper() == "Y":
        license_params = compute_license_params(order, registry, now)
    report = build_report(sender, subject, order, validation, license_params, dry_run)
    return order, validation, license_params, report


def main():
    parser = argparse.ArgumentParser(description="Triage Order Desk offline")
    sub = parser.add_subparsers(dest="command", required=True)
    p_poll = sub.add_parser("poll", help="leggi le nuove mail da Outlook via MAPI")
    p_poll.add_argument("--max", type=int, default=10)
    p_file = sub.add_parser("file", help="processa un singolo PDF")
    p_file.add_argument("pdf")
    for p in (p_poll, p_file):
        p.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    _ensure_dirs()
    registry = load_registry(REGISTRY_PATH)
    now = datetime.now()
    results = []

    if args.command == "poll":
        orders = fetch_new_order_pdfs(args.max, registry)
        for o in orders:
            order, validation, license_params, report = process_pdf(
                o["pdf_path"], o["from"], o["subject"], registry, now, args.dry_run
            )
            results.append({"message_id": o["message_id"], "subject": o["subject"], "report": report, **validation})
            if not args.dry_run and not validation["valid"]:
                body = "\n".join(f"- {e}" for e in validation["errors"])
                try:
                    create_reply_draft(o["from"], o["subject"], f"Ciao, l'ordine non e' evadibile perche':\n{body}\nPuoi rifare l'ordine correggendo quanto indicato. Grazie.")
                except Exception as exc:
                    print(f"ATTENZIONE: bozza non creata per {o['subject']}: {exc}", file=sys.stderr)
    else:
        order, validation, license_params, report = process_pdf(
            args.pdf, "", os.path.basename(args.pdf), registry, now, args.dry_run
        )
        results.append({"message_id": args.pdf, "subject": os.path.basename(args.pdf), "report": report, **validation})

    if not args.dry_run:
        save_registry(REGISTRY_PATH, registry)

    stamp = now.strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(OUTPUT_DIR, f"report_{stamp}.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# Report triage {stamp}\n\n")
        for r in results:
            f.write(f"## {r['subject']}\n\n{r['report']}\n\n---\n\n")
    summary = {
        "stamp": stamp,
        "processed": len(results),
        "valid": sum(1 for r in results if r["valid"]),
        "invalid": sum(1 for r in results if not r["valid"]),
        "report_file": out_path,
        "results": [{k: v for k, v in r.items() if k != "report"} for r in results],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
