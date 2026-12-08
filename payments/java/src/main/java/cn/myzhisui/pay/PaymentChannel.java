package cn.myzhisui.pay;

import java.util.UUID;

interface PaymentChannel {
    record Order(UUID id, String productName, int amountMinor, String currency, long expiresAt, boolean expired) {}
    record Receipt(UUID orderId, int amountMinor, String currency, long paidAt) {}
    record Status(boolean closed, Receipt receipt) {}

    String id();

    // Repeated calls for the same merchant order must be safe.
    String prepare(Order order);

    // Use bounded network calls. Once expired, confirm closure or return a previously accepted payment.
    Status check(Order order);
}
