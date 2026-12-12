BEGIN;
SET LOCAL search_path = pay, pg_catalog;

CREATE TABLE refunds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL UNIQUE REFERENCES orders(id),
    user_id text NOT NULL,
    channel text NOT NULL,
    amount_minor integer NOT NULL CHECK (amount_minor > 0),
    currency text NOT NULL,
    status text NOT NULL DEFAULT 'REQUESTED' CHECK (status IN ('REQUESTED', 'PROCESSING', 'SUCCEEDED', 'FAILED')),
    requested_at bigint NOT NULL,
    completed_at bigint,
    next_check_at bigint NOT NULL,
    CHECK ((status IN ('SUCCEEDED', 'FAILED')) = (completed_at IS NOT NULL))
);
CREATE INDEX refunds_to_check ON refunds (next_check_at, id) WHERE status IN ('REQUESTED', 'PROCESSING');

CREATE TABLE mock_refund_receipts (
    refund_id uuid PRIMARY KEY REFERENCES refunds(id),
    amount_minor integer NOT NULL,
    currency text NOT NULL
);

ALTER TABLE outbox DROP CONSTRAINT outbox_order_id_key;
ALTER TABLE outbox ADD COLUMN refund_id uuid REFERENCES refunds(id);
ALTER TABLE outbox ADD CONSTRAINT refund_event_has_refund_id CHECK (event_type <> 'refund.succeeded' OR refund_id IS NOT NULL);
CREATE UNIQUE INDEX one_payment_event ON outbox(order_id) WHERE event_type = 'payment.succeeded';
CREATE UNIQUE INDEX one_refund_event ON outbox(refund_id) WHERE event_type = 'refund.succeeded';

ALTER TABLE purchases ADD COLUMN refunded_at bigint;
CREATE TABLE vip_grants (
    order_id uuid PRIMARY KEY REFERENCES purchases(order_id),
    user_id text NOT NULL,
    granted_at bigint NOT NULL,
    starts_at bigint NOT NULL,
    ends_at bigint NOT NULL,
    revoked_at bigint,
    CHECK (starts_at >= granted_at AND ends_at >= starts_at)
);
CREATE INDEX vip_grants_by_user ON vip_grants(user_id, starts_at, order_id);

CREATE TABLE vip_ledger_review (
    user_id text PRIMARY KEY,
    recorded_until bigint NOT NULL,
    reconstructed_until bigint
);

-- Rebuild intervals for existing purchases and flag accounts where the history is ambiguous.
DO $$
DECLARE
    purchase record;
    previous_buyer text;
    previous_end bigint;
    starts bigint;
BEGIN
    FOR purchase IN
        SELECT p.order_id, p.user_id, p.granted_at, o.vip_days
        FROM purchases p JOIN orders o ON o.id = p.order_id
        LEFT JOIN outbox e ON e.order_id = p.order_id AND e.event_type = 'payment.succeeded'
        WHERE o.vip_days > 0
        ORDER BY p.user_id, coalesce(e.occurred_at, p.granted_at), p.granted_at, p.order_id
    LOOP
        IF previous_buyer IS DISTINCT FROM purchase.user_id THEN
            previous_end := NULL;
            previous_buyer := purchase.user_id;
        END IF;
        starts := greatest(purchase.granted_at, previous_end);
        previous_end := starts + purchase.vip_days * 86400::bigint;
        INSERT INTO vip_grants (order_id, user_id, granted_at, starts_at, ends_at)
        VALUES (purchase.order_id, purchase.user_id, purchase.granted_at, starts, previous_end);
    END LOOP;
END
$$;

INSERT INTO vip_ledger_review
SELECT m.user_id, m.vip_until, reconstructed.ends_at
FROM memberships m
LEFT JOIN (SELECT user_id, max(ends_at) AS ends_at FROM vip_grants GROUP BY user_id) reconstructed USING (user_id)
WHERE m.vip_until IS DISTINCT FROM reconstructed.ends_at;

-- Legacy timestamps have one-second resolution. Tied confirmations may match the total
-- while still pointing to the wrong purchase interval, so they also require review.
INSERT INTO vip_ledger_review
SELECT m.user_id, m.vip_until, (SELECT max(g.ends_at) FROM vip_grants g WHERE g.user_id = m.user_id)
FROM memberships m
WHERE EXISTS (
    SELECT 1 FROM vip_grants g JOIN outbox e ON e.order_id = g.order_id AND e.event_type = 'payment.succeeded'
    WHERE g.user_id = m.user_id GROUP BY e.occurred_at HAVING count(*) > 1
)
ON CONFLICT (user_id) DO NOTHING;

