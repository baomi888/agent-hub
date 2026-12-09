BEGIN;
SET LOCAL search_path = pay, pg_catalog;

ALTER TABLE products ADD COLUMN chat_uses integer NOT NULL DEFAULT 0 CHECK (chat_uses >= 0);
ALTER TABLE orders ADD COLUMN chat_uses integer NOT NULL DEFAULT 0 CHECK (chat_uses >= 0);

-- Enable this SKU after the chat service can read and spend these grants.
INSERT INTO products (id, name, amount_minor, currency, chat_uses, active)
VALUES ('chat-reset-100', '对话重置卡', 100, 'CNY', 100, false);

CREATE TABLE chat_credit_grants (
    order_id uuid PRIMARY KEY REFERENCES orders(id),
    user_id text NOT NULL,
    granted_at bigint NOT NULL,
    issued integer NOT NULL CHECK (issued > 0),
    remaining integer NOT NULL CHECK (remaining BETWEEN 0 AND issued)
);
CREATE INDEX chat_credit_grants_buyer ON chat_credit_grants(user_id, granted_at, order_id) WHERE remaining > 0;

CREATE OR REPLACE FUNCTION reserve_order(buyer text, sku text, ttl integer, check_interval integer, selected_channel text)
RETURNS uuid LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    existing uuid;
    p products;
    requested_at bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(buyer || chr(31) || sku, 0));
    SELECT id INTO existing FROM orders WHERE user_id = buyer AND product_id = sku AND status IN ('CREATED', 'PENDING');
    IF FOUND THEN
        RETURN existing;
    END IF;
    SELECT * INTO p FROM products WHERE id = sku AND active;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    requested_at := epoch_now();
    INSERT INTO orders (user_id, product_id, product_name, amount_minor, currency, vip_days, chat_uses,
                        created_at, expires_at, next_check_at, payment_channel)
    VALUES (buyer, p.id, p.name, p.amount_minor, p.currency, p.vip_days, p.chat_uses,
            requested_at, requested_at + ttl, requested_at + least(ttl, check_interval), selected_channel)
    RETURNING id INTO existing;
    RETURN existing;
END
$$;

CREATE FUNCTION fulfill_chat_credit() RETURNS trigger LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
BEGIN
    INSERT INTO chat_credit_grants (order_id, user_id, granted_at, issued, remaining)
    SELECT id, user_id, paid_at, chat_uses, chat_uses FROM orders WHERE id = NEW.order_id AND chat_uses > 0;
    RETURN NEW;
END
$$;

CREATE TRIGGER fulfill_chat_credit_on_payment AFTER INSERT ON outbox FOR EACH ROW
    WHEN (NEW.event_type = 'payment.succeeded') EXECUTE FUNCTION fulfill_chat_credit();

CREATE VIEW spendable_chat_credits AS
    SELECT g.* FROM chat_credit_grants g
    WHERE remaining > 0 AND NOT EXISTS (
        SELECT 1 FROM refunds r WHERE r.order_id = g.order_id AND r.status <> 'FAILED'
    );

CREATE FUNCTION chat_credit_balance(buyer text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pay, pg_catalog AS $$
    SELECT coalesce(sum(remaining), 0) FROM spendable_chat_credits WHERE user_id = buyer
$$;

CREATE FUNCTION chat_entitlements(buyer text)
RETURNS TABLE(vip_active boolean, credits bigint, card_available boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pay, pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM memberships WHERE user_id = buyer AND vip_until > epoch_now()),
        chat_credit_balance(buyer), EXISTS (SELECT 1 FROM products WHERE id = 'chat-reset-100' AND active)
$$;

CREATE FUNCTION consume_chat_credit(buyer text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pay, pg_catalog AS $$
DECLARE
    grant_id uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(buyer, 19572));
    SELECT order_id INTO grant_id FROM spendable_chat_credits
    WHERE user_id = buyer ORDER BY granted_at, order_id LIMIT 1;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    UPDATE chat_credit_grants SET remaining = remaining - 1 WHERE order_id = grant_id;
    RETURN chat_credit_balance(buyer);
END
$$;
REVOKE EXECUTE ON FUNCTION chat_credit_balance(text), chat_entitlements(text), consume_chat_credit(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION reserve_refund(merchant_order uuid, buyer text, enabled_channel text)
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
    IF original.chat_uses > 0 THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(buyer, 19572));
        IF NOT EXISTS (SELECT 1 FROM chat_credit_grants WHERE order_id = original.id AND remaining = issued) THEN
            RETURN QUERY SELECT 'UNAVAILABLE'::text, NULL::jsonb;
            RETURN;
        END IF;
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

CREATE OR REPLACE FUNCTION order_response(o orders) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object(
        'id', o.id, 'productId', o.product_id, 'productName', o.product_name,
        'amountMinor', o.amount_minor, 'currency', o.currency, 'status', o.status, 'chatUses', o.chat_uses,
        'createdAt', o.created_at, 'expiresAt', o.expires_at, 'paidAt', o.paid_at,
        'cancelRequestedAt', o.cancel_requested_at, 'closeReason', o.close_reason,
        'canCancelPayment', o.status IN ('CREATED', 'PENDING') AND o.cancel_requested_at IS NULL,
        'paymentForm', CASE WHEN o.status = 'PENDING' AND o.cancel_requested_at IS NULL THEN o.payment_form END,
        'refund', (SELECT refund_response(r) FROM refunds r WHERE r.order_id = o.id),
        'canRequestRefund', o.status = 'PAID' AND NOT EXISTS (SELECT 1 FROM refunds r WHERE r.order_id = o.id)
            AND (o.chat_uses = 0 OR EXISTS (SELECT 1 FROM chat_credit_grants WHERE order_id = o.id AND remaining = issued))
            AND (o.vip_days = 0 OR (NOT EXISTS (SELECT 1 FROM vip_ledger_review WHERE user_id = o.user_id)
                AND EXISTS (SELECT 1 FROM vip_grants WHERE order_id = o.id)))
    )
$$;

CREATE OR REPLACE FUNCTION catalog() RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT coalesce(jsonb_agg(jsonb_build_object('id', id, 'name', name, 'amountMinor', amount_minor,
        'currency', currency, 'vipDays', vip_days, 'chatUses', chat_uses) ORDER BY id), '[]'::jsonb)
    FROM products WHERE active
$$;

CREATE OR REPLACE FUNCTION entitlements(buyer text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object(
        'vipUntil', (SELECT vip_until FROM memberships WHERE user_id = buyer),
        'chatCreditRemaining', (SELECT coalesce(sum(remaining), 0) FROM spendable_chat_credits WHERE user_id = buyer),
        'purchases', (SELECT coalesce(jsonb_agg(jsonb_build_object('orderId', order_id, 'productId', product_id,
            'grantedAt', granted_at, 'refundedAt', refunded_at) ORDER BY granted_at DESC, order_id DESC), '[]'::jsonb)
            FROM (SELECT * FROM purchases WHERE user_id = buyer ORDER BY granted_at DESC, order_id DESC LIMIT 50) p)
    )
$$;

COMMIT;
