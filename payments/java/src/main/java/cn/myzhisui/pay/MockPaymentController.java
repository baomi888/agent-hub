package cn.myzhisui.pay;

import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
@ConditionalOnProperty(name = "PAY_ENABLE_MOCK", havingValue = "true")
record MockPaymentController(MockPaymentChannel mock, OrderService orders, SignedMessages signatures) {
    @PostMapping("/api/pay/v1/orders/{id}/simulate")
    ResponseEntity<String> simulate(HttpServletRequest request, @PathVariable UUID id,
                                    @RequestParam(defaultValue = "true") String notify) throws IOException {
        if (!"true".equals(notify) && !"false".equals(notify)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        String buyer = signatures.identify(request.getHeader(HttpHeaders.AUTHORIZATION));
        mock.simulate(id, buyer);
        if ("true".equals(notify)) {
            orders.confirm(mock.id(), mock.simulatedCallback(id));
        }
        return PaymentController.response(orders.find(buyer, id));
    }

    @PostMapping(path = "/api/pay/v1/channels/mock/notify", consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<Void> notify(HttpServletRequest request) throws IOException {
        orders.confirm(mock.id(), mock.verifyCallback(PaymentController.readBody(request), request.getHeader("X-Pay-Signature")));
        return ResponseEntity.noContent().build();
    }
}
