package cn.myzhisui.pay;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

@Component
@ConditionalOnProperty(name = "PAY_ENABLE_MOCK", havingValue = "true")
class MockRefundChannel implements RefundChannel {
    private final JdbcTemplate db;
    private final SignedMessages signatures;
    private final byte[] secret;

    MockRefundChannel(JdbcTemplate db, SignedMessages signatures, @Value("${PAY_CALLBACK_SECRET:}") String secret) {
        this.db = db;
        this.signatures = signatures;
        this.secret = secret.getBytes(StandardCharsets.UTF_8);
    }

    @Override
    public String id() {
        return "mock";
    }

    @Override
    public void submitRefund(Request refund) {
        db.update("""
            INSERT INTO pay.mock_refund_receipts (refund_id, amount_minor, currency)
            SELECT id, amount_minor, currency FROM pay.refunds WHERE id = ? AND channel = 'mock' AND status = 'PROCESSING'
            ON CONFLICT (refund_id) DO NOTHING
            """, refund.id());
    }

    @Override
    public Result refundResult(UUID refund) {
        return db.query("SELECT amount_minor, currency FROM pay.mock_refund_receipts WHERE refund_id = ?", rows ->
            rows.next() ? new Result(refund, rows.getInt(1), rows.getString(2), "SUCCEEDED") : null, refund);
    }

    Result verifyCallback(byte[] body, String signature) {
        if (!SignedMessages.matches(secret, body, signature)) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        }
        JsonNode value;
        try {
            value = signatures.read(body, JsonNode.class);
        } catch (IOException exception) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        JsonNode amount = value.path("amountMinor");
        String refundId = value.path("refundId").textValue();
        if (value.size() != 3 || refundId == null || !amount.isIntegralNumber() || !amount.canConvertToInt()
            || amount.intValue() < 1 || !"CNY".equals(value.path("currency").textValue())) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        Result result = refundResult(PaymentController.parseId(refundId));
        if (result == null || result.amountMinor() != amount.intValue() || !"CNY".equals(result.currency())) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        return result;
    }
}

@RestController
@ConditionalOnProperty(name = "PAY_ENABLE_MOCK", havingValue = "true")
record MockRefundController(MockRefundChannel mock, RefundService refunds) {
    @PostMapping(path = "/api/pay/v1/channels/mock/refund-notify", consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<Void> refundNotify(HttpServletRequest request) throws IOException {
        refunds.finish(mock.id(), mock.verifyCallback(PaymentController.readBody(request), request.getHeader("X-Pay-Signature")));
        return ResponseEntity.noContent().build();
    }
}
