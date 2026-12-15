package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"log"
	"math"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
	_ "time/tzdata"

	"github.com/redis/go-redis/v9"
)

var groupName = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
var credentialID = regexp.MustCompile(`^(google_maps|tavily|exa|firecrawl):[a-f0-9]{64}$`)

func main() {
	var err error
	switch {
	case len(os.Args) == 1:
		err = run()
	case os.Args[1] == "report":
		err = runReport(os.Args[2:], os.Stdout)
	default:
		err = errors.New("use gateway or gateway report")
	}
	if err != nil {
		log.Fatal(err)
	}
}

func openQuotaRedis() (*redis.Client, error) {
	options, err := redis.ParseURL(os.Getenv("RATE_LIMIT_REDIS_URL"))
	if err != nil {
		return nil, errors.New("configure a valid RATE_LIMIT_REDIS_URL")
	}
	options.MaxRetries = -1
	options.ContextTimeoutEnabled = true
	options.DialTimeout = time.Second
	options.ReadTimeout = time.Second
	options.WriteTimeout = time.Second
	options.PoolTimeout = time.Second
	return redis.NewClient(options), nil
}

func run() error {
	token, secret := os.Getenv("GATEWAY_SERVICE_TOKEN"), os.Getenv("GATEWAY_QUOTA_SECRET")
	if len(token) < 32 || len(secret) < 32 || token == secret {
		return errors.New("configure distinct gateway service and quota secrets of at least 32 characters")
	}
	client, err := openQuotaRedis()
	if err != nil {
		return err
	}
	defer client.Close()

	ratio, remaining, err := googleWarningSettings()
	if err != nil {
		return err
	}
	groups, budgets, localNominatim, err := providerSettings()
	if err != nil {
		return err
	}
	pacific, err := time.LoadLocation("America/Los_Angeles")
	if err != nil {
		return err
	}
	upstream := &http.Client{
		Transport: &http.Transport{
			DialContext:           (&net.Dialer{Timeout: 3 * time.Second, KeepAlive: 30 * time.Second}).DialContext,
			ForceAttemptHTTP2:     true,
			MaxIdleConns:          128,
			MaxIdleConnsPerHost:   32,
			MaxConnsPerHost:       64,
			IdleConnTimeout:       90 * time.Second,
			TLSHandshakeTimeout:   5 * time.Second,
			ResponseHeaderTimeout: 40 * time.Second,
		},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Timeout:       45 * time.Second,
	}
	defer upstream.CloseIdleConnections()
	handler := &gateway{
		client: upstream, quotas: redisQuota{client: client, warnRatio: ratio, warnRemaining: remaining},
		serviceToken: sha256.Sum256([]byte(token)),
		quotaSecret:  []byte(secret), billingGroups: groups, webBudgets: budgets,
		localNominatim: localNominatim, pacific: pacific, now: time.Now,
	}
	address := os.Getenv("GATEWAY_ADDR")
	if address == "" {
		address = "127.0.0.1:8080"
	}
	certFile, keyFile := os.Getenv("GATEWAY_TLS_CERT_FILE"), os.Getenv("GATEWAY_TLS_KEY_FILE")
	if (certFile == "") != (keyFile == "") {
		return errors.New("configure both TLS certificate and key")
	}
	server := &http.Server{
		Addr: address, Handler: handler, ReadHeaderTimeout: 3 * time.Second,
		ReadTimeout: 5 * time.Second, WriteTimeout: 55 * time.Second, IdleTimeout: 90 * time.Second,
		MaxHeaderBytes: 16 << 10,
	}
	listener, err := net.Listen("tcp", address)
	if err != nil {
		return err
	}
	defer listener.Close()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	done := make(chan error, 1)
	go func() {
		if certFile != "" {
			done <- server.ServeTLS(listener, certFile, keyFile)
		} else {
			done <- server.Serve(listener)
		}
	}()
	log.Printf("gateway listening on %s", listener.Addr())
	select {
	case err := <-done:
		return err
	case <-ctx.Done():
		grace, cancel := context.WithTimeout(context.Background(), 50*time.Second)
		defer cancel()
		return server.Shutdown(grace)
	}
}

func googleWarningSettings() (float64, int64, error) {
	ratio, remaining := 0.8, int64(500)
	if value := os.Getenv("GMAPS_QUOTA_WARN_RATIO"); value != "" {
		parsed, err := strconv.ParseFloat(value, 64)
		if err != nil || math.IsNaN(parsed) || parsed < 0 || parsed > 1 {
			return 0, 0, errors.New("GMAPS_QUOTA_WARN_RATIO must be from 0 to 1")
		}
		ratio = parsed
	}
	if value := os.Getenv("GMAPS_QUOTA_WARN_REMAINING"); value != "" {
		parsed, err := strconv.ParseInt(value, 10, 64)
		if err != nil || parsed < 0 {
			return 0, 0, errors.New("GMAPS_QUOTA_WARN_REMAINING must be a non-negative integer")
		}
		remaining = parsed
	}
	return ratio, remaining, nil
}

func providerSettings() (map[string]string, map[string]webBudget, *url.URL, error) {
	groups := map[string]string{}
	if value := os.Getenv("GATEWAY_BILLING_GROUPS"); value != "" {
		if json.Unmarshal([]byte(value), &groups) != nil || groups == nil {
			return nil, nil, nil, errors.New("invalid GATEWAY_BILLING_GROUPS")
		}
		for key, group := range groups {
			if !credentialID.MatchString(key) || !groupName.MatchString(group) {
				return nil, nil, nil, errors.New("invalid gateway billing group entry")
			}
		}
	}
	budgets := map[string]webBudget{}
	if value := os.Getenv("GATEWAY_WEB_BUDGETS"); value != "" {
		if json.Unmarshal([]byte(value), &budgets) != nil || budgets == nil {
			return nil, nil, nil, errors.New("invalid GATEWAY_WEB_BUDGETS")
		}
		for provider, budget := range budgets {
			if !hasWord("tavily exa firecrawl", provider) || budget.MonthlyLimit < 1 ||
				budget.MonthlyLimit > 1_000_000_000 || budget.SearchUnits < 1 ||
				budget.ExtractUnits < 1 || budget.SearchUnits > budget.MonthlyLimit || budget.ExtractUnits > budget.MonthlyLimit {
				return nil, nil, nil, errors.New("invalid gateway web budget entry")
			}
		}
	}
	var local *url.URL
	if value := os.Getenv("GATEWAY_LOCAL_NOMINATIM_URL"); value != "" {
		parsed, err := url.Parse(strings.TrimRight(value, "/") + "/search")
		if err != nil || parsed.Host == "" || parsed.User != nil || parsed.RawQuery != "" || parsed.ForceQuery || parsed.Fragment != "" ||
			(parsed.Scheme != "http" && parsed.Scheme != "https") || strings.EqualFold(strings.TrimRight(parsed.Hostname(), "."), "nominatim.openstreetmap.org") {
			return nil, nil, nil, errors.New("invalid local Nominatim base URL")
		}
		local = parsed
	}
	return groups, budgets, local, nil
}
