"""Tests for the `link_transfer` categorization rule action."""

from collections.abc import AsyncIterator
import datetime
from decimal import Decimal
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.auth import current_active_user
from app.core.database import Base, get_async_session
from app.main import app
import app.models  # noqa: F401  -- register all ORM models on Base.metadata
from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.category import Category
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.reimbursement_allocation import ReimbursementAllocation
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.schemas.rule import (
    RuleAction,
    RuleCondition,
    RuleCreate,
    RuleExportItem,
    RuleExportPayload,
)
from app.services import rule_service
from app.services.rule_engine import extract_link_transfer_account_id


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()


async def _seed_workspace(
    session: AsyncSession,
    *,
    email: str = "user@example.com",
    workspace_name: str = "Main",
    currency: str = "BRL",
) -> tuple[User, Workspace, Account, Account]:
    """Create user, workspace, a synced checking account, and a manual receivable account."""
    user = User(
        id=uuid.uuid4(),
        email=email,
        hashed_password="hashed-password",
        is_active=True,
        is_superuser=False,
        is_verified=True,
        preferences={
            "language": "pt-BR",
            "date_format": "DD/MM/YYYY",
            "currency_display": currency,
        },
    )
    workspace = Workspace(
        id=uuid.uuid4(),
        name=workspace_name,
        kind="personal",
        created_by_user_id=user.id,
        default_currency=currency,
    )
    member = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=user.id,
        role="owner",
    )
    connection = BankConnection(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        provider="pluggy",
        external_id=f"item-{uuid.uuid4()}",
        institution_name="Banco Inter",
    )
    synced_account = Account(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        connection_id=connection.id,
        name="Banco Inter",
        type="checking",
        currency=currency,
    )
    manual_account = Account(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        connection_id=None,
        name="A receber",
        type="checking",
        currency=currency,
    )
    session.add_all([user, workspace, member, connection, synced_account, manual_account])
    await session.commit()
    return user, workspace, synced_account, manual_account


def _make_tx(
    user: User,
    workspace: Workspace,
    account: Account,
    *,
    description: str = "PIX RECEBIDO JOAO",
    amount: Decimal = Decimal("150.00"),
    tx_type: str = "credit",
    source: str = "sync",
    status: str = "posted",
    is_paid: bool = True,
    is_ignored: bool = False,
    has_category_lines: bool = False,
    category_id: uuid.UUID | None = None,
    notes: str | None = None,
) -> Transaction:
    return Transaction(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        account_id=account.id,
        description=description,
        amount=amount,
        currency=account.currency,
        date=datetime.date(2026, 6, 15),
        effective_date=datetime.date(2026, 6, 15),
        type=tx_type,
        source=source,
        status=status,
        is_paid=is_paid,
        is_ignored=is_ignored,
        has_category_lines=has_category_lines,
        category_id=category_id,
        notes=notes,
    )


def test_extract_link_transfer_account_id_pure() -> None:
    target_id = uuid.uuid4()
    assert extract_link_transfer_account_id([]) is None
    assert extract_link_transfer_account_id([{"op": "ignore", "value": True}]) is None
    assert extract_link_transfer_account_id([{"op": "link_transfer", "value": "not-a-uuid"}]) is None
    assert (
        extract_link_transfer_account_id([{"op": "link_transfer", "value": str(target_id)}])
        == target_id
    )


