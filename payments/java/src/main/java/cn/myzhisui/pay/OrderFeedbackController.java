package cn.myzhisui.pay;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@RestController
record OrderFeedbackController(JdbcTemplate db, SignedMessages signatures) {
    private static final String PATH = "/api/pay/v1/orders/{id}/feedback";
    private static final Set<String> CATEGORIES = Set.of("PAYMENT_STATUS", "REFUND_STATUS", "ENTITLEMENT", "OTHER");

    @GetMapping(PATH)
    ResponseEntity<String> listFeedback(HttpServletRequest request, @PathVariable String id) {
        String buyer = signatures.identify(request.getHeader(HttpHeaders.AUTHORIZATION));
        return response(db.queryForObject("SELECT pay.list_order_feedback(?, ?)::text",
            String.class, PaymentController.parseId(id), buyer));
    }

    @PostMapping(path = PATH, consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<String> submitFeedback(HttpServletRequest request, @PathVariable String id) {
        String buyer = signatures.identify(request.getHeader(HttpHeaders.AUTHORIZATION));
        UUID order = PaymentController.parseId(id);
        JsonNode body;
        try {
            body = signatures.read(PaymentController.readBody(request), JsonNode.class);
        } catch (IOException exception) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        String category = body.path("category").textValue();
        String details = body.path("message").textValue();
        if (body.size() != 2 || category == null || !CATEGORIES.contains(category) || details == null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        String message = details.replaceAll("^[ \\t\\r\\n]+|[ \\t\\r\\n]+$", "");
        if (message.isEmpty() || message.codePointCount(0, message.length()) > 500 || message.indexOf(0) >= 0) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        }
        return response(db.queryForObject("SELECT pay.submit_order_feedback(?, ?, ?, ?)::text",
            String.class, order, buyer, category, message));
    }

    private ResponseEntity<String> response(String value) {
        if (value == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        return PaymentController.response(value);
    }
}
