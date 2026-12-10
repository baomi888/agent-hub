BEGIN;
SET LOCAL search_path = pay, pg_catalog;

CREATE TABLE closed_payment_cases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL REFERENCES orders(id),
    channel text NOT NULL,
    transaction_id text NOT NULL CHECK (length(transaction_id) BETWEEN 1 AND 128),
    amount_minor integer NOT NULL CHECK (amount_minor > 0),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    paid_at bigint NOT NULL,
    close_reason text NOT NULL CHECK (close_reason IN ('EXPIRED', 'USER_CANCELLED')),
    first_seen_at bigint NOT NULL,
    sources text[] NOT NULL,
    bill_reference text,
    conflicting_evidence jsonb,
    decision text CHECK (decision IN ('FULFILL', 'REFUND')),
    decided_at bigint,
    decided_by text,
    decision_note text,
    refund_id uuid UNIQUE REFERENCES refunds(id),
    UNIQUE (channel, transaction_id),
    CHECK ((decision IS NULL) = (decided_at IS NULL)),
    CHECK ((decision IS NULL) = (decided_by IS NULL)),
    CHECK ((decision IS NULL) = (decision_note IS NULL)),
    CHECK (coalesce(decision = 'REFUND', false) = (refund_id IS NOT NULL))
);
CREATE INDEX closed_payment_cases_by_order ON closed_payment_cases (order_id, id);

CREATE VIEW closed_payment_review_queue AS
    SELECT c.*, CASE WHEN r.status = 'FAILED' THEN 'REFUND_FAILED'
                  WHEN c.conflicting_evidence IS NOT NULL OR c.amount_minor <> o.amount_minor OR c.currency <> o.currency
                    OR c.paid_at < o.created_at
                    OR EXISTS (SELECT 1 FROM closed_payment_cases x WHERE x.order_id = o.id AND x.id <> c.id)
                    THEN 'EVIDENCE_CONFLICT'
                  WHEN r.id IS NOT NULL THEN 'REFUND_' || r.status
                  ELSE 'PENDING_REVIEW' END AS review_status
    FROM closed_payment_cases c JOIN orders o ON o.id = c.order_id
    LEFT JOIN refunds r ON r.id = c.refund_id
    WHERE c.decision IS NULL OR c.conflicting_evidence IS NOT NULL OR r.status IN ('REQUESTED', 'PROCESSING', 'FAILED');

-- Normal orders and operator-approved recovery publish the same event and use the same grants.
CREATE FUNCTION settle_order_payment(o orders, received_at bigint, granted_at bigint)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    event_id uuid;
BEGIN
    UPDATE orders SET status = 'PAID', paid_at = received_at, close_reason = NULL WHERE id = o.id;
    INSERT INTO outbox (order_id, event_type, payload, occurred_at)
    VALUES (o.id, 'payment.succeeded', jsonb_build_object(
        'orderId', o.id, 'userId', o.user_id, 'productId', o.product_id,
        'channel', o.payment_channel, 'amountMinor', o.amount_minor, 'currency', o.currency,
        'paidAt', received_at, 'fulfillment', jsonb_build_object('vipDays', o.vip_days)
    ) || CASE WHEN granted_at IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('grantedAt', granted_at) END, epoch_now())
    RETURNING id INTO event_id;
    PERFORM pg_notify('zhisui_payment_succeeded', event_id::text);
END
$$;
REVOKE EXECUTE ON FUNCTION settle_order_payment(orders, bigint, bigint) FROM PUBLIC;

CREATE OR REPLACE FUNCTION confirm_payment(merchant_order uuid, channel text, amount integer, unit text, received_at bigint)
RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    o orders;
BEGIN
    SELECT * INTO o FROM orders WHERE id = merchant_order FOR UPDATE;
    IF NOT FOUND OR o.status NOT IN ('CREATED', 'PENDING', 'PAID')
        OR o.payment_channel IS DISTINCT FROM channel OR o.amount_minor IS DISTINCT FROM amount
        OR o.currency IS DISTINCT FROM unit OR received_at IS NULL
        OR received_at < o.created_at OR received_at >= o.expires_at THEN
        RETURN false;
    END IF;
    IF o.status = 'PAID' THEN
        RETURN o.paid_at = received_at;
    END IF;
    PERFORM settle_order_payment(o, received_at, NULL);
    RETURN true;
