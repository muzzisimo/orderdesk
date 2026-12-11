from typing import Any

import pydantic


class ProductLine(pydantic.BaseModel):
    code: str
    description: str = ""
    os: str | None = None
    ip_address: str | None = None
    conn: int | None = None


class OrderForm(pydantic.BaseModel):
    company_name: str = ""
    primis_code: str = ""
    deal_code: str = ""
    date: str = ""
    reason_code: str | None = None
    software: str = ""
    licence: str = ""
    expiration_date: str | None = None
    reason: str | None = None
    products: list[ProductLine] = []
    mac_addresses: list[str] = []
    cpu_id_raw: str | None = None
    notes: str | None = None


class OrderTriageInput(pydantic.BaseModel):
    message_id: str | None = None
    graph_event: dict[str, Any] | None = None
    dry_run: bool = True


class ValidationResult(pydantic.BaseModel):
    valid: bool
    errors: list[str] = []
    warnings: list[str] = []


class LicenseParams(pydantic.BaseModel):
    serial_number: str
    product: str
    customer: str
    primis_code: str
    expiration: str
    conn: int | None
    max_dir_nodes: int
    max_ind_nodes: int
    max_ext_nodes: int
    transports: list[str]
    extensions: list[str]
    template_version: str
    delivery: str