@pytest.mark.asyncio
async def test_validate_link_transfer_rejects_synced_missing_and_other_workspace(
    db_session: AsyncSession,
) -> None:
    _, ws1, synced_acc, manual_acc = await _seed_workspace(db_session, email="u1@example.com")
    _, _, _, other_manual_acc = await _seed_workspace(
        db_session, email="u2@example.com", workspace_name="Other"
    )
    conditions = [{"field": "description", "op": "contains", "value": "PIX"}]

    # Valid manual account in same workspace succeeds.
    await rule_service.validate_rule_definition(
        db_session,
        ws1.id,
        conditions,
        [{"op": "link_transfer", "value": str(manual_acc.id)}],
    )

    # Synced account rejected.
    with pytest.raises(ValueError, match="Transfer target account must be a manual account"):
        await rule_service.validate_rule_definition(
            db_session,
            ws1.id,
            conditions,
            [{"op": "link_transfer", "value": str(synced_acc.id)}],
        )

    # Nonexistent UUID rejected.
    with pytest.raises(ValueError, match="Account not found"):
        await rule_service.validate_rule_definition(
            db_session,
            ws1.id,
            conditions,
            [{"op": "link_transfer", "value": str(uuid.uuid4())}],
        )

    # Invalid UUID rejected.
    with pytest.raises(ValueError, match="Account not found"):
        await rule_service.validate_rule_definition(
            db_session,
            ws1.id,
            conditions,
            [{"op": "link_transfer", "value": "invalid"}],
        )

    # Manual account belonging to another workspace rejected.
    with pytest.raises(ValueError, match="Account not found"):
        await rule_service.validate_rule_definition(
            db_session,
            ws1.id,
            conditions,
            [{"op": "link_transfer", "value": str(other_manual_acc.id)}],
        )


@pytest.mark.asyncio
async def test_link_transfer_creates_counterpart_and_is_idempotent(
    db_session: AsyncSession,
) -> None:
    user, ws, synced_acc, manual_acc = await _seed_workspace(db_session)
    tx = _make_tx(user, ws, synced_acc, description="PIX RECEBIDO JOAO", amount=Decimal("250.00"))
    db_session.add(tx)
    await db_session.commit()

    rule = await rule_service.create_rule(
        db_session,
        ws.id,
        user.id,
        RuleCreate(
            name="Pix João -> A receber",
            conditions=[RuleCondition(field="description", op="contains", value="PIX RECEBIDO JOAO")],
            actions=[
                RuleAction(op="set_description", value="Acerto João"),
                RuleAction(op="append_notes", value="#acerto"),
                RuleAction(op="link_transfer", value=str(manual_acc.id)),
            ],
        ),
    )

    applied_first = await rule_service.apply_single_rule(db_session, ws.id, rule)
    assert applied_first == 1

    await db_session.refresh(tx)
    assert tx.transfer_pair_id is not None
    assert tx.description == "Acerto João"
    assert tx.notes == "#acerto"

    counterparts = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == manual_acc.id)
        )
    ).scalars().all()
    assert len(counterparts) == 1
    counterpart = counterparts[0]
    assert counterpart.transfer_pair_id == tx.transfer_pair_id
    assert counterpart.type == "debit"
    assert counterpart.amount == Decimal("250.00")
    assert counterpart.source == "transfer"
    assert counterpart.description == "Acerto João"
    assert counterpart.notes == "#acerto"
    assert counterpart.is_paid is True

    # Re-applying single rule or all rules must NOT duplicate counterparts.
    applied_second = await rule_service.apply_single_rule(db_session, ws.id, rule)
    assert applied_second == 0

    await rule_service.apply_all_rules(db_session, ws.id)
    counterparts_after = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == manual_acc.id)
        )
    ).scalars().all()
    assert len(counterparts_after) == 1


