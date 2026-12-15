package main

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os/exec"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/redis/go-redis/v9"
)

func startRedis(t testing.TB, dir string) *redis.Client {
	t.Helper()
	binary, err := exec.LookPath("redis-server")
	if err != nil {
		t.Skip("Redis integration requires redis-server")
	}
	socket := filepath.Join(dir, "redis.sock")
	var startLog bytes.Buffer
	process := exec.Command(binary, "--port", "0", "--unixsocket", socket, "--unixsocketperm", "700",
		"--dir", dir, "--save", "", "--appendonly", "yes", "--appendfsync", "always")
	process.Stdout, process.Stderr = &startLog, &startLog
	if err := process.Start(); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- process.Wait() }()
	t.Cleanup(func() {
		_ = process.Process.Kill()
		<-done
	})
	client := redis.NewClient(&redis.Options{Network: "unix", Addr: socket, MaxRetries: -1})
	t.Cleanup(func() { client.Close() })
	deadline := time.Now().Add(4 * time.Second)
	for time.Now().Before(deadline) {
		if client.Ping(context.Background()).Err() == nil {
			return client
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatal("local Redis fixture did not become ready")
	return nil
}

func TestRedisGatewayConcurrentSharedBudget(t *testing.T) {
	client := startRedis(t, t.TempDir())
	var forwarded atomic.Int64
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		key := r.Header.Get("X-Api-Key")
		if key != "fixture-key-a" && key != "fixture-key-b" {
			t.Error("upstream did not receive the provider credential")
		}
		if r.Header.Get("Authorization") != "" {
			t.Error("upstream received the service credential")
		}
		forwarded.Add(1)
		io.WriteString(w, `{"ok":true}`)
	}))
	defer upstream.Close()
	target, _ := url.Parse(upstream.URL)
	g := testGateway(redisQuota{client: client}, &http.Client{Transport: transportFunc(func(req *http.Request) (*http.Response, error) {
		req.URL.Scheme, req.URL.Host = target.Scheme, target.Host
		return upstream.Client().Transport.RoundTrip(req)
	})})
	g.webBudgets["exa"] = webBudget{MonthlyLimit: 5, SearchUnits: 1, ExtractUnits: 1}
	a, b := fingerprint(g.quotaSecret, "exa", "fixture-key-a"), fingerprint(g.quotaSecret, "exa", "fixture-key-b")
	g.billingGroups["exa:"+a], g.billingGroups["exa:"+b] = "shared", "shared"

	const targetURL = "https://api.exa.ai/search"
	call := func(key string) int {
		return sendPayload(g, forwardPayload(targetURL, `{"query":"Otaru"}`,
			map[string]string{"X-Api-Key": key}), true).Code
	}
	if call("fixture-key-a") != 200 || call("fixture-key-b") != 200 {
		t.Fatal("first two calls should be admitted")
	}
	var requests sync.WaitGroup
	for i := range 40 {
		requests.Go(func() {
			key := "fixture-key-a"
			if i%2 == 0 {
				key = "fixture-key-b"
			}
			if status := call(key); status != 200 && status != 429 {
				t.Errorf("unexpected status %d", status)
			}
		})
	}
	requests.Wait()
	if got := forwarded.Load(); got != 5 {
		t.Fatalf("shared cap allowed %d upstream calls, want 5", got)
	}
	ctx := context.Background()
	keys := monthlyReservation(g.now(), "exa", "credits", a, "shared", 1, 5).keys
	used := client.MGet(ctx, keys[0], strings.Replace(keys[0], a, b, 1), keys[1]).Val()
	if len(used) != 3 || used[0] == nil || used[1] == nil || used[2] != "5" {
		t.Fatalf("missing per-credential or billing counters: %v", used)
	}
	if keys := client.Keys(ctx, "*fixture-key*").Val(); len(keys) != 0 {
		t.Fatal("Redis contains the raw provider credential")
	}

	// A rejected request and a corrupt counter leave the other counter intact.
	before := append([]any(nil), used...)
	if call("fixture-key-a") != 429 {
		t.Fatal("exhausted group allowed another call")
	}
	if after := client.MGet(ctx, keys[0], strings.Replace(keys[0], a, b, 1), keys[1]).Val(); !reflect.DeepEqual(before, after) {
		t.Fatalf("rejected request changed quota: %v -> %v", before, after)
	}
	if err := client.Set(ctx, keys[1], "bad counter", time.Hour).Err(); err != nil {
		t.Fatal(err)
	}
	if call("fixture-key-a") != 503 || client.Get(ctx, keys[0]).Val() != before[0] {
		t.Fatal("gateway did not fail closed on corrupt quota")
	}
}

