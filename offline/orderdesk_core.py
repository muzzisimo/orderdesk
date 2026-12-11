"""Logica di triage Order Desk offline e self-contained (nessuna dipendenza esterna)."""

import json
import re
from datetime import datetime, timedelta

VALID_CRM_CODES = {
    "SPBMFT",
    "SPOP25",
    "SOPO25",
    "SPOCPE",
    "SPDMZG",
    "SPDMZA",
    "SPCONS",
    "SPSAPI",
    "SPOCCD",
    "SPTAS2",
    "SPOFTP",
    "SPBM11",
    "AILIFM",
    "SPBM50",
    "SPAESA",
    "SPCL40",
}

ONLY_SOFTWARE_CODES = {"AILIFM", "SPBM50", "SPSAPI", "SPCL30", "SPPR4P"}

CRM_TO_FEATURES = {
    "SPBMFT": {
        "transports": [(14, 16), (16, 21)],
        "extensions": [(30, 30), (12, 11), (4, 4), (5, 5), (14, 14), (22, 22), (36, 36)],
    },
    "SPOP25": {"transports": [], "extensions": [(9, 9)]},
    "SOPO25": {"transports": [], "extensions": [(9, 9)]},
    "SPOCPE": {"transports": [(13, 15)], "extensions": [(29, 29)]},
    "SPDMZG": {"transports": [], "extensions": [(25, 25)]},
    "SPDMZA": {"transports": [(14, 14)], "extensions": [(24, 24)]},
    "SPOCCD": {"transports": [(4, 4)], "extensions": [(17, 17)]},
    "SPTAS2": {"transports": [(12, 14)], "extensions": [(28, 28)]},
    "SPOFTP": {"transports": [(15, 20)], "extensions": [(34, 34)]},
    "SPBM11": {"transports": [], "extensions": [(5, 3)]},
    "SPCONS": {"transports": [], "extensions": []},
    "SPCL40": {"transports": [], "extensions": []},
    "SPSAPI": {"transports": [], "extensions": []},
    "SPBM50": {"transports": [], "extensions": []},
    "AILIFM": {"transports": [], "extensions": []},
    "SPAESA": {"transports": [], "extensions": []},
}

DEFAULT_EXTENSIONS = [(1, 12), (2, 13)]
DEFAULT_MAX_DIR_NODES = 1024
DEFAULT_MAX_IND_NODES = 512
DEFAULT_MAX_EXT_NODES = 264


def parse_date(text):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def validate_order(order, now=None):
    now = now or datetime.now()
    errors = []
    warnings = []

    software = (order.get("software") or "").strip().upper()
    licence = (order.get("licence") or "").strip().upper()

    if software == "N" and licence == "N":
        errors.append("SOFTWARE=N e LICENCE=N: ordine non valido, da rifare")

    for product in order.get("products", []):
        code = product.get("code", "").strip().upper()
        if code not in VALID_CRM_CODES:
            errors.append(f"Codice '{code}' non presente nella colonna CRM Code valida: ordine da rifare")
        elif not code.startswith("SP") and code not in {"AILIFM", "WMQFTE"}:
            warnings.append(f"Codice '{code}' con prefisso non SP: verificare che non sia di un altro prodotto")

    if not any(p.get("code", "").strip().upper() == "SPBMFT" for p in order.get("products", [])):
        warnings.append("Codice SPBMFT assente: verificare il tipo di ordine (solo optional/rinnovo/licenza base)")

    if licence == "Y":
        raw = (order.get("cpu_id_raw") or "").strip()
        macs = [m.strip().upper() for m in order.get("mac_addresses", []) if m.strip()]
        if not macs or "INVARIATO" in raw.upper():
            errors.append("MAC address assente o 'mac invariato': ordine da rifare con MAC esplicito")
        if len(macs) > 8:
            errors.append(f"Piu' di 8 MAC ({len(macs)}): non ammissibile")
        if len(macs) > 1 and "cluster" not in (order.get("notes") or "").lower():
            errors.append("Multi-MAC non cluster senza motivazione nelle NOTE e senza autorizzazione del Responsabile Order Desk")
        for mac in macs:
            if not re.fullmatch(r"([0-9A-F]{2}-){5}[0-9A-F]{2}", mac):
                errors.append(f"MAC '{mac}' non nel formato 6 coppie hex maiuscole separate da '-'")

        if order.get("expiration_date"):
            exp = parse_date(order["expiration_date"])
            order_date = parse_date(order.get("date", ""))
            if exp is not None and order_date is not None and exp <= order_date:
                errors.append("EXPIRATION DATE non successiva alla data dell'ordine")
            if not (order.get("notes") or "").strip():
                errors.append("Licenza temporanea senza motivo nelle NOTE FOR ORDER DESK: da rifare")

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


