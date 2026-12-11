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

CRM_TO_FEATURES: dict[str, dict[str, list[tuple[int, int]]]] = {
    "SPBMFT": {
        "transports": [(14, 16), (16, 21)],
        "extensions": [
            (30, 30),
            (12, 11),
            (4, 4),
            (5, 5),
            (14, 14),
            (22, 22),
            (36, 36),
        ],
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

OUTLOOK_GET_MESSAGE_TOOL = "get_message"
OUTLOOK_GET_ATTACHMENT_TOOL = "get_attachment"
OUTLOOK_LIST_MESSAGES_TOOL = "list_messages"

SERIAL_REGISTRY_FILE_NAME = "orderdesk-serial-registry.json"

PARSE_SYSTEM_PROMPT = """You are an expert at reading Primeur "Order Form" PDFs (Sugar/CRM order attachments).
The PDF has 6 sections: DISTRIBUTOR, DELIVERY INFORMATION, PRODUCT INFORMATION, LICENCE INFORMATION, SHIPPING INFORMATION, NOTE FOR ORDER DESK.
Extract the fields into the requested JSON schema. Rules:
- DISTRIBUTOR: company_name = COMPANY NAME, primis_code = PRIMIS CODE, deal_code = DEAL CODE, date = DATE (keep the dd/mm/yyyy text as-is).
- DELIVERY INFORMATION: reason_code = REASON CODE (L/M/E/P), software = SOFTWARE (Y/N), licence = LICENCE (Y/N), expiration_date = EXPIRATION DATE if present (dd/mm/yyyy text, null if absent/empty), reason = REASON text.
- PRODUCT INFORMATION: one entry per row of the CODE | DESCRIPTION | OS | IP-ADDRESS | #CONN. table. code is the uppercase product code (e.g. SPBMFT). conn is the integer #CONN. value, null if empty. Keep OS and IP-ADDRESS as-is when present.
- LICENCE INFORMATION: mac_addresses is the list of explicit MAC addresses (format AA-BB-CC-DD-EE-FF). If the field says "mac invariato" or is empty, mac_addresses is an empty list and cpu_id_raw holds the raw text.
- NOTE FOR ORDER DESK: notes = the full text, null if empty.
Never invent values: if a field is not present in the PDF, use null or empty string/list as appropriate.
"""
