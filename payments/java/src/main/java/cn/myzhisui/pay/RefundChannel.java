package cn.myzhisui.pay;

import java.util.UUID;

interface RefundChannel {
    record Request(UUID id, UUID orderId, String channel, int amountMinor, String currency, String transactionId) {}
    record Result(UUID id, int amountMinor, String currency, String status) {}

    String id();

    // Submit idempotently using the merchant refund ID and the original payment details.
    void submitRefund(Request refund);

    // An absent or nonfinal result stays in PROCESSING. Use bounded network calls.
    Result refundResult(UUID refund);
}
