package cn.myzhisui.pay;

import java.util.UUID;

interface PaymentChannel {
    record Order(UUID id, String productName, int amountMinor, String currency, long expiresAt,
                 boolean expired, boolean cancelRequested) {}
    record Receipt(UUID orderId, String transactionId, int amountMinor, String currency, long paidAt) {}
    record Status(boolean closed, Receipt receipt) {}

    String id();

    // Repeated calls for the same merchant order must be safe.
    String prepare(Order order);

    // On timeout or requested cancellation, confirm closure or return a previously accepted payment.
    // Use bounded network calls and make repeated closure requests safe.
    Status check(Order order);
}
