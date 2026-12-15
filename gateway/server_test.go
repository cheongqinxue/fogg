package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/http/httptrace"
	"net/url"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

const testServiceToken = "unit-test-gateway-service-token-value"

type testQuota struct {
	last    reservation
	count   int
	refunds int
	deny    bool
	failure error
}

func (store *testQuota) ping(context.Context) error { return store.failure }
func (store *testQuota) reserve(_ context.Context, charge reservation) (bool, error) {
	store.last = charge
	store.count++
	return !store.deny, store.failure
}

func (store *testQuota) refund(_ context.Context, charge reservation) error {
	if len(charge.keys) != 4 {
		return errors.New("refund must include both monthly and daily counters")
	}
	store.refunds++
	return nil
}

type transportFunc func(*http.Request) (*http.Response, error)

func (send transportFunc) RoundTrip(req *http.Request) (*http.Response, error) { return send(req) }

func testGateway(store quotaStore, client *http.Client) *gateway {
	la, err := time.LoadLocation("America/Los_Angeles")
	if err != nil {
		panic(err)
	}
	return &gateway{
		client: client, quotas: store, serviceToken: sha256.Sum256([]byte(testServiceToken)),
		quotaSecret:   []byte("test-quota-secret-never-used-outside-tests"),
		billingGroups: map[string]string{},
		webBudgets: map[string]webBudget{
			"tavily": {100, 2, 3}, "exa": {100, 2, 3}, "firecrawl": {100, 2, 3},
		},
		pacific: la, now: func() time.Time { return time.Date(2026, 12, 1, 3, 0, 0, 0, time.UTC) },
	}
}

func forwardPayload(target, body string, headers map[string]string) []byte {
	value, err := json.Marshal(forwardRequest{target, json.RawMessage(body), headers})
	if err != nil {
		panic(err)
	}
	return value
}

func sendPayload(g *gateway, body []byte, authenticated bool) *httptest.ResponseRecorder {
	req := httptest.NewRequest(http.MethodPost, "/v1/forward", bytes.NewReader(body))
	if authenticated {
		req.Header.Set("Authorization", "Bearer "+testServiceToken)
	}
	res := httptest.NewRecorder()
	g.ServeHTTP(res, req)
	return res
}