CREATE OR REPLACE FUNCTION fulfill_virtual_purchase() RETURNS trigger LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    buyer text := NEW.payload ->> 'userId';
    sku text := NEW.payload ->> 'productId';
    received_at bigint := (NEW.payload ->> 'paidAt')::bigint;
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

CREATE FUNCTION fulfill_virtual_refund() RETURNS trigger LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    buyer text := NEW.payload ->> 'userId';
    refunded_time bigint := (NEW.payload ->> 'completedAt')::bigint;
    removed vip_grants;
    upcoming vip_grants;
    next_start bigint;
    next_end bigint;
BEGIN
    UPDATE purchases SET refunded_at = refunded_time WHERE order_id = NEW.order_id;
    PERFORM pg_advisory_xact_lock(hashtextextended('pay-vip:' || buyer, 0));
    SELECT * INTO removed FROM vip_grants WHERE order_id = NEW.order_id AND revoked_at IS NULL;
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;

    next_end := greatest(removed.starts_at, least(removed.ends_at, refunded_time));
    -- A future revoked interval has no consumed portion and cannot extend effective access.
    UPDATE vip_grants SET revoked_at = refunded_time, ends_at = next_end WHERE order_id = NEW.order_id;
    IF refunded_time < removed.ends_at THEN
        FOR upcoming IN
            SELECT * FROM vip_grants WHERE user_id = buyer AND revoked_at IS NULL AND starts_at >= removed.ends_at
            ORDER BY starts_at, order_id
        LOOP
            EXIT WHEN upcoming.starts_at > removed.ends_at;
            next_start := least(upcoming.starts_at, greatest(next_end, upcoming.granted_at, refunded_time));
            removed.ends_at := upcoming.ends_at;
            next_end := next_start + (upcoming.ends_at - upcoming.starts_at);
            UPDATE vip_grants SET starts_at = next_start, ends_at = next_end WHERE order_id = upcoming.order_id;
        END LOOP;
    END IF;
    UPDATE memberships SET vip_until = (
        SELECT coalesce(max(CASE WHEN revoked_at IS NULL THEN ends_at ELSE least(ends_at, revoked_at) END), refunded_time)
        FROM vip_grants WHERE user_id = buyer
    ) WHERE user_id = buyer;
    RETURN NEW;
END
$$;

CREATE TRIGGER fulfill_on_refund_success AFTER INSERT ON outbox FOR EACH ROW
    WHEN (NEW.event_type = 'refund.succeeded') EXECUTE FUNCTION fulfill_virtual_refund();

CREATE FUNCTION refund_response(r refunds) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object('id', r.id, 'orderId', r.order_id, 'amountMinor', r.amount_minor,
        'currency', r.currency, 'status', r.status, 'requestedAt', r.requested_at, 'completedAt', r.completed_at)
$$;

CREATE FUNCTION find_refund(merchant_refund uuid, buyer text) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT refund_response(r) FROM refunds r WHERE r.id = merchant_refund AND r.user_id = buyer
$$;

CREATE FUNCTION reserve_refund(merchant_order uuid, buyer text, enabled_channel text)
RETURNS TABLE (outcome text, response jsonb) LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    original orders;
    refund refunds;
    requested bigint;
BEGIN
    SELECT * INTO original FROM orders WHERE id = merchant_order AND user_id = buyer FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'MISSING'::text, NULL::jsonb;
        RETURN;
    END IF;
    SELECT * INTO refund FROM refunds WHERE order_id = original.id;
    IF FOUND THEN
        RETURN QUERY SELECT 'OK'::text, refund_response(refund);
        RETURN;
    END IF;
    IF original.status <> 'PAID' OR original.payment_channel IS DISTINCT FROM enabled_channel
        OR (original.vip_days > 0 AND (EXISTS (SELECT 1 FROM vip_ledger_review WHERE user_id = buyer)
            OR NOT EXISTS (SELECT 1 FROM vip_grants WHERE order_id = original.id))) THEN
        RETURN QUERY SELECT 'UNAVAILABLE'::text, NULL::jsonb;
        RETURN;
    END IF;
    requested := epoch_now();
    INSERT INTO refunds (order_id, user_id, channel, amount_minor, currency, requested_at, next_check_at)
    VALUES (original.id, buyer, original.payment_channel, original.amount_minor, original.currency, requested, requested)
    RETURNING * INTO refund;
    RETURN QUERY SELECT 'OK'::text, refund_response(refund);
