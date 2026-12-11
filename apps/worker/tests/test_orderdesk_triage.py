import asyncio
from datetime import datetime, timedelta
from datetime import timezone as tz

from mistralai.workflows.testing import create_test_worker

from worker.workflows import orderdesk_logic as logic
from worker.workflows.orderdesk_models import OrderForm, ProductLine
from worker.workflows.orderdesk_triage import OrderDeskTriageWorkflow

NOW = datetime(2026, 12, 11, tzinfo=tz.utc)


def make_order(**overrides) -> OrderForm:
    base = dict(
        company_name="BNP Paribas Succursale Italia",
        primis_code="PIT020260119",
        deal_code="CM_202612_001",
        date="01/12/2026",
        reason_code="L",
        software="N",
        licence="Y",
        expiration_date=None,
        reason=None,
        products=[
            ProductLine(
                code="SPBMFT", description="Spazio MFT/S - Base Option", conn=50
            )
        ],
        mac_addresses=["AA-BB-CC-DD-EE-FF"],
        cpu_id_raw="AA-BB-CC-DD-EE-FF",
        notes=None,
    )
    base.update(overrides)
    return OrderForm(**base)


class TestValidateOrder:
    def test_valid_order(self):
        result = logic.validate_order(make_order(), NOW)
        assert result.valid
        assert result.errors == []

    def test_nn_invalid(self):
        result = logic.validate_order(make_order(software="N", licence="N"), NOW)
        assert not result.valid
        assert any("SOFTWARE=N" in e for e in result.errors)

    def test_mac_invariato_invalid(self):
        result = logic.validate_order(
            make_order(mac_addresses=[], cpu_id_raw="mac invariato"), NOW
        )
        assert not result.valid
        assert any("MAC" in e for e in result.errors)

    def test_unknown_code_invalid(self):
        result = logic.validate_order(
            make_order(
                products=[ProductLine(code="RITR2", description="GBI", conn=None)]
            ),
            NOW,
        )
        assert not result.valid
        assert any("RITR2" in e for e in result.errors)

    def test_temporary_without_note_invalid(self):
        result = logic.validate_order(
            make_order(expiration_date="31/01/2028", notes=None), NOW
        )
        assert not result.valid
        assert any("temporanea" in e.lower() for e in result.errors)

    def test_expiration_before_order_date_invalid(self):
        result = logic.validate_order(
            make_order(date="01/12/2026", expiration_date="30/11/2026", notes="motivo"),
            NOW,
        )
        assert not result.valid

    def test_multi_mac_without_cluster_invalid(self):
        result = logic.validate_order(
            make_order(mac_addresses=["AA-BB-CC-DD-EE-FF", "11-22-33-44-55-66"]), NOW
        )
        assert not result.valid
        assert any("Multi-MAC" in e for e in result.errors)

    def test_missing_spbmft_warns(self):
        result = logic.validate_order(
            make_order(
                products=[ProductLine(code="SPOP25", description="FA&C", conn=None)]
            ),
            NOW,
        )
        assert result.valid
        assert any("SPBMFT" in w for w in result.warnings)


class TestComputeLicenseParams:
    def test_serial_progressive_and_defaults(self):
        order = make_order()
        registry: dict[str, int] = {}
        params = logic.compute_license_params(order, registry, NOW)
        assert params.serial_number == "SpzM20261211001"
        assert registry["SpzM_20261211"] == 1
        assert params.max_dir_nodes == 50
        assert params.max_ind_nodes == 50
        assert params.max_ext_nodes == 50
        assert params.template_version == "2.7"
        exp = datetime.strptime(params.expiration, "%Y-%m-%d")
        assert exp.year == NOW.year + 50

    def test_default_conn_1024(self):
        order = make_order(products=[ProductLine(code="SPBMFT", conn=1024)])
        params = logic.compute_license_params(order, {}, NOW)
        assert params.max_dir_nodes == 1024
        assert params.max_ind_nodes == 512
        assert params.max_ext_nodes == 264

    def test_spbmft_embedded_features(self):
        order = make_order(products=[ProductLine(code="SPBMFT", conn=None)])
        params = logic.compute_license_params(order, {}, NOW)
        assert "Transport14=16" in params.transports
        assert "Ext30=30" in params.extensions
        assert "Ext1=12" in params.extensions
        assert "Ext2=13" in params.extensions

    def test_optional_code(self):
        order = make_order(
            products=[
                ProductLine(code="SPBMFT", conn=None),
                ProductLine(code="SPOP25", conn=None),
            ]
        )
        params = logic.compute_license_params(order, {}, NOW)
        assert "Ext9=9" in params.extensions

    def test_template_25_from_notes(self):
        order = make_order(notes="versione richiesta 2.5.1")
        params = logic.compute_license_params(order, {}, NOW)
        assert params.template_version == "2.5.x"

    def test_temporary_license_uses_order_date(self):
        order = make_order(
            expiration_date="31/01/2028", notes="estensione validita fino al 31/01/2028"
        )
        params = logic.compute_license_params(order, {}, NOW)
        assert params.expiration == "2028-01-31"

    def test_dmz_serial(self):
        order = make_order(products=[ProductLine(code="SPDMZA", conn=None)])
        params = logic.compute_license_params(order, {}, NOW)
        assert params.serial_number == "SpDmz20261211"
        assert "Ext24=24" in params.extensions