END
$$;

-- Accept normalized evidence only from a verified channel adapter or an internal ledger import.
CREATE FUNCTION record_payment_evidence(merchant_order uuid, pay_channel text, provider_transaction text,
    amount integer, unit text, received_at bigint, evidence_source text, bill_ref text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    o orders;
    c closed_payment_cases;
    original_close_reason text;
    event_id uuid;
BEGIN
    IF coalesce(length(btrim(provider_transaction)), 0) NOT BETWEEN 1 AND 128
        OR amount IS NULL OR amount <= 0 OR unit IS NULL OR unit !~ '^[A-Z]{3}$'
        OR received_at IS NULL OR received_at <= 0 OR received_at > epoch_now()
        OR evidence_source IS NULL OR evidence_source NOT IN ('CALLBACK', 'QUERY', 'BILL')
        OR (evidence_source = 'BILL' AND coalesce(length(btrim(bill_ref)), 0) NOT BETWEEN 1 AND 256)
        OR (evidence_source <> 'BILL' AND bill_ref IS NOT NULL) THEN
        RETURN 'REJECTED';
    END IF;

    SELECT * INTO o FROM orders WHERE id = merchant_order FOR UPDATE;
    IF NOT FOUND OR o.payment_channel IS DISTINCT FROM pay_channel THEN
        RETURN 'REJECTED';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(pay_channel || chr(31) || provider_transaction, 18173));
    SELECT * INTO c FROM closed_payment_cases WHERE channel = pay_channel AND transaction_id = provider_transaction;
    IF FOUND THEN
        IF c.order_id <> o.id OR c.amount_minor <> amount OR c.currency <> unit OR c.paid_at <> received_at THEN
            UPDATE closed_payment_cases SET conflicting_evidence = jsonb_build_object(
                'orderId', o.id, 'amountMinor', amount, 'currency', unit, 'paidAt', received_at,
                'source', evidence_source, 'billReference', bill_ref, 'detectedAt', epoch_now()
            ) WHERE id = c.id AND conflicting_evidence IS NULL;
            IF FOUND THEN
                INSERT INTO outbox (order_id, event_type, payload, occurred_at)
                VALUES (c.order_id, 'payment.evidence_conflict', jsonb_build_object('caseId', c.id), epoch_now())
                RETURNING id INTO event_id;
                PERFORM pg_notify('zhisui_closed_order_paid', event_id::text);
            END IF;
            RETURN 'REJECTED';
        END IF;
        UPDATE closed_payment_cases SET
            sources = CASE WHEN evidence_source = ANY(sources) THEN sources ELSE array_append(sources, evidence_source) END,
            bill_reference = coalesce(bill_reference, bill_ref)
        WHERE id = c.id AND (NOT evidence_source = ANY(sources) OR (bill_reference IS NULL AND bill_ref IS NOT NULL));
        RETURN 'ANOMALY_KNOWN';
    END IF;
    original_close_reason := o.close_reason;
    IF original_close_reason IS NULL THEN
        SELECT close_reason INTO original_close_reason FROM closed_payment_cases
        WHERE order_id = o.id ORDER BY first_seen_at, id LIMIT 1;
    END IF;
    IF original_close_reason IS NULL THEN
        IF confirm_payment(merchant_order, pay_channel, amount, unit, received_at) THEN
            RETURN 'CONFIRMED';
        END IF;
        RETURN 'REJECTED';
    END IF;

    INSERT INTO closed_payment_cases (order_id, channel, transaction_id, amount_minor, currency,
        paid_at, close_reason, first_seen_at, sources, bill_reference)
    VALUES (o.id, pay_channel, provider_transaction, amount, unit, received_at,
        original_close_reason, epoch_now(), ARRAY[evidence_source], bill_ref)
    RETURNING * INTO c;
    INSERT INTO outbox (order_id, event_type, payload, occurred_at)
    VALUES (o.id, 'payment.closed_order_paid', jsonb_build_object(
        'caseId', c.id, 'orderId', o.id, 'channel', c.channel, 'source', evidence_source
    ), c.first_seen_at) RETURNING id INTO event_id;
    PERFORM pg_notify('zhisui_closed_order_paid', event_id::text);
    RETURN 'ANOMALY_RECORDED';
END
$$;
REVOKE EXECUTE ON FUNCTION record_payment_evidence(uuid, text, text, integer, text, bigint, text, text) FROM PUBLIC;

