"""Parsing offline dell'Order Form PDF (struttura fissa a 6 sezioni) senza LLM."""

import re

import pdfplumber

LABEL_MAP = {
    "COMPANY NAME": "company_name",
    "PRIMIS CODE": "primis_code",
    "DEAL CODE": "deal_code",
    "DATE": "date",
    "REASON CODE": "reason_code",
    "SOFTWARE": "software",
    "LICENCE": "licence",
    "EXPIRATION DATE": "expiration_date",
    "REASON": "reason",
    "CPU-ID": "cpu_id_raw",
    "NUMBER": "cpu_id_raw",
}

OS_WORDS = ("linux", "windows", "aix", "solaris", "as400", "z/os", "zos", "hp-ux", "macos")


def extract_text(pdf_path):
    with pdfplumber.open(pdf_path) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages)


def _is_code(token):
    return bool(re.fullmatch(r"[A-Z0-9]{4,10}", token))


def _is_ip(token):
    return bool(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", token))


def _is_os(token):
    return token.lower().rstrip(".") in OS_WORDS or any(token.lower().startswith(o) for o in OS_WORDS)


def _clean_date(token):
    m = re.search(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", token)
    return m.group(0) if m else None


def parse_order_form_text(text):
    order = {
        "company_name": "",
        "primis_code": "",
        "deal_code": "",
        "date": "",
        "reason_code": None,
        "software": "",
        "licence": "",
        "expiration_date": None,
        "reason": None,
        "products": [],
        "mac_addresses": [],
        "cpu_id_raw": None,
        "notes": None,
    }
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    section = None
    section_headers = (
        "DISTRIBUTOR",
        "DELIVERY INFORMATION",
        "PRODUCT INFORMATION",
        "LICENCE INFORMATION",
        "LICENSE INFORMATION",
        "SHIPPING INFORMATION",
        "NOTE FOR ORDER DESK",
    )
    i = 0
    while i < len(lines):
        line = lines[i]
        upper = line.upper()

        if any(h in upper for h in section_headers):
            if "DISTRIBUTOR" in upper:
                section = "distributor"
            elif "DELIVERY INFORMATION" in upper:
                section = "delivery"
            elif "PRODUCT INFORMATION" in upper:
                section = "product"
            elif "LICENCE INFORMATION" in upper or "LICENSE INFORMATION" in upper:
                section = "licence"
            elif "SHIPPING INFORMATION" in upper:
                section = "shipping"
            elif "NOTE FOR ORDER DESK" in upper:
                section = "notes"
            i += 1
            continue
        if re.search(r"\bCODE\b.*\bDESCRIPTION\b", upper) or upper.startswith("CODE |"):
            section = "product"
            i += 1
            continue

        if section == "notes":
            collected = []
            while i < len(lines):
                l = lines[i]
                if any(k in l.upper() for k in ("DISTRIBUTOR", "DELIVERY INFORMATION", "SHIPPING INFORMATION")):
                    break
                collected.append(l)
                i += 1
            order["notes"] = " ".join(collected) if collected else None
            continue

        if section == "product":
            if "|" in line:
                cells = [c.strip() for c in line.split("|")]
                if cells and _is_code(cells[0]):
                    row = {"code": cells[0], "description": "", "os": None, "ip_address": None, "conn": None}
                    rest = cells[1:]
                    desc_parts = []
                    for c in rest:
                        if c == "":
                            continue
                        if row["conn"] is None and re.fullmatch(r"\d+", c):
                            row["conn"] = int(c)
                        elif row["os"] is None and _is_os(c):
                            row["os"] = c
                        elif row["ip_address"] is None and _is_ip(c):
                            row["ip_address"] = c
                        else:
                            desc_parts.append(c)
                    row["description"] = " ".join(desc_parts)
                    order["products"].append(row)
                i += 1
                continue
            tokens = line.split()
            if tokens and _is_code(tokens[0]) and len(tokens) > 1:
                row = {"code": tokens[0], "description": " ".join(tokens[1:]), "os": None, "ip_address": None, "conn": None}
                if re.fullmatch(r"\d+", tokens[-1]):
                    row["conn"] = int(tokens[-1])
                    row["description"] = " ".join(tokens[1:-1])
                order["products"].append(row)
                i += 1
                continue
            i += 1
            continue

        m = re.match(r"^([A-Z][A-Z /-]{2,}):?\s*(.*)$", line)
        if m:
            label = m.group(1).strip().rstrip(":")
            value = m.group(2).strip()
            if not value and i + 1 < len(lines):
                nxt = lines[i + 1]
                if not re.match(r"^[A-Z][A-Z /-]{2,}:", nxt):
                    value = nxt
                    i += 1
            key = LABEL_MAP.get(label)
            if key:
                if key == "cpu_id_raw":
                    if value:
                        order["cpu_id_raw"] = value
                        macs = re.findall(r"(?:[0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}", value)
                        order["mac_addresses"] = [x.upper() for x in macs]
                elif key in ("software", "licence"):
                    order[key] = value[:1].upper() if value else ""
                elif key == "expiration_date":
                    d = _clean_date(value)
                    order[key] = d
                elif key == "date":
                    order[key] = _clean_date(value) or value
                else:
                    order[key] = value or None
        i += 1

    if not order["mac_addresses"] and order.get("cpu_id_raw"):
        macs = re.findall(r"(?:[0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}", order["cpu_id_raw"])
        order["mac_addresses"] = [x.upper() for x in macs]

    return order


def parse_order_form(pdf_path):
    return parse_order_form_text(extract_text(pdf_path))
