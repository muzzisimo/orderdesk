import base64
import io
import json
from datetime import timedelta
from typing import Any

import mistralai.workflows as workflows
import mistralai.workflows.plugins.mistralai as workflows_mistralai
from mistralai.workflows import Depends
from mistralai.workflows.plugins.mistralai.connectors import (
    ToolCallClient,
    connector,
    uses_connectors,
)

from worker.workflows.orderdesk_data import (
    OUTLOOK_GET_ATTACHMENT_TOOL,
    OUTLOOK_GET_MESSAGE_TOOL,
    PARSE_SYSTEM_PROMPT,
    SERIAL_REGISTRY_FILE_NAME,
)
from worker.workflows.orderdesk_logic import (
    build_report,
    compute_license_params,
    message_id_from_graph_event,
    validate_order,
)
from worker.workflows.orderdesk_models import (
    OrderForm,
    OrderTriageInput,
)

outlook = connector("outlook", run_as="deployment")


def _tool_payload(result: Any) -> Any:
    if isinstance(result, dict) and "content" in result:
        texts = [
            c.get("text", "")
            for c in result["content"]
            if isinstance(c, dict) and c.get("type") == "text"
        ]
        if texts:
            return json.loads(texts[0])
    return result


@workflows.activity(
    name="fetch-order-email", start_to_close_timeout=timedelta(seconds=120)
)
async def fetch_order_email(
    message_id: str,
    client: ToolCallClient = Depends(outlook),
) -> dict[str, Any]:
    message = _tool_payload(
        await client.call_tool(OUTLOOK_GET_MESSAGE_TOOL, {"message_id": message_id})
    )
    attachments = _tool_payload(
        await client.call_tool(OUTLOOK_GET_ATTACHMENT_TOOL, {"message_id": message_id})
    )
    pdf_b64 = None
    items = (
        attachments
        if isinstance(attachments, list)
        else attachments.get("attachments", [])
    )
    for att in items:
        if str(att.get("name", "")).lower().endswith(".pdf"):
            pdf_b64 = (
                att.get("contentBytes")
                or att.get("content_bytes")
                or att.get("content")
            )
            break
    if pdf_b64 is None:
        raise RuntimeError(
            f"Nessun allegato PDF trovato nel messaggio {message_id}"
        )
    return {
        "message_id": message_id,
        "from": message.get("from", {}).get("emailAddress", {}).get("address", ""),
        "subject": message.get("subject", ""),
        "pdf_b64": pdf_b64,
    }


@workflows.activity(
    name="extract-pdf-text", start_to_close_timeout=timedelta(seconds=180)
)
async def extract_pdf_text(pdf_b64: str) -> str:
    from pypdf import PdfReader

    raw = base64.b64decode(pdf_b64)
    text = ""
    try:
        reader = PdfReader(io.BytesIO(raw))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        text = ""
    if len(text.strip()) >= 200:
        return text

    from mistralai.workflows.plugins.mistralai import (
        OCRRequest,
        get_mistral_client,
        mistralai_ocr,
    )

    client = get_mistral_client()
    uploaded = await client.files.upload_async(
        file={"file_name": "order-form.pdf", "content": raw}
    )
    signed = await client.files.get_signed_url_async(file_id=uploaded.id)
    result = await mistralai_ocr(
        OCRRequest(
            model="mistral-ocr-latest",
            document={"type": "document_url", "document_url": signed.url},
        )
    )
    return "\n\n".join(page.markdown for page in result.pages)


@workflows.activity(
    name="parse-order-form", start_to_close_timeout=timedelta(seconds=120)
)
async def parse_order_form(pdf_text: str) -> OrderForm:
    from mistralai.workflows.plugins.mistralai import (
        ChatCompletionRequest,
        SystemMessage,
        UserMessage,
        chat_parse_to_model,
    )

    request = ChatCompletionRequest(
        model="mistral-large-latest",
        messages=[
            SystemMessage(content=PARSE_SYSTEM_PROMPT),
            UserMessage(
                content="Estrai i campi di questo Order Form in JSON:\n\n" + pdf_text
            ),
        ],
        temperature=0,
    )
    return await chat_parse_to_model(OrderForm, request)


@workflows.activity(
    name="load-serial-registry", start_to_close_timeout=timedelta(seconds=60)
)
async def load_serial_registry() -> dict[str, int]:
    from mistralai.workflows.plugins.mistralai import get_mistral_client

    client = get_mistral_client()
    files = await client.files.list_async()
    for f in files.data:
        if f.file_name == SERIAL_REGISTRY_FILE_NAME:
            downloaded = await client.files.download_async(file_id=f.id)
            content = getattr(downloaded, "content", None)
            if content is None and hasattr(downloaded, "read"):
                content = downloaded.read()
            if isinstance(content, bytes):
                return json.loads(content.decode("utf-8"))
    return {}


@workflows.activity(
    name="save-serial-registry", start_to_close_timeout=timedelta(seconds=60)
)
async def save_serial_registry(registry: dict[str, int]) -> None:
    from mistralai.workflows.plugins.mistralai import get_mistral_client

    client = get_mistral_client()
    files = await client.files.list_async()
    for f in files.data:
        if f.file_name == SERIAL_REGISTRY_FILE_NAME:
            await client.files.delete_async(file_id=f.id)
    await client.files.upload_async(
        file={
            "file_name": SERIAL_REGISTRY_FILE_NAME,
            "content": json.dumps(registry).encode("utf-8"),
        }
    )


@workflows.workflow.define(name="orderdesk-triage")
@uses_connectors(outlook)
class OrderDeskTriageWorkflow:
    @workflows.workflow.entrypoint
    async def run(
        self, data: OrderTriageInput
    ) -> workflows_mistralai.ChatAssistantWorkflowOutput:
        message_id = data.message_id
        if message_id is None and data.graph_event is not None:
            message_id = message_id_from_graph_event(data.graph_event)
        if message_id is None:
            raise workflows.WorkflowError(
                "Nessun message_id fornito (input message_id o graph_event)"
            )

        email = await fetch_order_email(message_id)
        pdf_text = await extract_pdf_text(email["pdf_b64"])
        order = await parse_order_form(pdf_text)

        now = workflows.workflow.now()
        validation = validate_order(order, now)

        license_params = None
        if validation.valid and order.licence.strip().upper() == "Y":
            registry = await load_serial_registry()
            license_params = compute_license_params(order, registry, now)
            if not data.dry_run:
                await save_serial_registry(registry)

        report = build_report(
            email["from"],
            email["subject"],
            order,
            validation,
            license_params,
            data.dry_run,
        )

        return workflows_mistralai.ChatAssistantWorkflowOutput(
            content=[workflows_mistralai.TextOutput(text=report)],
            structuredContent={
                "valid": validation.valid,
                "errors": validation.errors,
                "warnings": validation.warnings,
                "order": order.model_dump(),
                "license_params": license_params.model_dump()
                if license_params
                else None,
            },
        )
