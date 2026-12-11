import re
from datetime import datetime, timedelta

from worker.workflows.orderdesk_data import (
    CRM_TO_FEATURES,
    DEFAULT_EXTENSIONS,
    DEFAULT_MAX_DIR_NODES,
    DEFAULT_MAX_EXT_NODES,
    DEFAULT_MAX_IND_NODES,
    ONLY_SOFTWARE_CODES,
    VALID_CRM_CODES,
)
from worker.workflows.orderdesk_models import (
    LicenseParams,
    OrderForm,
    ValidationResult,
)


def _parse_date(text: str) -> datetime | None:
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    return None


def validate_order(order: OrderForm, now: datetime) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    software = order.software.strip().upper()
    licence = order.licence.strip().upper()

    if software == "N" and licence == "N":
        errors.append("SOFTWARE=N e LICENCE=N: ordine non valido, da rifare")

    for product in order.products:
        code = product.code.strip().upper()
        if code not in VALID_CRM_CODES:
            errors.append(
                f"Codice '{code}' non presente nella colonna CRM Code valida: ordine da rifare"
            )
        elif not code.startswith("SP") and code not in {"AILIFM", "WMQFTE"}:
            warnings.append(
                f"Codice '{code}' con prefisso non SP: verificare che non sia di un altro prodotto"
            )

    if not any(p.code.strip().upper() == "SPBMFT" for p in order.products):
        warnings.append(
            "Codice SPBMFT assente: verificare il tipo di ordine (solo optional/rinnovo/licenza base)"
        )

    if licence == "Y":
        raw = (order.cpu_id_raw or "").strip()
        macs = [m.strip().upper() for m in order.mac_addresses if m.strip()]
        if not macs or "INVARIATO" in raw.upper():
            errors.append(
                "MAC address assente o 'mac invariato': ordine da rifare con MAC esplicito"
            )
        if len(macs) > 8:
            errors.append(f"Piu' di 8 MAC ({len(macs)}): non ammissibile")
        if len(macs) > 1:
            notes = (order.notes or "").lower()
            if "cluster" not in notes:
                errors.append(
                    "Multi-MAC non cluster senza motivazione nelle NOTE e senza autorizzazione del Responsabile Order Desk"
                )
        if macs:
            for mac in macs:
                if not re.fullmatch(r"([0-9A-F]{2}-){5}[0-9A-F]{2}", mac):
                    errors.append(
                        f"MAC '{mac}' non nel formato 6 coppie hex maiuscole separate da '-'"
                    )

        if order.expiration_date:
            exp = _parse_date(order.expiration_date)
            order_date = _parse_date(order.date)
            if exp is not None and order_date is not None and exp <= order_date:
                errors.append("EXPIRATION DATE non successiva alla data dell'ordine")
            notes = (order.notes or "").strip()
            if not notes:
                errors.append(
                    "Licenza temporanea senza motivo nelle NOTE FOR ORDER DESK: da rifare"
                )

    return ValidationResult(valid=len(errors) == 0, errors=errors, warnings=warnings)


