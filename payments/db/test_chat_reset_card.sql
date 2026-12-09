\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pay, pg_catalog;

DO $$
DECLARE
    buyer text := 'test-chat-reset';
    first_order uuid;
    second_order uuid;
    bought_at bigint;
    outcome text;
    requested jsonb;
BEGIN
    UPDATE products SET active = true WHERE id = 'chat-reset-100' AND amount_minor = 100 AND chat_uses = 100;
    ASSERT FOUND, 'The reset card must sell 100 uses for CNY 1';
    first_order := reserve_order(buyer, 'chat-reset-100', 60, 1, 'mock');
    SELECT created_at INTO bought_at FROM orders WHERE id = first_order;
    ASSERT chat_credit_balance(buyer) = 0;
    ASSERT NOT confirm_payment(first_order, 'mock', 99, 'CNY', bought_at);
    ASSERT confirm_payment(first_order, 'mock', 100, 'CNY', bought_at);
    ASSERT confirm_payment(first_order, 'mock', 100, 'CNY', bought_at);
    ASSERT chat_credit_balance(buyer) = 100;
    ASSERT chat_credit_balance('another-user') = 0;
    ASSERT consume_chat_credit(buyer) = 99;
    SELECT r.outcome INTO outcome FROM reserve_refund(first_order, buyer, 'mock') r;
    ASSERT outcome = 'UNAVAILABLE', 'A partly used card cannot be refunded';
    ASSERT (find_order(first_order, buyer) ->> 'canRequestRefund')::boolean = false;

    second_order := reserve_order(buyer, 'chat-reset-100', 60, 1, 'mock');
    ASSERT confirm_payment(second_order, 'mock', 100, 'CNY', epoch_now());
    ASSERT chat_credit_balance(buyer) = 199;
    SELECT r.outcome, r.response INTO outcome, requested FROM reserve_refund(second_order, buyer, 'mock') r;
    ASSERT outcome = 'OK';
    ASSERT chat_credit_balance(buyer) = 99, 'A pending refund suspends the unused card';
    PERFORM claim_refund((requested ->> 'id')::uuid, 1);
    ASSERT finish_refund((requested ->> 'id')::uuid, 'mock', 100, 'CNY', 'SUCCEEDED');
    ASSERT chat_credit_balance(buyer) = 99;

    FOR left_count IN REVERSE 98..0 LOOP
        ASSERT consume_chat_credit(buyer) = left_count;
    END LOOP;
    ASSERT consume_chat_credit(buyer) IS NULL;
END
$$;

ROLLBACK;