@pytest.mark.asyncio
async def test_link_transfer_guards_skip_ineligible_transactions(
    db_session: AsyncSession,
) -> None:
    user, ws, synced_acc, manual_acc = await _seed_workspace(db_session)

    ignored_cat = Category(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=ws.id,
        name="Ignorada",
        is_ignored=True,
    )
    loan_acc = Account(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=ws.id,
        connection_id=None,
        name="Financiamento",
        type="loan",
        currency="BRL",
    )
    db_session.add_all([ignored_cat, loan_acc])

    tx_same_account = _make_tx(user, ws, manual_acc, description="PIX GUARD same")
    tx_recurring = _make_tx(user, ws, synced_acc, description="PIX GUARD recurring", source="recurring")
    tx_ignored = _make_tx(user, ws, synced_acc, description="PIX GUARD ignored", is_ignored=True)
    tx_ignored_cat = _make_tx(
        user, ws, synced_acc, description="PIX GUARD ignored cat", category_id=ignored_cat.id
    )
    tx_split = _make_tx(
        user, ws, synced_acc, description="PIX GUARD split", has_category_lines=True
    )
    tx_reimb_anchor = _make_tx(
        user, ws, synced_acc, description="PIX GUARD reimb anchor", tx_type="debit"
    )
    tx_reimb_cp = _make_tx(
        user, ws, synced_acc, description="PIX GUARD reimb cp", tx_type="credit"
    )
    tx_mortgage = _make_tx(
        user, ws, synced_acc, description="PIX GUARD mortgage", tx_type="debit"
    )

    db_session.add_all([
        tx_same_account,
        tx_recurring,
        tx_ignored,
        tx_ignored_cat,
        tx_split,
        tx_reimb_anchor,
        tx_reimb_cp,
        tx_mortgage,
    ])
    await db_session.flush()

    db_session.add(
        ReimbursementAllocation(
            workspace_id=ws.id,
            anchor_id=tx_reimb_anchor.id,
            counterpart_id=tx_reimb_cp.id,
            amount=Decimal("50.00"),
        )
    )
    db_session.add(
        MortgagePaymentAllocation(
            workspace_id=ws.id,
            payment_transaction_id=tx_mortgage.id,
            loan_account_id=loan_acc.id,
            principal_amount=Decimal("100.00"),
            interest_amount=Decimal("50.00"),
        )
    )
    await db_session.commit()

    rule = await rule_service.create_rule(
        db_session,
        ws.id,
        user.id,
        RuleCreate(
            name="Guard test",
            conditions=[RuleCondition(field="description", op="contains", value="PIX GUARD")],
            actions=[RuleAction(op="link_transfer", value=str(manual_acc.id))],
        ),
    )

    applied = await rule_service.apply_single_rule(db_session, ws.id, rule)
    assert applied == 0

    for guarded_tx in (
        tx_same_account,
        tx_recurring,
        tx_ignored,
        tx_ignored_cat,
        tx_split,
        tx_reimb_anchor,
        tx_reimb_cp,
        tx_mortgage,
    ):
        await db_session.refresh(guarded_tx)
        assert guarded_tx.transfer_pair_id is None


@pytest.mark.asyncio
async def test_preview_rule_reports_transfer_without_persisting(
    db_session: AsyncSession,
) -> None:
    user, ws, synced_acc, manual_acc = await _seed_workspace(db_session)
    tx = _make_tx(user, ws, synced_acc, description="PIX CLIENTE ACME")
    db_session.add(tx)
    await db_session.commit()

    preview = await rule_service.preview_rule(
        db_session,
        ws.id,
        conditions_op="and",
        conditions=[{"field": "description", "op": "contains", "value": "PIX CLIENTE"}],
        actions=[{"op": "link_transfer", "value": str(manual_acc.id)}],
    )

    assert preview.matched == 1
    assert preview.will_change == 1
    assert len(preview.sample) == 1
    item = preview.sample[0]
    assert item.will_change is True
    assert item.new_transfer_account_id == manual_acc.id
    assert item.new_transfer_account_name == "A receber"

    # Nothing persisted to DB.
    await db_session.refresh(tx)
    assert tx.transfer_pair_id is None
    counterparts = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == manual_acc.id)
        )
    ).scalars().all()
    assert counterparts == []


@pytest.mark.asyncio
async def test_settled_transaction_links_transfer_when_matching_rule(
    db_session: AsyncSession,
) -> None:
    user, ws, synced_acc, manual_acc = await _seed_workspace(db_session)
    await rule_service.create_rule(
        db_session,
        ws.id,
        user.id,
        RuleCreate(
            name="Settled Pix",
            conditions=[RuleCondition(field="description", op="contains", value="PIX LIQUIDADO")],
            actions=[RuleAction(op="link_transfer", value=str(manual_acc.id))],
        ),
    )

    # Transaction initially pending with placeholder text, then settled with real description.
    tx = _make_tx(
        user,
        ws,
        synced_acc,
        description="PIX LIQUIDADO MARIA",
        status="posted",
        is_paid=True,
    )
    db_session.add(tx)
    await db_session.commit()

    await rule_service.apply_rules_to_settled_transaction(
        db_session,
        user.id,
        tx,
        manual_description=False,
    )
    await db_session.commit()

    await db_session.refresh(tx)
    assert tx.transfer_pair_id is not None
    counterparts = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == manual_acc.id)
        )
    ).scalars().all()
    assert len(counterparts) == 1
    assert counterparts[0].transfer_pair_id == tx.transfer_pair_id
    assert counterparts[0].type == "debit"