WORKFLOW_EXECUTION_TIMEOUT = timedelta(seconds=10)


async def test_workflow_valid_order(temporal_env, monkeypatch):
    import mistralai.workflows as workflows

    @workflows.activity(name="fetch-order-email")
    async def fake_fetch(message_id: str) -> dict:
        return {
            "message_id": message_id,
            "from": "commerciale@example.com",
            "subject": "Ordine PIT020260119",
            "pdf_b64": "ZmFrZQ==",
        }

    @workflows.activity(name="extract-pdf-text")
    async def fake_extract(pdf_b64: str) -> str:
        return "PDF text"

    @workflows.activity(name="parse-order-form")
    async def fake_parse(pdf_text: str) -> OrderForm:
        return make_order()

    @workflows.activity(name="load-serial-registry")
    async def fake_load() -> dict:
        return {}

    @workflows.activity(name="save-serial-registry")
    async def fake_save(registry: dict) -> None:
        pass

    async with create_test_worker(
        temporal_env,
        workflows=[OrderDeskTriageWorkflow],
        activities=[fake_fetch, fake_extract, fake_parse, fake_load, fake_save],
    ):
        handle = await temporal_env.client.start_workflow(
            "orderdesk-triage",
            {"message_id": "msg-1", "dry_run": True},
            id="test-valid-order",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
        orders = result["structuredContent"]["orders"]
        assert orders[0]["valid"] is True
        assert orders[0]["license_params"]["serial_number"].startswith("SpzM")


async def test_workflow_invalid_order(temporal_env):
    import mistralai.workflows as workflows

    @workflows.activity(name="fetch-order-email")
    async def fake_fetch(message_id: str) -> dict:
        return {
            "message_id": message_id,
            "from": "x@y.z",
            "subject": "ordine",
            "pdf_b64": "ZmFrZQ==",
        }

    @workflows.activity(name="extract-pdf-text")
    async def fake_extract(pdf_b64: str) -> str:
        return "PDF text"

    @workflows.activity(name="parse-order-form")
    async def fake_parse(pdf_text: str) -> OrderForm:
        return make_order(mac_addresses=[], cpu_id_raw="mac invariato")

    @workflows.activity(name="load-serial-registry")
    async def fake_load() -> dict:
        return {}

    @workflows.activity(name="save-serial-registry")
    async def fake_save(registry: dict) -> None:
        pass

    async with create_test_worker(
        temporal_env,
        workflows=[OrderDeskTriageWorkflow],
        activities=[fake_fetch, fake_extract, fake_parse, fake_load, fake_save],
    ):
        handle = await temporal_env.client.start_workflow(
            "orderdesk-triage",
            {"message_id": "msg-2", "dry_run": True},
            id="test-invalid-order",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
        orders = result["structuredContent"]["orders"]
        assert orders[0]["valid"] is False
        assert any("MAC" in e for e in orders[0]["errors"])
        assert orders[0]["license_params"] is None


async def test_workflow_poll_mode_skips_processed(temporal_env):
    import mistralai.workflows as workflows

    @workflows.activity(name="list-recent-messages")
    async def fake_list(max_messages: int) -> list[dict]:
        return [
            {"message_id": "done-1", "from": "a@b.c", "subject": "gia processato"},
            {"message_id": "new-1", "from": "x@y.z", "subject": "nuovo ordine"},
        ]

    @workflows.activity(name="fetch-order-email")
    async def fake_fetch(message_id: str) -> dict:
        return {
            "message_id": message_id,
            "from": "x@y.z",
            "subject": "nuovo ordine",
            "pdf_b64": "ZmFrZQ==",
        }

    @workflows.activity(name="extract-pdf-text")
    async def fake_extract(pdf_b64: str) -> str:
        return "PDF text"

    @workflows.activity(name="parse-order-form")
    async def fake_parse(pdf_text: str) -> OrderForm:
        return make_order()

    @workflows.activity(name="load-serial-registry")
    async def fake_load() -> dict:
        return {"processed_message_ids": ["done-1"]}

    saved: dict = {}

    @workflows.activity(name="save-serial-registry")
    async def fake_save(registry: dict) -> None:
        saved.update(registry)

    async with create_test_worker(
        temporal_env,
        workflows=[OrderDeskTriageWorkflow],
        activities=[
            fake_list,
            fake_fetch,
            fake_extract,
            fake_parse,
            fake_load,
            fake_save,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "orderdesk-triage",
            {"mode": "poll", "max_messages": 10, "dry_run": False},
            id="test-poll-mode",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
        orders = result["structuredContent"]["orders"]
        assert len(orders) == 1
        assert orders[0]["message_id"] == "new-1"
        assert orders[0]["valid"] is True
        assert "new-1" in saved["processed_message_ids"]
        assert "done-1" in saved["processed_message_ids"]