func TestNominatimSlotAndBillingRollover(t *testing.T) {
	store := redisQuota{client: startRedis(t, t.TempDir())}
	ctx := context.Background()
	slot := reservation{keys: []string{"public-slot"}, slot: true, ttl: 1100 * time.Millisecond}
	allowed, err := store.reserve(ctx, slot)
	if err != nil || !allowed {
		t.Fatal("first public geocode denied", err)
	}
	allowed, err = store.reserve(ctx, slot)
	if err != nil || allowed {
		t.Fatal("second immediate public geocode admitted", err)
	}
	if remaining := store.client.PTTL(ctx, slot.keys[0]).Val(); remaining < 900*time.Millisecond || remaining > 1100*time.Millisecond {
		t.Errorf("unexpected public geocoder slot duration %s", remaining)
	}
	now := time.Date(2026, 11, 30, 23, 59, 59, 0, time.UTC)
	oldMonth := monthlyReservation(now, "exa", "credits", "test", "", 1, 1)
	newMonth := monthlyReservation(now.Add(time.Second), "exa", "credits", "test", "", 1, 1)
	if oldMonth.keys[0] == newMonth.keys[0] || oldMonth.ttl != time.Second {
		t.Fatal("monthly keys or reset time are incorrect")
	}
	for _, r := range []reservation{oldMonth, newMonth} {
		if allowed, err := store.reserve(ctx, r); err != nil || !allowed {
			t.Fatal("first reservation of the billing period denied", err)
		}
	}
}

func TestGoogleDailyCountsCapsAndRefund(t *testing.T) {
	client := startRedis(t, t.TempDir())
	store := redisQuota{client: client, warnRatio: 0.8, warnRemaining: 1}
	ctx := context.Background()
	pacific, err := time.LoadLocation("America/Los_Angeles")
	if err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 12, 15, 7, 59, 59, 0, time.UTC).In(pacific)
	first := monthlyReservation(now, googleMaps, "routes_matrix_essentials", "a", "billing-test", 2, 3)
	otherDay := monthlyReservation(now.Add(time.Second), googleMaps, "routes_matrix_essentials", "b", "billing-test", 2, 3)
	if allowed, err := store.reserve(ctx, first); err != nil || !allowed {
		t.Fatal("first reservation failed", err)
	}
	if allowed, err := store.reserve(ctx, otherDay); err != nil || allowed {
		t.Fatal("daily rollover bypassed monthly billing cap", err)
	}
	if got := client.MGet(ctx, first.keys...).Val(); !reflect.DeepEqual(got, []any{"2", "2", "2", "2"}) {
		t.Fatalf("monthly and daily reservations differ: %v", got)
	}
	if client.Get(ctx, first.keys[1]+":warned").Val() != "1" {
		t.Fatal("monthly threshold was not marked for the group")
	}
	report, err := readDailyReport(ctx, client, "2026-12-14", "billing-test")
	if err != nil || !slices.Contains(report.SKUs, dailySKU{"routes_matrix_essentials", 2}) || report.DayTimezone != pacific.String() {
		t.Fatalf("incorrect report: %+v, %v", report, err)
	}
	if err := store.refund(ctx, first); err != nil {
		t.Fatal(err)
	}
	if allowed, err := store.reserve(ctx, otherDay); err != nil || !allowed {
		t.Fatal("new reservation was not admitted after the refund", err)
	}
	if got := client.MGet(ctx, first.keys[3], otherDay.keys[3], first.keys[1]).Val(); !reflect.DeepEqual(got, []any{"0", "2", "2"}) {
		t.Fatalf("refund or new billing-day count was wrong: %v", got)
	}
}