-- The mock receipt table is the independent channel ledger. Ignore previously reconciled rows.
CREATE FUNCTION reconcile_mock_closed_payments() RETURNS SETOF uuid
LANGUAGE sql SET search_path = pg_catalog, pay, pg_temp AS $$
    WITH candidates AS MATERIALIZED (
        SELECT r.* FROM mock_receipts r JOIN orders o ON o.id = r.order_id
        WHERE o.status = 'CLOSED' AND o.payment_channel = 'mock' AND NOT EXISTS (
            SELECT 1 FROM closed_payment_cases c
            WHERE c.channel = 'mock' AND c.transaction_id = r.order_id::text AND 'BILL' = ANY(c.sources)
        )
        ORDER BY r.order_id LIMIT 100 FOR UPDATE OF o SKIP LOCKED
    )
    SELECT order_id FROM candidates
    WHERE record_payment_evidence(order_id, 'mock', order_id::text, amount_minor, currency, paid_at,
        'BILL', 'mock_receipts/' || order_id::text) = 'ANOMALY_RECORDED'
$$;
REVOKE EXECUTE ON FUNCTION reconcile_mock_closed_payments() FROM PUBLIC;

-- Use the same buyer/SKU lock as checkout, then lock the order before recording a decision.
CREATE FUNCTION resolve_closed_payment(case_id uuid, resolution text, note text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    o orders;
    c closed_payment_cases;
    decided bigint;
    refund uuid;
BEGIN
    IF resolution IS NULL OR resolution NOT IN ('FULFILL', 'REFUND')
        OR coalesce(length(btrim(note)), 0) NOT BETWEEN 1 AND 500 THEN
        RETURN 'INVALID';
    END IF;
    SELECT orders.* INTO o FROM orders JOIN closed_payment_cases evidence ON evidence.order_id = orders.id WHERE evidence.id = case_id;
    IF NOT FOUND THEN RETURN 'MISSING'; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(o.user_id || chr(31) || o.product_id, 0));
    SELECT * INTO o FROM orders WHERE id = o.id FOR UPDATE;
    SELECT * INTO c FROM closed_payment_cases WHERE id = case_id FOR UPDATE;
    IF c.decision IS NOT NULL THEN
        IF c.decision <> resolution THEN RETURN 'CONFLICT'; END IF;
        IF c.decision = 'FULFILL' THEN RETURN 'FULFILLED'; END IF;
        RETURN (SELECT 'REFUND_' || status FROM refunds WHERE id = c.refund_id);
    END IF;
    IF o.status <> 'CLOSED' OR c.conflicting_evidence IS NOT NULL
        OR o.amount_minor <> c.amount_minor OR o.currency <> c.currency OR c.paid_at < o.created_at
        OR EXISTS (SELECT 1 FROM closed_payment_cases x WHERE x.order_id = o.id AND x.id <> c.id)
        OR EXISTS (SELECT 1 FROM purchases WHERE order_id = o.id)
        OR EXISTS (SELECT 1 FROM refunds WHERE order_id = o.id) THEN
        RETURN 'UNAVAILABLE';
    END IF;
    decided := epoch_now();
    IF resolution = 'FULFILL' THEN
        IF c.close_reason <> 'EXPIRED' OR o.cancel_requested_at IS NOT NULL OR c.paid_at >= o.expires_at OR EXISTS (
            SELECT 1 FROM orders newer WHERE newer.user_id = o.user_id AND newer.product_id = o.product_id
            AND newer.id <> o.id AND newer.created_at >= o.created_at AND newer.status <> 'CLOSED'
        ) THEN
            RETURN 'UNAVAILABLE';
        END IF;
        PERFORM settle_order_payment(o, c.paid_at, decided);
    ELSE
        INSERT INTO refunds (order_id, user_id, channel, amount_minor, currency, requested_at, next_check_at)
        VALUES (o.id, o.user_id, c.channel, c.amount_minor, c.currency, decided, decided) RETURNING id INTO refund;
    END IF;
    UPDATE closed_payment_cases SET decision = resolution, decided_at = decided, decided_by = session_user,
        decision_note = btrim(note), refund_id = refund WHERE id = c.id;
    IF resolution = 'FULFILL' THEN RETURN 'FULFILLED'; END IF;
    RETURN 'REFUND_REQUESTED';
