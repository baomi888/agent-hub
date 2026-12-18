package cn.myzhisui.pay;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
record PaymentSettings(byte[] identitySecret, String defaultChannel, String hubOrigin, int ttlSeconds, int checkSeconds) {
    @Autowired
    PaymentSettings(
        @Value("${PAY_IDENTITY_SECRET:}") String identitySecret,
        @Value("${PAY_DEFAULT_CHANNEL:mock}") String defaultChannel,
        @Value("${PAY_HUB_ORIGIN:https://myzhisui.cn}") String hubOrigin,
        @Value("${PAY_ORDER_TTL_SECONDS:900}") int ttlSeconds,
        @Value("${PAY_CHECK_SECONDS:10}") int checkSeconds
    ) {
        this(identitySecret.getBytes(StandardCharsets.UTF_8), defaultChannel,
            hubOrigin, ttlSeconds, checkSeconds);
        if (this.identitySecret.length < 32 || ttlSeconds < 2 || ttlSeconds > 86400
            || checkSeconds < 1 || checkSeconds > 300) {
            throw new IllegalArgumentException("Configure a payment identity secret and valid durations");
        }
        URI uri = URI.create(hubOrigin);
        boolean local = "localhost".equals(uri.getHost()) || "127.0.0.1".equals(uri.getHost());
        if (uri.getHost() == null || uri.getUserInfo() != null || !"".equals(uri.getRawPath())
            || uri.getRawQuery() != null || uri.getRawFragment() != null
            || !("https".equals(uri.getScheme()) || local && "http".equals(uri.getScheme()))) {
            throw new IllegalArgumentException("PAY_HUB_ORIGIN must be a valid origin with no trailing slash");
        }
    }
}