@pytest.mark.asyncio
async def test_export_and_import_rules_with_link_transfer(
    db_session: AsyncSession,
) -> None:
    user1, ws1, _, manual_acc1 = await _seed_workspace(db_session, email="exp@example.com")
    user2, ws2, _, manual_acc2 = await _seed_workspace(
        db_session, email="imp@example.com", workspace_name="Target WS"
    )

    await rule_service.create_rule(
        db_session,
        ws1.id,
        user1.id,
        RuleCreate(
            name="Auto transfer",
            conditions=[RuleCondition(field="description", op="contains", value="PIX")],
            actions=[RuleAction(op="link_transfer", value=str(manual_acc1.id))],
        ),
    )

    exported = await rule_service.export_rules(db_session, ws1.id)
    assert len(exported.rules) == 1
    assert exported.rules[0].actions[0].op == "link_transfer"
    assert exported.rules[0].actions[0].value == "A receber"

    # Import by account name into another workspace that has a manual account with the same name.
    res_by_name = await rule_service.import_rules(db_session, ws2.id, user2.id, exported)
    assert res_by_name.imported == 1
    assert res_by_name.skipped == 0

    imported_rules = await rule_service.get_rules(db_session, ws2.id)
    assert len(imported_rules) == 1
    assert imported_rules[0].actions == [{"op": "link_transfer", "value": str(manual_acc2.id)}]

    # Import by valid UUID (overwrite=True) and skip missing account name.
    uuid_payload = RuleExportPayload(
        rules=[
            RuleExportItem(
                name="By UUID",
                conditions=[RuleCondition(field="description", op="contains", value="TED")],
                actions=[RuleAction(op="link_transfer", value=str(manual_acc2.id))],
            ),
            RuleExportItem(
                name="Missing Account",
                conditions=[RuleCondition(field="description", op="contains", value="DOC")],
                actions=[RuleAction(op="link_transfer", value="Conta Inexistente")],
            ),
        ]
    )
    res_uuid = await rule_service.import_rules(
        db_session, ws2.id, user2.id, uuid_payload, overwrite=True
    )
    assert res_uuid.imported == 1
    assert res_uuid.skipped == 1


@pytest.mark.asyncio
async def test_post_api_rules_endpoint_link_transfer(
    db_session: AsyncSession,
) -> None:
    user, ws, synced_acc, manual_acc = await _seed_workspace(db_session, email="api@example.com")
    tx = _make_tx(user, ws, synced_acc, description="PIX RECEBIDO API")
    db_session.add(tx)
    await db_session.commit()

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_user() -> User:
        return user

    app.dependency_overrides[get_async_session] = _override_session
    app.dependency_overrides[current_active_user] = _override_user
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-Workspace-Id": str(ws.id)}

            # Synced account must fail with 400 and expected detail.
            bad_resp = await client.post(
                "/api/rules",
                headers=headers,
                json={
                    "name": "Invalid synced transfer",
                    "conditions_op": "and",
                    "conditions": [{"field": "description", "op": "contains", "value": "PIX"}],
                    "actions": [{"op": "link_transfer", "value": str(synced_acc.id)}],
                },
            )
            assert bad_resp.status_code == 400
            assert bad_resp.json()["detail"] == "Transfer target account must be a manual account"

            # Valid manual account succeeds and applies to existing matching tx.
            ok_resp = await client.post(
                "/api/rules",
                headers=headers,
                json={
                    "name": "Valid manual transfer",
                    "conditions_op": "and",
                    "conditions": [{"field": "description", "op": "contains", "value": "PIX RECEBIDO API"}],
                    "actions": [{"op": "link_transfer", "value": str(manual_acc.id)}],
                    "apply_to_existing": True,
                },
            )
            assert ok_resp.status_code == 201
            body = ok_resp.json()
            assert body["applied_count"] == 1
            assert body["actions"] == [{"op": "link_transfer", "value": str(manual_acc.id)}]

            counterparts = (
                await db_session.execute(
                    select(Transaction).where(Transaction.account_id == manual_acc.id)
                )
            ).scalars().all()
            assert len(counterparts) == 1
    finally:
        app.dependency_overrides.clear()