END
$$;
REVOKE EXECUTE ON FUNCTION resolve_closed_payment(uuid, text, text) FROM PUBLIC;


CREATE FUNCTION alert_closed_payment_refund_failure()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    case_id uuid;
    event_id uuid;
BEGIN
    SELECT id INTO case_id FROM closed_payment_cases WHERE refund_id = NEW.id;
    IF FOUND THEN
        INSERT INTO outbox (order_id, refund_id, event_type, payload, occurred_at)
        VALUES (NEW.order_id, NEW.id, 'payment.closed_order_refund_failed',
            jsonb_build_object('caseId', case_id, 'orderId', NEW.order_id, 'refundId', NEW.id), epoch_now())
        RETURNING id INTO event_id;
        PERFORM pg_notify('zhisui_closed_order_paid', event_id::text);
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER alert_closed_refund_failure AFTER UPDATE OF status ON refunds FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status AND NEW.status = 'FAILED')
    EXECUTE FUNCTION alert_closed_payment_refund_failure();

CREATE OR REPLACE FUNCTION fulfill_virtual_purchase() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pay, pg_temp AS $$
DECLARE
    buyer text := NEW.payload ->> 'userId';
    sku text := NEW.payload ->> 'productId';
    received_at bigint := coalesce(NEW.payload ->> 'grantedAt', NEW.payload ->> 'paidAt')::bigint;
    days integer := (NEW.payload #>> '{fulfillment,vipDays}')::integer;
    starts bigint;
    ends bigint;
BEGIN
    INSERT INTO purchases (order_id, user_id, product_id, granted_at) VALUES (NEW.order_id, buyer, sku, received_at);
    IF days > 0 THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('pay-vip:' || buyer, 0));
        SELECT vip_until INTO starts FROM memberships WHERE user_id = buyer;
        starts := greatest(received_at, starts);
        ends := starts + days * 86400::bigint;
        INSERT INTO vip_grants (order_id, user_id, granted_at, starts_at, ends_at)
        VALUES (NEW.order_id, buyer, received_at, starts, ends);
        INSERT INTO memberships VALUES (buyer, ends)
        ON CONFLICT (user_id) DO UPDATE SET vip_until = excluded.vip_until;
    END IF;
    RETURN NEW;
END
$$;

CREATE OR REPLACE FUNCTION fulfill_chat_credit() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pay, pg_temp AS $$
BEGIN
    INSERT INTO chat_credit_grants (order_id, user_id, granted_at, issued, remaining)
    SELECT id, user_id, coalesce((NEW.payload ->> 'grantedAt')::bigint, paid_at), chat_uses, chat_uses FROM orders WHERE id = NEW.order_id AND chat_uses > 0;
    RETURN NEW;
END
$$;

CREATE OR REPLACE FUNCTION order_response(o orders) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pay, pg_temp AS $$
    SELECT jsonb_build_object(
        'id', o.id, 'productId', o.product_id, 'productName', o.product_name,
        'amountMinor', o.amount_minor, 'currency', o.currency, 'status', o.status, 'chatUses', o.chat_uses,
        'createdAt', o.created_at, 'expiresAt', o.expires_at, 'paidAt', o.paid_at,
        'cancelRequestedAt', o.cancel_requested_at, 'closeReason', o.close_reason,
        'canCancelPayment', o.status IN ('CREATED', 'PENDING') AND o.cancel_requested_at IS NULL,
        'paymentForm', CASE WHEN o.status = 'PENDING' AND o.cancel_requested_at IS NULL THEN o.payment_form END,
        'paymentReview', EXISTS (SELECT 1 FROM closed_payment_cases c WHERE c.order_id = o.id AND c.decision IS NULL),
        'refund', (SELECT refund_response(r) FROM refunds r WHERE r.order_id = o.id),
        'canRequestRefund', o.status = 'PAID' AND NOT EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.id)
            AND (o.chat_uses = 0 OR EXISTS (SELECT 1 FROM chat_credit_grants WHERE order_id = o.id AND remaining = issued))
            AND (o.vip_days = 0 OR (NOT EXISTS (SELECT 1 FROM vip_ledger_review WHERE user_id = o.user_id)
                AND EXISTS (SELECT 1 FROM vip_grants WHERE order_id = o.id)))
    )
$$;

COMMIT;
