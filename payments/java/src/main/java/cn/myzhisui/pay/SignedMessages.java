package cn.myzhisui.pay;

import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Base64;
import java.util.HexFormat;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

@Component
record SignedMessages(PaymentSettings settings, ObjectMapper json) {
    record Credential(String sub, String aud, long exp) {}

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

    <T> T read(byte[] body, Class<T> type) throws IOException {
        return json.readerFor(type)
            .with(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .without(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
            .readValue(body);
    }

    static boolean matches(byte[] key, byte[] body, String signature) {
        if (signature == null || !signature.matches("[0-9a-f]{64}")) {
            return false;
        }
        return MessageDigest.isEqual(sign(key, body), HexFormat.of().parseHex(signature));
    }

    static byte[] sign(byte[] key, byte[] body) {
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