END
$$;

CREATE FUNCTION claim_refund(merchant_refund uuid, lease_seconds integer)
RETURNS SETOF refunds LANGUAGE sql SET search_path = pay, pg_catalog AS $$
    UPDATE refunds SET status = 'PROCESSING', next_check_at = epoch_now() + lease_seconds
    WHERE id = merchant_refund AND status IN ('REQUESTED', 'PROCESSING') AND next_check_at <= epoch_now()
    RETURNING *
$$;

CREATE FUNCTION defer_refund(merchant_refund uuid, interval_seconds integer) RETURNS void
LANGUAGE sql SET search_path = pay, pg_catalog AS $$
    UPDATE refunds SET next_check_at = epoch_now() + interval_seconds
    WHERE id = merchant_refund AND status = 'PROCESSING'
$$;

CREATE FUNCTION finish_refund(merchant_refund uuid, pay_channel text, amount integer, unit text, result_status text)
RETURNS boolean LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    r refunds;
    finished bigint;
    event_id uuid;
BEGIN
    SELECT * INTO r FROM refunds WHERE id = merchant_refund FOR UPDATE;
    IF NOT FOUND OR r.channel IS DISTINCT FROM pay_channel OR r.amount_minor IS DISTINCT FROM amount
        OR r.currency IS DISTINCT FROM unit OR result_status IS NULL OR result_status NOT IN ('SUCCEEDED', 'FAILED') THEN
        RETURN false;
    END IF;
    IF r.status IN ('SUCCEEDED', 'FAILED') THEN
        RETURN r.status = result_status;
    END IF;
    IF r.status <> 'PROCESSING' THEN
        RETURN false;
    END IF;
    finished := epoch_now();
    UPDATE refunds SET status = result_status, completed_at = finished WHERE id = r.id;
    IF result_status = 'SUCCEEDED' THEN
        INSERT INTO outbox (order_id, refund_id, event_type, payload, occurred_at)
        VALUES (r.order_id, r.id, 'refund.succeeded', jsonb_build_object(
            'refundId', r.id, 'orderId', r.order_id, 'userId', r.user_id, 'channel', r.channel,
            'amountMinor', r.amount_minor, 'currency', r.currency, 'completedAt', finished
        ), finished) RETURNING id INTO event_id;
        PERFORM pg_notify('zhisui_refund_succeeded', event_id::text);
    END IF;
    RETURN true;
END
$$;

CREATE OR REPLACE FUNCTION order_response(o orders) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object(
        'id', o.id, 'productId', o.product_id, 'productName', o.product_name,
        'amountMinor', o.amount_minor, 'currency', o.currency, 'status', o.status,
        'createdAt', o.created_at, 'expiresAt', o.expires_at, 'paidAt', o.paid_at,
        'paymentForm', CASE WHEN o.status = 'PENDING' THEN o.payment_form END,
        'refund', (SELECT refund_response(r) FROM refunds r WHERE r.order_id = o.id),
        'canRequestRefund', o.status = 'PAID' AND NOT EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.id)
            AND (o.vip_days = 0 OR (NOT EXISTS (SELECT 1 FROM vip_ledger_review WHERE user_id = o.user_id)
                AND EXISTS (SELECT 1 FROM vip_grants WHERE order_id = o.id)))
    )
$$;

CREATE OR REPLACE FUNCTION entitlements(buyer text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object(
        'vipUntil', (SELECT vip_until FROM memberships WHERE user_id = buyer),
        'purchases', (SELECT coalesce(jsonb_agg(jsonb_build_object('orderId', order_id, 'productId', product_id,
            'grantedAt', granted_at, 'refundedAt', refunded_at) ORDER BY granted_at DESC, order_id DESC), '[]'::jsonb)
            FROM (SELECT * FROM purchases WHERE user_id = buyer ORDER BY granted_at DESC, order_id DESC LIMIT 50) p)
    )
$$;

COMMIT;
