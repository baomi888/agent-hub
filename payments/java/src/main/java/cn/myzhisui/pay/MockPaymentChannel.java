package cn.myzhisui.pay;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

@Component
@ConditionalOnProperty(name = "PAY_ENABLE_MOCK", havingValue = "true")
class MockPaymentChannel implements PaymentChannel {
    private static final Logger LOG = LoggerFactory.getLogger(MockPaymentChannel.class);
    private final JdbcTemplate db;
    private final ObjectMapper json;
    private final SignedMessages signatures;
    private final byte[] secret;

    MockPaymentChannel(JdbcTemplate db, ObjectMapper json, SignedMessages signatures, PaymentSettings settings,
                       @Value("${PAY_CALLBACK_SECRET:}") String secret) {
        this.db = db;
        this.json = json;
        this.signatures = signatures;
        this.secret = secret.getBytes(StandardCharsets.UTF_8);
        if (this.secret.length < 32 || Arrays.equals(this.secret, settings.identitySecret())) {
            throw new IllegalArgumentException("Configure a distinct mock callback secret");
        }
    }

    @Override
    public String id() {
        return "mock";
    }

    @Override
    public String prepare(Order order) {
        return json.createObjectNode().put("method", "POST")
            .put("action", "/api/pay/v1/orders/" + order.id() + "/simulate").toString();
    }

    @Override
    public Status check(Order order) {
        return db.queryForObject("SELECT * FROM pay.inspect_mock_order(?)", (row, index) -> {
            Long paidAt = row.getObject("paid_at", Long.class);
            Receipt receipt = paidAt == null ? null : new Receipt(order.id(), order.id().toString(), row.getInt("amount_minor"),
                row.getString("currency"), paidAt);
            return new Status(row.getBoolean("closed"), receipt);
        }, order.id());
    }

    @Scheduled(fixedDelayString = "${PAY_CHECK_SECONDS:10}", timeUnit = TimeUnit.SECONDS)
    void reconcileClosedPayments() {
        for (UUID order : db.queryForList("SELECT * FROM pay.reconcile_mock_closed_payments()", UUID.class)) {
            LOG.warn("Closed order payment discovered by ledger reconciliation, orderId={}", order);
        }
    }

    void simulate(UUID order, String buyer) {
        String status = db.queryForObject("SELECT pay.simulate_payment(?, ?)", String.class, order, buyer);
        if ("MISSING".equals(status)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        if (!"RECORDED".equals(status)) {
            throw new PaymentConflict(status);
        }
    }

    Receipt simulatedCallback(UUID order) throws IOException {
        Receipt record = receipt(order);
        if (!"CNY".equals(record.currency())) {
            throw new PaymentConflict("PAYMENT_CURRENCY_MISMATCH");
        }
        byte[] body = json.writeValueAsBytes(new Notice(record.orderId(), record.amountMinor(), record.currency()));
        return verifyCallback(body, HexFormat.of().formatHex(SignedMessages.sign(secret, body)));
    }

    Receipt verifyCallback(byte[] body, String signature) {
        if (!SignedMessages.matches(secret, body, signature)) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        }
        Notice notice = readNotice(body);
        Receipt record = receipt(notice.orderId());
        if (record.amountMinor() != notice.amountMinor() || !record.currency().equals(notice.currency())) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        return record;
    }

    private Receipt receipt(UUID order) {
        return db.query("SELECT amount_minor, currency, paid_at FROM pay.mock_receipts WHERE order_id = ?", rows -> {
            if (!rows.next()) {
                throw new ResponseStatusException(HttpStatus.CONFLICT);
            }
            return new Receipt(order, order.toString(), rows.getInt(1), rows.getString(2), rows.getLong(3));
        }, order);
    }

    private Notice readNotice(byte[] body) {
        try {
            JsonNode value = signatures.read(body, JsonNode.class);
            JsonNode order = value.path("orderId");
            JsonNode amount = value.path("amountMinor");
            if (value.size() == 3 && order.isTextual() && amount.isIntegralNumber() && amount.canConvertToInt()
                && amount.intValue() > 0 && "CNY".equals(value.path("currency").textValue())) {
                UUID id = UUID.fromString(order.textValue());
                if (id.toString().equalsIgnoreCase(order.textValue())) {
                    return new Notice(id, amount.intValue(), "CNY");
                }
            }
        } catch (IOException | IllegalArgumentException ignored) {
            // A malformed payload gets the same response as a missing field.
        }
        throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    }

    private record Notice(UUID orderId, int amountMinor, String currency) {}
}