def compute_license_params(
    order: OrderForm, registry: dict, now: datetime
) -> LicenseParams:
    codes = [p.code.strip().upper() for p in order.products]
    transports: set[tuple[int, int]] = set()
    extensions: set[tuple[int, int]] = set(DEFAULT_EXTENSIONS)
    for code in codes:
        features = CRM_TO_FEATURES.get(code)
        if features is None or code in ONLY_SOFTWARE_CODES:
            continue
        transports.update(features["transports"])
        extensions.update(features["extensions"])

    if "SPDMZA" in codes and "SPBMFT" not in codes:
        prefix = "SpDmz"
        serial = f"{prefix}{now:%Y%m%d}"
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
        last = int(registry.get(day_key, 0))
        nxt = last + 1
        registry[day_key] = nxt
        serial = f"{prefix}{now:%Y%m%d}{nxt:03d}"
        product = "Spazio MFT/S"

    if order.expiration_date:
        exp = _parse_date(order.expiration_date)
        expiration = exp.strftime("%Y-%m-%d") if exp else ""
    else:
        expiration = (now + timedelta(days=50 * 365)).strftime("%Y-%m-%d")

    conn = next((p.conn for p in order.products if p.conn is not None), None)
    if conn is None or conn == 1024:
        max_dir, max_ind, max_ext = (
            DEFAULT_MAX_DIR_NODES,
            DEFAULT_MAX_IND_NODES,
            DEFAULT_MAX_EXT_NODES,
        )
        conn_out = None
    else:
        max_dir = max_ind = max_ext = conn
        conn_out = conn

    notes = (order.notes or "").lower()
    template = "2.5.x" if re.search(r"2\.5\.\d", notes) else "2.7"

    transports_str = sorted(f"Transport{slot}={value}" for slot, value in transports)
    extensions_str = sorted(f"Ext{slot}={value}" for slot, value in extensions)

    return LicenseParams(
        serial_number=serial,
        product=product,
        customer=order.company_name,
        primis_code=order.primis_code,
        expiration=expiration,
        conn=conn_out,
        max_dir_nodes=max_dir,
        max_ind_nodes=max_ind,
        max_ext_nodes=max_ext,
        transports=transports_str,
        extensions=extensions_str,
        template_version=template,
        delivery="mail" if product.startswith("Spazio") else "box",
    )


def build_report(
    email_from: str,
    email_subject: str,
    order: OrderForm,
    validation: ValidationResult,
    license_params: LicenseParams | None,
    dry_run: bool,
) -> str:
    lines = [
        "# Order Desk Triage",
        f"- Da: {email_from}",
        f"- Oggetto: {email_subject}",
        f"- Cliente: {order.company_name}",
        f"- Primis Code: {order.primis_code} / Deal Code: {order.deal_code} / Data: {order.date}",
        f"- SOFTWARE={order.software} LICENCE={order.licence}",
        "",
    ]
    if not validation.valid:
        lines.append("## Esito: ORDINE NON VALIDO (da rifare)")
        lines.append("")
        lines.extend(f"- {e}" for e in validation.errors)
        lines.append("")
        lines.append("### Bozza di reply to all per il commerciale")
        lines.append("")
        lines.append("```")
        lines.append("Ciao, l'ordine non e' evadibile perche':")
        lines.extend(f"- {e}" for e in validation.errors)
        lines.append(" Puoi rifare l'ordine correggendo quanto indicato. Grazie.")
        lines.append("```")
    else:
        lines.append("## Esito: ORDINE VALIDO")
        if validation.warnings:
            lines.append("")
            lines.append("Attenzione:")
            lines.extend(f"- {w}" for w in validation.warnings)
        if license_params is not None:
            lines.append("")
            lines.append("## Parametri per il License Editor")
            lines.append("")
            lines.append(f"- Prodotto: {license_params.product}")
            lines.append(f"- Serial number: `{license_params.serial_number}`")
            lines.append(f"- Customer: {license_params.customer}")
            lines.append(f"- Primis Code (tab Limits): {license_params.primis_code}")
            lines.append(f"- Expiration: {license_params.expiration}")
            lines.append(
                f"- Limiti: MaxDirNodes={license_params.max_dir_nodes}, MaxIndNodes={license_params.max_ind_nodes}, MaxExtNodes={license_params.max_ext_nodes}"
            )
            lines.append(f"- Template: {license_params.template_version}")
            lines.append(
                f"- Trasporti: {', '.join(license_params.transports) if license_params.transports else '(solo il primo, Spazio, non si tocca)'}"
            )
            lines.append(f"- Estensioni: {', '.join(license_params.extensions)}")
            lines.append(f"- Consegna: {license_params.delivery}")
        elif order.licence.strip().upper() != "Y":
            lines.append("")
            lines.append("Nessuna licenza da generare (LICENCE=N): solo software.")
    if dry_run:
        lines.append("")
        lines.append("(dry_run: il registro seriali non e' stato aggiornato)")
    return "\n".join(lines)


def message_id_from_graph_event(event: dict) -> str | None:
    import json as _json

    blob = _json.dumps(event)
    m = re.search(r"messages/([A-Za-z0-9%_\-\.=]+)", blob)
    return m.group(1) if m else None