func TestForwardKnownOperations(t *testing.T) {
	const geocode = "https://geocode.googleapis.com/v4/geocode/address/Otaru%20Bay%2C%20Japan?regionCode=JP"
	googleHeaders := func(mask string) map[string]string {
		return map[string]string{"X-Goog-Api-Key": "google-fixture", "X-Goog-FieldMask": mask}
	}
	type testCase struct {
		target, method, body, bucket string
		headers                      map[string]string
		units                        int64
	}
	tests := map[string]testCase{
		"text pro": {"https://places.googleapis.com/v1/places:searchText", "POST",
			`{"textQuery":"Otaru","includedType":"lodging","minRating":4,"pageSize":10}`, "places_text_search_pro", googleHeaders("places.displayName,places.location"), 1},
		"text ids": {"https://places.googleapis.com/v1/places:searchText", "POST",
			`{"textQuery":"Otaru"}`, "places_text_search_ids_only", googleHeaders("places.id,nextPageToken"), 1},
		"nearby": {"https://places.googleapis.com/v1/places:searchNearby", "POST", `{"includedTypes":["lodging"]}`,
			"places_nearby_search_pro", googleHeaders("places.id,places.location"), 1},
		"autocomplete": {"https://places.googleapis.com/v1/places:autocomplete", "POST", `{"input":"Otaru"}`,
			"places_autocomplete", googleHeaders("suggestions.placePrediction.placeId"), 1},
		"details": {"https://places.googleapis.com/v1/places/ABC_12", "GET", "null",
			"places_details_enterprise_atmosphere", googleHeaders("id,reviews.text,location"), 1},
		"routes": {"https://routes.googleapis.com/directions/v2:computeRoutes", "POST", `{"optimizeWaypointOrder":true}`,
			"routes_compute_pro", googleHeaders("routes.distanceMeters"), 1},
		"matrix": {"https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix", "POST",
			`{"travelMode":"TWO_WHEELER","origins":[{"waypoint":{"address":"a"}},{"waypoint":{"address":"b"}}],"destinations":[{"waypoint":{"address":"c"}},{"waypoint":{"address":"d"}}]}`,
			"routes_matrix_enterprise", googleHeaders("distanceMeters"), 4},
		"geocoding": {geocode, "GET", "null", "geocoding", googleHeaders("results.placeId"), 1},
		"tavily search": {"https://api.tavily.com/search", "POST", `{"query":"Otaru","search_depth":"basic"}`,
			"credits", map[string]string{"Authorization": "Bearer tavily-fixture"}, 2},
		"tavily extract": {"https://api.tavily.com/extract", "POST", `{"urls":["https://example.org"],"extract_depth":"basic"}`,
			"credits", map[string]string{"Authorization": "Bearer tavily-fixture"}, 3},
		"exa search": {"https://api.exa.ai/search", "POST", `{"query":"Otaru","type":"auto","numResults":1}`,
			"credits", map[string]string{"x-api-key": "exa-fixture"}, 2},
		"exa extract": {"https://api.exa.ai/contents", "POST", `{"urls":["https://example.org"],"text":{"maxCharacters":20000}}`,
			"credits", map[string]string{"x-api-key": "exa-fixture"}, 3},
		"firecrawl search": {"https://api.firecrawl.dev/v2/search", "POST", `{"query":"Otaru","limit":1,"sources":["web"]}`,
			"credits", map[string]string{"Authorization": "Bearer firecrawl-fixture"}, 2},
		"firecrawl scrape": {"https://api.firecrawl.dev/v2/scrape", "POST", `{"url":"https://example.org","formats":["markdown"]}`,
			"credits", map[string]string{"Authorization": "Bearer firecrawl-fixture"}, 3},
		"public nominatim": {"https://nominatim.openstreetmap.org/search?q=Otaru+Bay&format=jsonv2", "GET", "null",
			"slot", map[string]string{"User-Agent": "Gateway test fixture"}, 0},
		"local nominatim": {"http://nominatim.test:8000/api/search?q=Otaru+Bay", "GET", "null",
			"", map[string]string{"User-Agent": "Gateway test fixture"}, 0},
	}
	for name, tc := range tests {
		t.Run(name, func(t *testing.T) {
			store := &testQuota{}
			fixture := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				expected, _ := url.Parse(tc.target)
				if r.Method != tc.method || r.URL.RequestURI() != expected.RequestURI() {
					t.Errorf("upstream received %s %s", r.Method, r.URL.RequestURI())
				}
				for key, value := range tc.headers {
					if r.Header.Get(key) != value {
						t.Errorf("upstream header %s mismatch", key)
					}
				}
				gotBody, _ := io.ReadAll(r.Body)
				if tc.method == "POST" {
					var actual, expected any
					json.Unmarshal(gotBody, &actual)
					json.Unmarshal([]byte(tc.body), &expected)
					if fmt.Sprint(actual) != fmt.Sprint(expected) || r.Header.Get("Content-Type") != "application/json" {
						t.Error("upstream JSON body or content type mismatch")
					}
				} else if len(gotBody) != 0 {
					t.Error("unexpected GET body")
				}
				w.Header().Set("Content-Type", "application/json")
				w.Header().Set("X-Provider-Gateway-Error", "upstream-value")
				w.WriteHeader(http.StatusCreated)
				io.WriteString(w, `{"fixture":true}`)
			}))
			defer fixture.Close()
			upstream, _ := url.Parse(fixture.URL)
			g := testGateway(store, &http.Client{Transport: transportFunc(func(req *http.Request) (*http.Response, error) {
				req.URL.Scheme, req.URL.Host = upstream.Scheme, upstream.Host
				return fixture.Client().Transport.RoundTrip(req)
			})})
			g.localNominatim, _ = url.Parse("http://nominatim.test:8000/api/search")
			res := sendPayload(g, forwardPayload(tc.target, tc.body, tc.headers), true)
			if res.Code != 201 || res.Body.String() != `{"fixture":true}` ||
				res.Header().Get("X-Provider-Gateway-Error") != "" {
				t.Fatalf("HTTP %d %s", res.Code, res.Body)
			}
			if tc.bucket == "" {
				if store.count != 0 {
					t.Fatal("local Nominatim consumed quota")
				}
				return
			}
			if store.count != 1 || !strings.Contains(store.last.keys[0], ":"+tc.bucket) || store.last.units != tc.units {
				t.Fatalf("incorrect reservation: %+v", store.last)
			}
			if strings.Contains(tc.target, "googleapis.com") &&
				(!strings.Contains(store.last.keys[0], ":2026-11:") || len(store.last.keys) != 4 || !strings.Contains(store.last.keys[3], ":daily:2026-11-30:")) {
				t.Fatalf("Google reservation must use Pacific time and a shared cap: %+v", store.last)
			}
		})
	}
}

