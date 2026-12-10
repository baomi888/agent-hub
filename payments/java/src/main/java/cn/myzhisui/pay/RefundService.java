package cn.myzhisui.pay;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

@Service
class RefundService {
    private static final Logger LOG = LoggerFactory.getLogger(RefundService.class);
    private final JdbcTemplate db;
    private final Map<String, RefundChannel> channels;
    private final int checkSeconds;

    RefundService(JdbcTemplate db, List<RefundChannel> adapters, PaymentSettings settings) {
        this.db = db;
        channels = adapters.stream().collect(Collectors.toUnmodifiableMap(RefundChannel::id, Function.identity()));
        checkSeconds = settings.checkSeconds();
    }

    String request(String buyer, UUID order) {
        String channel = db.query("SELECT payment_channel FROM pay.orders WHERE id = ? AND user_id = ?",
            rows -> rows.next() ? rows.getString(1) : null, order, buyer);
        if (channel == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        if (!channels.containsKey(channel)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        return db.queryForObject("SELECT outcome, response::text FROM pay.reserve_refund(?, ?, ?)",
            (row, index) -> switch (row.getString(1)) {
                case "OK" -> row.getString(2);
                case "MISSING" -> throw new ResponseStatusException(HttpStatus.NOT_FOUND);
                default -> throw new ResponseStatusException(HttpStatus.CONFLICT);
            }, order, buyer, channel);
    }

    String find(String buyer, UUID refund) {
        String result = db.queryForObject("SELECT pay.find_refund(?, ?)::text", String.class, refund, buyer);
        if (result == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return result;
    }

    void finish(String channel, RefundChannel.Result result) {
        if (!Boolean.TRUE.equals(db.queryForObject("SELECT pay.finish_refund(?, ?, ?, ?, ?)", Boolean.class,
            result.id(), channel, result.amountMinor(), result.currency(), result.status()))) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
    }

    @Scheduled(fixedDelayString = "${PAY_CHECK_SECONDS:10}", timeUnit = TimeUnit.SECONDS)
    void reconcileRefunds() {
        var due = db.queryForList("""
            SELECT id FROM pay.refunds WHERE status IN ('REQUESTED', 'PROCESSING')
            AND next_check_at <= floor(extract(epoch FROM statement_timestamp()))::bigint
            ORDER BY next_check_at, id LIMIT 100
            """, UUID.class);
        for (UUID id : due) {
            try {
                check(id);
            } catch (RuntimeException exception) {
                LOG.warn("Refund reconciliation failed for {}", id, exception);
            }
        }
    }

    private void check(UUID id) {
        RefundChannel.Request refund = db.query("""
            SELECT r.id, r.order_id, r.channel, r.amount_minor, r.currency, c.transaction_id
            FROM pay.claim_refund(?, ?) r LEFT JOIN pay.closed_payment_cases c ON c.refund_id = r.id
            """, row -> row.next() ? new RefundChannel.Request(row.getObject(1, UUID.class),
                row.getObject(2, UUID.class), row.getString(3), row.getInt(4), row.getString(5), row.getString(6)) : null,
            id, Math.max(2 * checkSeconds, 15));
        if (refund == null) {
            return;
        }
        RefundChannel adapter = channels.get(refund.channel());
        if (adapter == null) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        }
        RefundChannel.Result result = adapter.refundResult(id);
        if (result != null) {
            if (!id.equals(result.id())) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "Channel returned a different refund");
            }
            finish(refund.channel(), result);
            return;
        }
        adapter.submitRefund(refund);
        db.query("SELECT pay.defer_refund(?, ?)", row -> { }, id, checkSeconds);
    }
}
