package cn.myzhisui.pay;

import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.util.UUID;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
record RefundController(RefundService refunds, SignedMessages signatures) {
    @PostMapping("/api/pay/v1/orders/{id}/refunds")
    ResponseEntity<String> requestRefund(HttpServletRequest request, @PathVariable String id) throws IOException {
        String buyer = signatures.identify(request.getHeader(HttpHeaders.AUTHORIZATION));
        UUID order = PaymentController.parseId(id);
        PaymentController.requireEmptyBody(request);
        return PaymentController.response(refunds.request(buyer, order));
    }

    @GetMapping("/api/pay/v1/refunds/{id}")
    ResponseEntity<String> getRefund(HttpServletRequest request, @PathVariable String id) {
        return PaymentController.response(refunds.find(signatures.identify(request.getHeader(HttpHeaders.AUTHORIZATION)),
            PaymentController.parseId(id)));
    }
}
