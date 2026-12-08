package cn.myzhisui.pay;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Base64;
import java.util.HexFormat;
import java.util.UUID;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

@Component
record SignedMessages(PaymentSettings settings, ObjectMapper json) {
    record Credential(String sub, String aud, long exp) {}
    record PaymentNotice(UUID orderId, int amountMinor, String currency) {}

    String identify(String authorization) {
        if (authorization == null || !authorization.startsWith("Bearer ") || authorization.length() > 2048) {
            throw denied();
        }
        String[] parts = authorization.substring(7).split("\\.", -1);
        if (parts.length != 2 || !matches(settings.identitySecret(), parts[0].getBytes(StandardCharsets.US_ASCII), parts[1])) {
            throw denied();
        }
        try {
            Credential value = read(Base64.getUrlDecoder().decode(parts[0]), Credential.class);
            long now = Instant.now().getEpochSecond();
            if (value == null || value.sub() == null || !value.sub().matches("[A-Za-z0-9_-]{1,128}")
                || !"zhisui-pay".equals(value.aud()) || value.exp() <= now || value.exp() > now + 300) {
                throw denied();
            }
            return value.sub();
        } catch (IOException | IllegalArgumentException exception) {
            throw denied();
        }
    }

    PaymentNotice verifyNotice(byte[] body, String signature) {
        if (!matches(settings.callbackSecret(), body, signature)) {
            throw denied();
        }
        try {
            JsonNode value = read(body, JsonNode.class);
            JsonNode order = value.path("orderId");
            JsonNode amount = value.path("amountMinor");
            if (value.size() == 3 && order.isTextual() && amount.isIntegralNumber() && amount.canConvertToInt()
                && amount.intValue() > 0 && "CNY".equals(value.path("currency").textValue())) {
                UUID id = UUID.fromString(order.textValue());
                if (id.toString().equalsIgnoreCase(order.textValue())) {
                    return new PaymentNotice(id, amount.intValue(), "CNY");
                }
            }
        } catch (IOException | IllegalArgumentException ignored) {
            // Return the same error for an invalid body or missing fields.
        }
        throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Invalid payment notice");
    }

    PaymentNotice simulatedCallback(PaymentNotice receipt) {
        try {
            byte[] body = json.writeValueAsBytes(receipt);
            String signature = HexFormat.of().formatHex(sign(settings.callbackSecret(), body));
            return verifyNotice(body, signature);
        } catch (JsonProcessingException exception) {
            throw new IllegalStateException(exception);
        }
    }

    <T> T read(byte[] body, Class<T> type) throws IOException {
        return json.readerFor(type)
            .with(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .without(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
            .readValue(body);
    }

    private static boolean matches(byte[] key, byte[] body, String signature) {
        if (signature == null || !signature.matches("[0-9a-f]{64}")) {
            return false;
        }
        return MessageDigest.isEqual(sign(key, body), HexFormat.of().parseHex(signature));
    }

    private static byte[] sign(byte[] key, byte[] body) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return mac.doFinal(body);
        } catch (GeneralSecurityException exception) {
            throw new IllegalStateException(exception);
        }
    }

    private static ResponseStatusException denied() {
        return new ResponseStatusException(HttpStatus.UNAUTHORIZED);
    }
}
