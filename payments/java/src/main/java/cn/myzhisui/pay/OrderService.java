package cn.myzhisui.pay;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

@Service
class OrderService {
    private static final Logger LOG = LoggerFactory.getLogger(OrderService.class);
    private final JdbcTemplate db;
    private final PaymentSettings settings;
    private final ObjectMapper json;
    private final SignedMessages signatures;

    OrderService(JdbcTemplate db, PaymentSettings settings, ObjectMapper json, SignedMessages signatures) {
        this.db = db;
        this.settings = settings;
        this.json = json;
        this.signatures = signatures;
    }

    String catalog() {
        return result("SELECT pay.catalog()::text");
    }

    String checkout(String buyer, String product) {
        UUID order = db.queryForObject("SELECT pay.reserve_order(?, ?, ?, ?)", UUID.class,
            buyer, product, settings.ttlSeconds(), settings.checkSeconds());
        if (order == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        String form = json.createObjectNode().put("method", "POST")
            .put("action", "/api/pay/v1/orders/" + order + "/simulate").toString();
        return result("SELECT pay.prepare_order(?, ?::jsonb)::text", order, form);
    }

    String find(String buyer, UUID order) {
        String found = result("SELECT pay.find_order(?, ?)::text", order, buyer);
        if (found == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return found;
    }

    String list(String buyer) {
        return result("SELECT pay.list_orders(?)::text", buyer);
    }

    String entitlements(String buyer) {
        return result("SELECT pay.entitlements(?)::text", buyer);
    }

    String simulate(String buyer, UUID order, boolean notify) {
        String status = result("SELECT pay.simulate_payment(?, ?)", order, buyer);
        if ("MISSING".equals(status)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        if (!"RECORDED".equals(status)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        if (notify) {
            var receipt = db.queryForObject("SELECT amount_minor, currency FROM pay.mock_receipts WHERE order_id = ?",
                (row, index) -> new SignedMessages.PaymentNotice(order, row.getInt(1), row.getString(2)), order);
            notify(signatures.simulatedCallback(receipt));
        }
        return find(buyer, order);
    }

    void notify(SignedMessages.PaymentNotice notice) {
        if (!Boolean.TRUE.equals(db.queryForObject("SELECT pay.confirm_payment(?, ?, ?)", Boolean.class,
            notice.orderId(), notice.amountMinor(), notice.currency()))) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
    }

    @Scheduled(fixedDelayString = "${PAY_CHECK_SECONDS:10}", timeUnit = java.util.concurrent.TimeUnit.SECONDS)
    void checkOrders() {
        var due = db.queryForList("""
            SELECT id FROM pay.orders WHERE status IN ('CREATED', 'PENDING')
            AND next_check_at <= floor(extract(epoch FROM statement_timestamp()))::bigint
            ORDER BY next_check_at, id LIMIT 100
            """, UUID.class);
        for (UUID order : due) {
            try {
                reconcile(order);
            } catch (DataAccessException exception) {
                LOG.warn("Order reconciliation failed for {}", order, exception);
            }
        }
    }

    private void reconcile(UUID order) {
        db.query("SELECT pay.reconcile(?, ?)", (rows) -> { }, order, settings.checkSeconds());
    }

    boolean ready() {
        return Boolean.TRUE.equals(db.queryForObject(
            "SELECT to_regprocedure('pay.entitlements(text)') IS NOT NULL", Boolean.class));
    }

    private String result(String query, Object... args) {
        return db.queryForObject(query, String.class, args);
    }
}
