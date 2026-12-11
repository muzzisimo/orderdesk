import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orderdesk_core import compute_license_params, load_registry, validate_order  # noqa: E402
from parse_order_form import parse_order_form, parse_order_form_text  # noqa: E402

NOW = datetime(2026, 12, 11, 12, 0, 0)

ORDER_FORM_LINES = [
    "DISTRIBUTOR",
    "COMPANY NAME : BNP Paribas Succursale Italia",
    "PRIMIS CODE : PIT020260119",
    "DEAL CODE : CM_202612_001",
    "DATE : 01/12/2026",
    "DELIVERY INFORMATION",
    "REASON CODE : L",
    "SOFTWARE : N",
    "LICENCE : Y",
    "REASON : Vendita",
    "PRODUCT INFORMATION",
    "CODE | DESCRIPTION | OS | IP-ADDRESS | #CONN.",
    "SPBMFT | Spazio MFT/S - Base Option | Linux 64 | | 50",
    "SPOP25 | Spazio FA&C Agent - Base | Linux 64 | | 50",
    "LICENCE INFORMATION",
    "CPU-ID : AA-BB-CC-DD-EE-FF",
    "SHIPPING INFORMATION",
    "NOTE FOR ORDER DESK",
]


def make_pdf(path, lines):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(path, pagesize=landscape(A4))
    y = 560
    for line in lines:
        c.drawString(40, y, line)
        y -= 16
    c.save()


def test_parse_order_form(tmp_path):
    pdf = tmp_path / "order.pdf"
    make_pdf(str(pdf), ORDER_FORM_LINES)
    order = parse_order_form(str(pdf))
    assert order["company_name"] == "BNP Paribas Succursale Italia"
    assert order["primis_code"] == "PIT020260119"
    assert order["deal_code"] == "CM_202612_001"
    assert order["date"] == "01/12/2026"
    assert order["software"] == "N"
    assert order["licence"] == "Y"
    assert order["mac_addresses"] == ["AA-BB-CC-DD-EE-FF"]
    codes = [p["code"] for p in order["products"]]
    assert codes == ["SPBMFT", "SPOP25"]
    assert order["products"][0]["conn"] == 50


def test_validate_and_compute(tmp_path):
    order = parse_order_form_text("\n".join(ORDER_FORM_LINES))
    validation = validate_order(order, NOW)
    assert validation["valid"], validation["errors"]
    registry = {}
    params = compute_license_params(order, registry, NOW)
    assert params["serial_number"] == "SpzM20261211001"
    assert params["max_dir_nodes"] == 50
    assert "Ext9=9" in params["extensions"]
    assert "Transport14=16" in params["transports"]
    assert params["template_version"] == "2.7"


def test_invalid_cases():
    base = "\n".join(ORDER_FORM_LINES)
    r = validate_order(parse_order_form_text(base.replace("LICENCE : Y", "LICENCE : N").replace("SOFTWARE : N", "SOFTWARE : N")), NOW)
    assert not r["valid"]
    r = validate_order(parse_order_form_text(base.replace("CPU-ID : AA-BB-CC-DD-EE-FF", "CPU-ID : mac invariato")), NOW)
    assert not r["valid"]
    r = validate_order(parse_order_form_text(base.replace("SPBMFT", "RITR2")), NOW)
    assert not r["valid"]


def test_registry_roundtrip(tmp_path):
    path = tmp_path / "registry.json"
    assert load_registry(str(path)) == {}
    from orderdesk_core import save_registry

    save_registry(str(path), {"SpzM_20261211": 3})
    assert load_registry(str(path)) == {"SpzM_20261211": 3}
    assert json.loads(path.read_text(encoding="utf-8"))["SpzM_20261211"] == 3
