-- Run on a test database after applying the payment migrations.
BEGIN;
DO $$
<<test_channel_boundary>>
DECLARE
    order_id uuid;
    expired_order uuid;
    payment_time bigint;
    buyer text := gen_random_uuid()::text;
BEGIN
    order_id := pay.reserve_order(buyer, 'vip-30d', 60, 5, 'example-channel');
    IF pay.reserve_order(buyer, 'vip-30d', 60, 5, 'mock') IS DISTINCT FROM order_id THEN
        RAISE EXCEPTION 'An open order must retain its original channel';
    END IF;
    payment_time := pay.epoch_now();
    IF pay.confirm_payment(order_id, 'mock', 1900, 'CNY', payment_time) THEN
        RAISE EXCEPTION 'A receipt cannot settle an order from another channel';
    END IF;
    IF NOT pay.confirm_payment(order_id, 'example-channel', 1900, 'CNY', payment_time)
        OR NOT pay.confirm_payment(order_id, 'example-channel', 1900, 'CNY', payment_time) THEN
        RAISE EXCEPTION 'A verified receipt must settle even without a locally saved form or simulated receipt';
    END IF;
    IF (SELECT count(*) FROM pay.outbox o WHERE o.order_id = test_channel_boundary.order_id) <> 1
        OR (SELECT count(*) FROM pay.purchases p WHERE p.order_id = test_channel_boundary.order_id) <> 1
        OR (SELECT vip_until FROM pay.memberships WHERE user_id = buyer) IS DISTINCT FROM payment_time + 2592000 THEN
        RAISE EXCEPTION 'The paid event must grant the order exactly once';
    END IF;

    expired_order := pay.reserve_order(buyer, 'practice-pack', 60, 5, 'example-channel');
    UPDATE pay.orders SET expires_at = payment_time - 1, created_at = payment_time - 61,
        next_check_at = payment_time - 1 WHERE id = expired_order;
    IF NOT pay.claim_order_check(expired_order, 15) THEN
        RAISE EXCEPTION 'A due check must be claimable';
    END IF;
    IF pay.claim_order_check(expired_order, 15) THEN
        RAISE EXCEPTION 'A failed check must not keep blocking the head of the queue';
    END IF;
    PERFORM pay.advance_check(expired_order, 'example-channel', false, 5);
    IF (SELECT status FROM pay.orders WHERE id = expired_order) <> 'CREATED' THEN
        RAISE EXCEPTION 'The local deadline alone must not close an unconfirmed channel order';
    END IF;
    PERFORM pay.advance_check(expired_order, 'example-channel', true, 5);
    IF (SELECT status FROM pay.orders WHERE id = expired_order) <> 'CLOSED' THEN
        RAISE EXCEPTION 'A channel-confirmed timeout must close the order';
    END IF;
END
$$;
ROLLBACK;