func TestRejectBeforeForwarding(t *testing.T) {
	target := "https://places.googleapis.com/v1/places:searchText"
	headers := map[string]string{"X-Goog-Api-Key": "provider-fixture", "X-Goog-FieldMask": "places.location"}
	payload := forwardPayload(target, `{"textQuery":"Otaru"}`, headers)
	store := &testQuota{}
	g := testGateway(store, &http.Client{Transport: transportFunc(func(*http.Request) (*http.Response, error) {
		t.Error("rejected request reached upstream")
		return nil, errors.New("unexpected request")
	})})
	tests := map[string]struct {
		body      []byte
		status    int
		authorize bool
	}{
		"no service auth":  {payload, 401, false},
		"private target":   {forwardPayload("http://127.0.0.1:6379/", "null", headers), 400, true},
		"unapproved path":  {forwardPayload("https://places.googleapis.com/v1/places/abc/photos/abc", "null", headers), 400, true},
		"spoofed host":     {forwardPayload("https://places.googleapis.com.example.org/v1/places:searchText", "{}", headers), 400, true},
		"userinfo":         {forwardPayload("https://name@places.googleapis.com/v1/places:searchText", "{}", headers), 400, true},
		"override mask":    {forwardPayload(target+"?%24fields=*", "{}", headers), 400, true},
		"encoded path":     {forwardPayload("https://geocode.googleapis.com/v4/geocode/address/a%2F..%2Fb", "null", headers), 400, true},
		"override host":    {forwardPayload(target, "{}", map[string]string{"Host": "evil.test"}), 400, true},
		"unknown features": {forwardPayload(target, `{"routingParameters":{}}`, headers), 400, true},
		"wildcard mask":    {forwardPayload(target, "{}", map[string]string{"X-Goog-Api-Key": "fixture", "X-Goog-FieldMask": "*"}), 400, true},
		"missing json":     {[]byte(`{"url":"x","headers":{}}`), 400, true},
		"trailing data":    {append(append([]byte{}, payload...), []byte("{}")...), 400, true},
		"large request":    {forwardPayload(target, `{"textQuery":"`+strings.Repeat("x", maxRequestBody)+`"}`, headers), 413, true},
	}
	for name, tc := range tests {
		t.Run(name, func(t *testing.T) {
			if res := sendPayload(g, tc.body, tc.authorize); res.Code != tc.status {
				t.Fatalf("HTTP %d %s", res.Code, res.Body)
			}
		})
	}
	if store.count != 0 {
		t.Fatal("requests failed validation after reserving quota")
	}

	store.deny = true
	if res := sendPayload(g, payload, true); res.Code != 429 ||
		!strings.Contains(res.Body.String(), "resource_exhausted") || res.Header().Get("Retry-After") == "" {
		t.Fatalf("HTTP %d %s", res.Code, res.Body)
	}
	store.failure = errors.New("redis down")
	if res := sendPayload(g, payload, true); res.Code != 503 || !strings.Contains(res.Body.String(), "quota_unavailable") {
		t.Fatalf("HTTP %d %s", res.Code, res.Body)
	}
	g.webBudgets = nil
	if res := sendPayload(g, forwardPayload("https://api.exa.ai/search", `{"query":"Otaru"}`,
		map[string]string{"x-api-key": "exa-fixture"}), true); res.Code != 503 || !strings.Contains(res.Body.String(), "quota_unconfigured") {
		t.Fatalf("HTTP %d %s", res.Code, res.Body)
	}
}

func TestServiceRoutesAndRedirect(t *testing.T) {
	store := &testQuota{}
	visits := 0
	g := testGateway(store, &http.Client{
		Transport: transportFunc(func(req *http.Request) (*http.Response, error) {
			visits++
			return &http.Response{StatusCode: 302, Header: http.Header{"Location": {"https://example.org"}},
				Body: io.NopCloser(strings.NewReader("")), Request: req}, nil
		}),
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	})
	for _, tc := range []struct {
		method, path string
		status       int
	}{
		{"GET", "/healthz", 200}, {"POST", "/healthz", 405}, {"GET", "/v1/forward", 405}, {"GET", "/other", 404},
	} {
		res := httptest.NewRecorder()
		g.ServeHTTP(res, httptest.NewRequest(tc.method, tc.path, nil))
		if res.Code != tc.status {
			t.Errorf("%s %s gave HTTP %d", tc.method, tc.path, res.Code)
		}
	}
	payload := forwardPayload("https://api.exa.ai/search", `{"query":"Otaru"}`, map[string]string{"x-api-key": "exa-fixture"})
	if res := sendPayload(g, payload, true); res.Code != 502 || visits != 1 {
		t.Fatalf("HTTP %d with %d upstream requests", res.Code, visits)
	}
	store.failure = errors.New("redis down")
	res := httptest.NewRecorder()
	g.ServeHTTP(res, httptest.NewRequest("GET", "/healthz", nil))
	if res.Code != 503 {
		t.Fatalf("unready gateway returned %d", res.Code)
	}
}

