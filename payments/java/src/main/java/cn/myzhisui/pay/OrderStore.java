package cn.myzhisui.pay;

import java.util.List;
import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

@Component
record OrderStore(JdbcTemplate db) {
    record Snapshot(PaymentChannel.Order payment, String channel, String status, String response) {
        boolean open() {
            return "CREATED".equals(status) || "PENDING".equals(status);
        }
    }

    UUID reserve(String buyer, String product, String channel, int ttl, int interval) {
        return db.queryForObject("SELECT pay.reserve_order(?, ?, ?, ?, ?)", UUID.class,
            buyer, product, ttl, interval, channel);
    }

    Snapshot snapshot(UUID order) {
        return db.queryForObject("""
            SELECT id, product_name, amount_minor, currency, expires_at, expires_at <= pay.epoch_now() AS expired,
                   cancel_requested_at IS NOT NULL AS cancel_requested,
                   payment_channel, status, pay.order_response(o)::text AS response
            FROM pay.orders o WHERE id = ?
            """, (row, index) -> new Snapshot(new PaymentChannel.Order(row.getObject("id", UUID.class),
                row.getString("product_name"), row.getInt("amount_minor"), row.getString("currency"),
                row.getLong("expires_at"), row.getBoolean("expired"), row.getBoolean("cancel_requested")), row.getString("payment_channel"),
                row.getString("status"), row.getString("response")), order);
    }

    String prepare(UUID order, String form) {
        return result("SELECT pay.prepare_order(?, ?::jsonb)::text", order, form);
    }

    String recordReceipt(String channel, PaymentChannel.Receipt receipt, String source) {
        return result("SELECT pay.record_payment_evidence(?, ?, ?, ?, ?, ?, ?, NULL)",
            receipt.orderId(), channel, receipt.transactionId(), receipt.amountMinor(), receipt.currency(),
            receipt.paidAt(), source);
    }

    void advance(Snapshot order, boolean closed, int interval) {
        db.query("SELECT pay.advance_check(?, ?, ?, ?, ?)", rows -> { }, order.payment().id(), order.channel(),
            closed, interval, order.payment().cancelRequested());
    }

    List<UUID> due() {
        return db.queryForList("""
            SELECT id FROM pay.orders WHERE status IN ('CREATED', 'PENDING')
            AND next_check_at <= floor(extract(epoch FROM statement_timestamp()))::bigint
            ORDER BY next_check_at, id LIMIT 100
            """, UUID.class);
    }

    boolean claim(UUID order, int leaseSeconds) {
        return Boolean.TRUE.equals(db.queryForObject("SELECT pay.claim_order_check(?, ?)", Boolean.class,
            order, leaseSeconds));
    }

    boolean ready() {
        return Boolean.TRUE.equals(db.queryForObject("""
            SELECT to_regprocedure('pay.claim_order_check(uuid,integer)') IS NOT NULL
            AND to_regprocedure('pay.claim_refund(uuid,integer)') IS NOT NULL
            AND to_regprocedure('pay.submit_order_feedback(uuid,text,text,text)') IS NOT NULL
            AND to_regprocedure('pay.request_order_cancellation(uuid,text)') IS NOT NULL
            AND to_regprocedure('pay.record_payment_evidence(uuid,text,text,integer,text,bigint,text,text)') IS NOT NULL
            """, Boolean.class));
    }

    String catalog() {
        return result("SELECT pay.catalog()::text");
    }

    String find(String buyer, UUID order) {
        return result("SELECT pay.find_order(?, ?)::text", order, buyer);
    }

    String cancel(String buyer, UUID order) {
        return result("SELECT pay.request_order_cancellation(?, ?)::text", order, buyer);
    }

    String list(String buyer) {
        return result("SELECT pay.list_orders(?)::text", buyer);
    }

    String entitlements(String buyer) {
        return result("SELECT pay.entitlements(?)::text", buyer);
    }

    private String result(String query, Object... args) {
        return db.queryForObject(query, String.class, args);
    }
}
