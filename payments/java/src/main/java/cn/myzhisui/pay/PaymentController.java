package cn.myzhisui.pay;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.util.Map;
import java.util.UUID;
import org.springframework.dao.DataAccessException;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
class PaymentController {
    private static final String API = "/api/pay/v1";
    private static final int MAX_BODY = 8192;
    private final OrderService orders;
    private final SignedMessages signatures;
    private final PaymentSettings settings;

    PaymentController(OrderService orders, SignedMessages signatures, PaymentSettings settings) {
        this.orders = orders;
        this.signatures = signatures;
        this.settings = settings;
    }

    @GetMapping("/healthz")
    ResponseEntity<Map<String, String>> health() {
        if (!orders.ready()) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE);
        }
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Map.of("status", "ok"));
    }

    @GetMapping(API + "/config")
    ResponseEntity<Map<String, String>> config() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Map.of("hubOrigin", settings.hubOrigin()));
    }

    @GetMapping(API + "/products")
    ResponseEntity<String> products() {
        return response(orders.catalog());
    }

    @PostMapping(path = API + "/orders", consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<String> checkout(HttpServletRequest request) throws IOException {
        String uid = user(request);
        JsonNode body;
        try {
            body = signatures.read(readBody(request), JsonNode.class);
        } catch (IOException exception) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        String product = body.path("productId").textValue();
        if (body.size() != 1 || product == null || !product.matches("[a-z0-9-]{1,60}")) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        return response(orders.checkout(uid, product));
    }

    @GetMapping(API + "/orders")
    ResponseEntity<String> list(HttpServletRequest request) {
        return response(orders.list(user(request)));
    }

    @GetMapping(API + "/orders/{id}")
    ResponseEntity<String> get(HttpServletRequest request, @PathVariable UUID id) {
        return response(orders.find(user(request), id));
    }

    @PostMapping(API + "/orders/{id}/cancel")
    ResponseEntity<String> cancelPayment(HttpServletRequest request, @PathVariable String id) throws IOException {
        String buyer = user(request);
        UUID order = parseId(id);
        requireEmptyBody(request);
        return response(orders.cancel(buyer, order));
    }

    @GetMapping(API + "/entitlements")
    ResponseEntity<String> entitlements(HttpServletRequest request) {
        return response(orders.entitlements(user(request)));
    }

    private String user(HttpServletRequest request) {
        return signatures.identify(request.getHeader(HttpHeaders.AUTHORIZATION));
    }

    static byte[] readBody(HttpServletRequest request) throws IOException {
        byte[] body = request.getInputStream().readNBytes(MAX_BODY + 1);
        if (body.length > MAX_BODY) {
            throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE);
        }
        return body;
    }

    static void requireEmptyBody(HttpServletRequest request) throws IOException {
        if (request.getInputStream().read() != -1) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
    }

    static ResponseEntity<String> response(String value) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).contentType(MediaType.APPLICATION_JSON).body(value);
    }

    static UUID parseId(String value) {
        try {
            UUID id = UUID.fromString(value);
            if (id.toString().equalsIgnoreCase(value)) {
                return id;
            }
        } catch (IllegalArgumentException ignored) {
            // Map all invalid IDs to the same client error.
        }
        throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    }
}

@RestControllerAdvice
class PaymentHttpErrors {
    @ExceptionHandler({ResponseStatusException.class, DataAccessException.class})
    ResponseEntity<Map<String, String>> apiFailure(Exception error) {
        var status = error instanceof ResponseStatusException failure ? failure.getStatusCode() : HttpStatus.SERVICE_UNAVAILABLE;
        String reason = HttpStatus.valueOf(status.value()).getReasonPhrase();
        Map<String, String> body = error instanceof PaymentConflict conflict
            ? Map.of("error", reason, "code", conflict.code)
            : Map.of("error", reason);
        return ResponseEntity.status(status).cacheControl(CacheControl.noStore()).body(body);
    }
}

final class PaymentConflict extends ResponseStatusException {
    final String code;

    PaymentConflict(String code) {
        super(HttpStatus.CONFLICT, code);
        this.code = code;
    }
}