func TestForwardFlushesProviderBody(t *testing.T) {
	allowFinish := make(chan struct{})
	var release sync.Once
	finish := func() { release.Do(func() { close(allowFinish) }) }
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		io.WriteString(w, "[")
		http.NewResponseController(w).Flush()
		select {
		case <-allowFinish:
			io.WriteString(w, "]")
		case <-r.Context().Done():
		}
	}))
	defer upstream.Close()
	target, _ := url.Parse(upstream.URL)
	g := testGateway(&testQuota{}, &http.Client{Transport: transportFunc(func(req *http.Request) (*http.Response, error) {
		req.URL.Scheme, req.URL.Host = target.Scheme, target.Host
		return upstream.Client().Transport.RoundTrip(req)
	})})
	server := httptest.NewServer(g)
	defer server.Close()
	defer finish()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	body := forwardPayload("https://api.exa.ai/search", `{"query":"Otaru"}`, map[string]string{"X-Api-Key": "fixture"})
	req, err := http.NewRequestWithContext(ctx, "POST", server.URL+"/v1/forward", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Authorization", "Bearer "+testServiceToken)
	response, err := server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	first := make([]byte, 1)
	if _, err := io.ReadFull(response.Body, first); err != nil || string(first) != "[" {
		t.Fatalf("gateway did not stream first body byte: %q, %v", first, err)
	}
	finish()
	if last, err := io.ReadAll(response.Body); err != nil || string(last) != "]" {
		t.Fatalf("incomplete response: %q, %v", last, err)
	}
}

func TestGoogleRefundsOnlyBeforeConnection(t *testing.T) {
	payload := forwardPayload("https://places.googleapis.com/v1/places:searchText", `{"textQuery":"Otaru"}`,
		map[string]string{"X-Goog-Api-Key": "google-fixture", "X-Goog-FieldMask": "places.location"})
	for _, tc := range []struct {
		name       string
		connected  bool
		responded  bool
		wantStatus int
		refunds    int
	}{
		{"dial failed", false, false, 502, 1},
		{"read failed after connection", true, false, 504, 0},
		{"Google replied with error", true, true, 500, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			store := &testQuota{}
			g := testGateway(store, &http.Client{Transport: transportFunc(func(req *http.Request) (*http.Response, error) {
				if tc.connected {
					httptrace.ContextClientTrace(req.Context()).GotConn(httptrace.GotConnInfo{})
				}
				if tc.responded {
					return &http.Response{StatusCode: 500, Body: io.NopCloser(strings.NewReader("{}"))}, nil
				}
				if tc.connected {
					return nil, context.DeadlineExceeded
				}
				return nil, errors.New("dial failed")
			})})
			res := sendPayload(g, payload, true)
			if res.Code != tc.wantStatus || store.count != 1 || store.refunds != tc.refunds {
				t.Fatalf("got HTTP %d, reserves %d, refunds %d", res.Code, store.count, store.refunds)
			}
		})
	}
}

func TestGoogleGETDoesNotReplayAfterUpstreamDisconnect(t *testing.T) {
	var calls atomic.Int64
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if body, err := io.ReadAll(r.Body); len(body) != 0 || err != nil {
			t.Error("provider GET must have an empty body")
		}
		switch calls.Add(1) {
		case 1:
			io.WriteString(w, "{}")
		case 2:
			conn, _, err := http.NewResponseController(w).Hijack()
			if err != nil {
				t.Error(err)
				return
			}
			conn.Close()
		default:
			t.Error("upstream received a replay")
			io.WriteString(w, "{}")
		}
	}))
	defer upstream.Close()
	target, _ := url.Parse(upstream.URL)
	store := &testQuota{}
	g := testGateway(store, &http.Client{Transport: transportFunc(func(req *http.Request) (*http.Response, error) {
		req.URL.Scheme, req.URL.Host = target.Scheme, target.Host
		return upstream.Client().Transport.RoundTrip(req)
	})})
	payload := forwardPayload("https://places.googleapis.com/v1/places/ABC_12", "null",
		map[string]string{"X-Goog-Api-Key": "google-fixture", "X-Goog-FieldMask": "id"})
	if res := sendPayload(g, payload, true); res.Code != 200 {
		t.Fatalf("initial request failed: HTTP %d", res.Code)
	}
	if res := sendPayload(g, payload, true); res.Code != 502 || calls.Load() != 2 || store.refunds != 0 {
		t.Fatalf("HTTP %d with %d upstream calls and %d refunds", res.Code, calls.Load(), store.refunds)
	}
}