def compute_license_params(order, registry, now=None):
    now = now or datetime.now()
    codes = [p.get("code", "").strip().upper() for p in order.get("products", [])]
    transports = set()
    extensions = set(DEFAULT_EXTENSIONS)
    for code in codes:
        features = CRM_TO_FEATURES.get(code)
        if features is None or code in ONLY_SOFTWARE_CODES:
            continue
        transports.update(features["transports"])
        extensions.update(features["extensions"])

    if "SPDMZA" in codes and "SPBMFT" not in codes:
        serial = f"SpDmz{now:%Y%m%d}"
        product = "DMZ Agent"
    elif "SPCL40" in codes:
        serial = f"SpCL{now:%Y%m%d}"
        product = "Client Light"
    elif "SPCONS" in codes:
        serial = f"SpzMC{now:%Y%m%d}"
        product = "Management Console"
    else:
        prefix = "SpzM"
        day_key = f"{prefix}_{now:%Y%m%d}"
        nxt = int(registry.get(day_key, 0)) + 1
        registry[day_key] = nxt
        serial = f"{prefix}{now:%Y%m%d}{nxt:03d}"
        product = "Spazio MFT/S"

    if order.get("expiration_date"):
        exp = parse_date(order["expiration_date"])
        expiration = exp.strftime("%Y-%m-%d") if exp else ""
    else:
        expiration = (now + timedelta(days=50 * 365)).strftime("%Y-%m-%d")

    conn = next((p.get("conn") for p in order.get("products", []) if p.get("conn") is not None), None)
    if conn is None or conn == 1024:
        max_dir, max_ind, max_ext = DEFAULT_MAX_DIR_NODES, DEFAULT_MAX_IND_NODES, DEFAULT_MAX_EXT_NODES
        conn_out = None
    else:
        max_dir = max_ind = max_ext = conn
        conn_out = conn

    notes = (order.get("notes") or "").lower()
    template = "2.5.x" if re.search(r"2\.5\.\d", notes) else "2.7"

    return {
        "serial_number": serial,
        "product": product,
        "customer": order.get("company_name", ""),
        "primis_code": order.get("primis_code", ""),
        "expiration": expiration,
        "conn": conn_out,
        "max_dir_nodes": max_dir,
        "max_ind_nodes": max_ind,
        "max_ext_nodes": max_ext,
        "transports": sorted(f"Transport{s}={v}" for s, v in transports),
        "extensions": sorted(f"Ext{s}={v}" for s, v in extensions),
        "template_version": template,
        "delivery": "mail" if product.startswith("Spazio") else "box",
    }


def build_report(email_from, email_subject, order, validation, license_params, dry_run):
    lines = [
        "# Order Desk Triage",
        f"- Da: {email_from}",
        f"- Oggetto: {email_subject}",
        f"- Cliente: {order.get('company_name','')}",
        f"- Primis Code: {order.get('primis_code','')} / Deal Code: {order.get('deal_code','')} / Data: {order.get('date','')}",
        f"- SOFTWARE={order.get('software','')} LICENCE={order.get('licence','')}",
        "",
    ]
    if not validation["valid"]:
        lines.append("## Esito: ORDINE NON VALIDO (da rifare)")
        lines.append("")
        lines.extend(f"- {e}" for e in validation["errors"])
        lines.append("")
        lines.append("### Bozza di reply to all per il commerciale")
        lines.append("```")
        lines.append("Ciao, l'ordine non e' evadibile perche':")
        lines.extend(f"- {e}" for e in validation["errors"])
        lines.append(" Puoi rifare l'ordine correggendo quanto indicato. Grazie.")
        lines.append("```")
    else:
        lines.append("## Esito: ORDINE VALIDO")
        if validation["warnings"]:
            lines.append("")
            lines.append("Attenzione:")
            lines.extend(f"- {w}" for w in validation["warnings"])
        if license_params is not None:
            lines.append("")
            lines.append("## Parametri per il License Editor")
            lines.append("")
            lines.append(f"- Prodotto: {license_params['product']}")
            lines.append(f"- Serial number: `{license_params['serial_number']}`")
            lines.append(f"- Customer: {license_params['customer']}")
            lines.append(f"- Primis Code (tab Limits): {license_params['primis_code']}")
            lines.append(f"- Expiration: {license_params['expiration']}")
            lines.append(
                f"- Limiti: MaxDirNodes={license_params['max_dir_nodes']}, MaxIndNodes={license_params['max_ind_nodes']}, MaxExtNodes={license_params['max_ext_nodes']}"
            )
            lines.append(f"- Template: {license_params['template_version']}")
            t = ", ".join(license_params["transports"]) if license_params["transports"] else "(solo il primo, Spazio, non si tocca)"
            lines.append(f"- Trasporti: {t}")
            lines.append(f"- Estensioni: {', '.join(license_params['extensions'])}")
            lines.append(f"- Consegna: {license_params['delivery']}")
        elif (order.get("licence") or "").strip().upper() != "Y":
            lines.append("")
            lines.append("Nessuna licenza da generare (LICENCE=N): solo software.")
    if dry_run:
        lines.append("")
        lines.append("(dry_run: il registro non e' stato aggiornato)")
    return "\n".join(lines)


def load_registry(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_registry(path, registry):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2, ensure_ascii=False)
