package main

import (
	"context"
	"database/sql"
	"errors"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"strconv"
	"time"

	_ "github.com/lib/pq"
)

type settings struct {
	identitySecret []byte
	defaultChannel string
	hubOrigin      string
	ttlSeconds     int
	checkSeconds   int
}

func env(key, fallback string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return fallback
}

func loadSettings() (settings, error) {
	ttl, ttlErr := strconv.Atoi(env("PAY_ORDER_TTL_SECONDS", "900"))
	interval, intervalErr := strconv.Atoi(env("PAY_CHECK_SECONDS", "10"))
	identity := os.Getenv("PAY_IDENTITY_SECRET")
	origin := env("PAY_HUB_ORIGIN", "https://myzhisui.cn")
	if len(identity) < 32 ||
		ttlErr != nil || intervalErr != nil || ttl < 2 || ttl > 86400 || interval < 1 || interval > 300 {
		return settings{}, errors.New("configure a payment identity secret and valid durations")
	}
	uri, err := url.Parse(origin)
	if err != nil || uri.Hostname() == "" || uri.User != nil || uri.Path != "" || uri.RawQuery != "" ||
		uri.ForceQuery || uri.Fragment != "" {
		return settings{}, errors.New("PAY_HUB_ORIGIN must be a valid origin with no trailing slash")
	}
	local := uri.Hostname() == "localhost" || uri.Hostname() == "127.0.0.1"
	if uri.Scheme != "https" && !(local && uri.Scheme == "http") {
		return settings{}, errors.New("PAY_HUB_ORIGIN must use HTTPS outside loopback")
	}
	return settings{[]byte(identity), env("PAY_DEFAULT_CHANNEL", mockChannelID), origin, ttl, interval}, nil
}

func main() {
	settings, err := loadSettings()
	if err != nil {
		log.Fatal(err)
	}
	address := net.JoinHostPort(env("PAY_BIND", "127.0.0.1"), env("PAY_PORT", "8090"))
	connection := url.URL{
		Scheme: "postgres", Host: net.JoinHostPort(env("PAY_DB_HOST", "127.0.0.1"), env("PAY_DB_PORT", "5432")),
		User:     url.UserPassword(env("PAY_DB_USER", "zhisui_pay"), os.Getenv("PAY_DB_PASSWORD")),
		Path:     "/" + env("PAY_DB_NAME", "zhisui_pay"),
		RawQuery: url.Values{"sslmode": {env("PAY_DB_SSLMODE", "require")}, "connect_timeout": {"5"}}.Encode(),
	}
	db, err := sql.Open("postgres", connection.String())
	if err != nil {
		log.Fatal("invalid PostgreSQL configuration")
	}
	defer db.Close()
	db.SetMaxOpenConns(10)
	db.SetMaxIdleConns(5)
	channels := make(map[string]paymentChannel)
	refundChannels := make(map[string]refundChannel)
	var mock *mockChannel
	if os.Getenv("PAY_ENABLE_MOCK") == "true" {
		secret := os.Getenv("PAY_CALLBACK_SECRET")
		if len(secret) < 32 || secret == string(settings.identitySecret) {
			log.Fatal("configure a distinct mock callback secret")
		}
		mock = &mockChannel{db, []byte(secret)}
		channels[mockChannelID] = mock
		refundChannels[mockChannelID] = mock
	}
	if channels[settings.defaultChannel] == nil {
		log.Fatal("PAY_DEFAULT_CHANNEL is not enabled")
	}
	orders := orderService{store{db}, channels, settings.defaultChannel, settings.ttlSeconds, settings.checkSeconds}
	refunds := refundService{store{db}, refundChannels, settings.checkSeconds}
	service := server{orders, refunds, settings, mock}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	go orders.checkOrders(ctx)
	go refunds.sweep(ctx)
	if mock != nil {
		go mock.reconcileClosedPayments(ctx, settings.checkSeconds)
	}
	instance := &http.Server{
		Addr: address, Handler: service.routes(env("PAY_WEB_ROOT", "../web")),
		ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second,
		WriteTimeout: 15 * time.Second, IdleTimeout: 60 * time.Second,
	}
	go func() {
		<-ctx.Done()
		deadline, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := instance.Shutdown(deadline); err != nil {
			log.Printf("HTTP shutdown: %v", err)
		}
	}()
	log.Printf("Payment store listening on %s", address)
	if err := instance.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}
