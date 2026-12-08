BEGIN;
SET LOCAL search_path = pay, pg_catalog;

CREATE TABLE order_feedback (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL REFERENCES orders(id),
    category text NOT NULL CHECK (category IN ('PAYMENT_STATUS', 'REFUND_STATUS', 'ENTITLEMENT', 'OTHER')),
    message text NOT NULL CHECK (char_length(btrim(message, E' \t\r\n')) BETWEEN 1 AND 500),
    status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'RESOLVED')),
    created_at bigint NOT NULL,
    resolution text CHECK (char_length(btrim(resolution, E' \t\r\n')) BETWEEN 1 AND 500),
    resolved_at bigint,
    resolved_by text,
    CHECK ((status = 'RESOLVED' AND resolution IS NOT NULL AND resolved_at IS NOT NULL AND resolved_by IS NOT NULL)
        OR (status = 'OPEN' AND resolution IS NULL AND resolved_at IS NULL AND resolved_by IS NULL))
);
CREATE UNIQUE INDEX one_open_feedback_per_category ON order_feedback(order_id, category) WHERE status = 'OPEN';
CREATE INDEX order_feedback_history ON order_feedback(order_id, created_at DESC, id DESC);
CREATE INDEX open_feedback_queue ON order_feedback(created_at, id) WHERE status = 'OPEN';

CREATE FUNCTION feedback_response(f order_feedback) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT jsonb_build_object('id', f.id, 'orderId', f.order_id, 'category', f.category, 'message', f.message,
        'status', f.status, 'createdAt', f.created_at, 'resolution', f.resolution, 'resolvedAt', f.resolved_at)
$$;

CREATE FUNCTION submit_order_feedback(merchant_order uuid, buyer text, topic text, details text) RETURNS jsonb
LANGUAGE plpgsql SET search_path = pay, pg_catalog AS $$
DECLARE
    ticket order_feedback;
BEGIN
    PERFORM 1 FROM orders WHERE id = merchant_order AND user_id = buyer FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT * INTO ticket FROM order_feedback WHERE order_id = merchant_order AND category = topic AND status = 'OPEN';
    IF NOT FOUND THEN
        INSERT INTO order_feedback (order_id, category, message, created_at)
        VALUES (merchant_order, topic, details, epoch_now()) RETURNING * INTO ticket;
    END IF;
    RETURN feedback_response(ticket);
END
$$;

CREATE FUNCTION list_order_feedback(merchant_order uuid, buyer text) RETURNS jsonb
LANGUAGE sql STABLE SET search_path = pay, pg_catalog AS $$
    SELECT (SELECT coalesce(jsonb_agg(feedback_response(f) ORDER BY f.created_at DESC, f.id DESC), '[]'::jsonb)
        FROM (SELECT * FROM order_feedback WHERE order_id = o.id ORDER BY created_at DESC, id DESC LIMIT 20) f)
    FROM orders o WHERE o.id = merchant_order AND o.user_id = buyer
$$;

-- Called by an internal operator using their own database role. There is no public resolve endpoint.
CREATE FUNCTION resolve_order_feedback(ticket_id uuid, reply text) RETURNS boolean
LANGUAGE sql SET search_path = pay, pg_catalog AS $$
    WITH resolved AS (
        UPDATE order_feedback SET status = 'RESOLVED', resolution = btrim(reply, E' \t\r\n'),
            resolved_at = epoch_now(), resolved_by = current_user
        WHERE id = ticket_id AND status = 'OPEN' AND char_length(btrim(reply, E' \t\r\n')) BETWEEN 1 AND 500
        RETURNING id
    )
    SELECT EXISTS (SELECT 1 FROM resolved)
$$;
REVOKE EXECUTE ON FUNCTION resolve_order_feedback(uuid, text) FROM PUBLIC;

COMMIT;
