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
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

@Service
class OrderService {
    private static final Logger LOG = LoggerFactory.getLogger(OrderService.class);
    private final OrderStore store;
    private final PaymentSettings settings;
    private final Map<String, PaymentChannel> channels;

    OrderService(OrderStore store, PaymentSettings settings, List<PaymentChannel> adapters) {
        this.store = store;
        this.settings = settings;
        this.channels = adapters.stream().collect(Collectors.toUnmodifiableMap(PaymentChannel::id, Function.identity()));
        if (!channels.containsKey(settings.defaultChannel())) {
            throw new IllegalArgumentException("PAY_DEFAULT_CHANNEL is not enabled");
        }
    }

    String catalog() {
        return store.catalog();
    }

    String checkout(String buyer, String product) {
        var order = reserve(buyer, product);
        if (order.open() && order.payment().expired() && !order.payment().cancelRequested()) {
            reconcile(order);
            order = store.snapshot(order.payment().id());
        }
        if ("CLOSED".equals(order.status())) {
            order = reserve(buyer, product);
        }
        if (order.open() && order.payment().expired() && !order.payment().cancelRequested()) {
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
        if ("CREATED".equals(order.status()) && !order.payment().cancelRequested()) {
            return store.prepare(order.payment().id(), channel(order.channel()).prepare(order.payment()));
        }
        return order.response();
    }

    private OrderStore.Snapshot reserve(String buyer, String product) {
        UUID id = store.reserve(buyer, product, settings.defaultChannel(), settings.ttlSeconds(), settings.checkSeconds());
        if (id == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return store.snapshot(id);
    }

    String find(String buyer, UUID order) {
        String found = store.find(buyer, order);
        if (found == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return found;
    }

    String cancel(String buyer, UUID order) {
        String result = store.cancel(buyer, order);
        if (result == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return result;
    }

    String list(String buyer) {
        return store.list(buyer);
    }

    String entitlements(String buyer) {
        return store.entitlements(buyer);
    }

    void confirm(String channel, PaymentChannel.Receipt receipt, String source) {
        String outcome = store.recordReceipt(channel, receipt, source);
        switch (outcome) {
            case "CONFIRMED", "ANOMALY_KNOWN" -> { }
            case "ANOMALY_RECORDED" ->
                LOG.warn("Closed order payment discovered, orderId={}, channel={}, source={}", receipt.orderId(), channel, source);
            default -> throw new PaymentConflict(outcome);
        }
    }

    @Scheduled(fixedDelayString = "${PAY_CHECK_SECONDS:10}", timeUnit = TimeUnit.SECONDS)
    void checkOrders() {
        for (UUID id : store.due()) {
            try {
                if (store.claim(id, Math.max(2 * settings.checkSeconds(), 15))) {
                    reconcile(store.snapshot(id));
                }
            } catch (RuntimeException exception) {
                LOG.warn("Order reconciliation failed for {}", id, exception);
            }
        }
    }

    private void reconcile(OrderStore.Snapshot order) {
        if (!order.open()) {
            return;
        }
        var result = channel(order.channel()).check(order.payment());
        if (result.receipt() != null) {
            if (!order.payment().id().equals(result.receipt().orderId())) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "Channel returned a different order");
            }
            confirm(order.channel(), result.receipt(), "QUERY");
        } else {
            store.advance(order, result.closed(), settings.checkSeconds());
        }
    }

    boolean ready() {
        return store.ready();
    }

    private PaymentChannel channel(String id) {
        PaymentChannel adapter = channels.get(id);
        if (adapter == null) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Order payment channel is not enabled");
        }
        return adapter;
    }
}
