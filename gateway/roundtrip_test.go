package main

import (
	"bytes"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"slices"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// BenchmarkRoundTrip compares warm loopback HTTP requests with 100 concurrent callers.
func BenchmarkRoundTrip(b *testing.B) {
	store := redisQuota{client: startRedis(b, b.TempDir())}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.Copy(io.Discard, r.Body)
		w.Header().Set("Content-Type", "application/json")
		io.WriteString(w, `{"places":[{"id":"sample"}]}`)
	}))
	defer upstream.Close()
	fixture, _ := url.Parse(upstream.URL)
	client := &http.Client{Transport: &http.Transport{MaxIdleConns: 100, MaxIdleConnsPerHost: 100}}
	defer client.CloseIdleConnections()
	g := testGateway(store, &http.Client{Transport: transportFunc(func(r *http.Request) (*http.Response, error) {
		r.URL.Scheme, r.URL.Host = fixture.Scheme, fixture.Host
		return client.Transport.RoundTrip(r)
	})})
	service := httptest.NewServer(g)
	defer service.Close()

	body := []byte(`{"textQuery":"Otaru"}`)
	envelope := forwardPayload("https://places.googleapis.com/v1/places:searchText", string(body),
		map[string]string{"X-Goog-Api-Key": "benchmark-key", "X-Goog-FieldMask": "places.id"})
	for _, tc := range []struct {
		name, target string
		body         []byte
	}{
		{"direct", upstream.URL + "/v1/places:searchText", body},
		{"gateway", service.URL + "/v1/forward", envelope},
	} {
		b.Run(tc.name, func(b *testing.B) {
			const workers = 100
			samples := make([]time.Duration, b.N)
			firstByte := make([]time.Duration, b.N)
			var next atomic.Int64
			var warm, done sync.WaitGroup
			warm.Add(workers)
			start := make(chan struct{})
			call := func() (time.Duration, time.Duration) {
				started := time.Now()
				req, _ := http.NewRequest("POST", tc.target, bytes.NewReader(tc.body))
				req.Header.Set("Authorization", "Bearer "+testServiceToken)
				req.Header.Set("Content-Type", "application/json")
				res, err := client.Do(req)
				ttfb := time.Since(started)
				if err != nil {
					b.Error(err)
					return ttfb, ttfb
				}
				_, err = io.Copy(io.Discard, res.Body)
				res.Body.Close()
				if err != nil || res.StatusCode != 200 {
					b.Errorf("HTTP %d, body error: %v", res.StatusCode, err)
				}
				return ttfb, time.Since(started)
			}
			for range workers {
				done.Go(func() {
					call()
					warm.Done()
					<-start
					for index := next.Add(1) - 1; index < int64(b.N); index = next.Add(1) - 1 {
						firstByte[index], samples[index] = call()
					}
				})
			}
			warm.Wait()
			b.ResetTimer()
			close(start)
			done.Wait()
			b.StopTimer()
			for _, metric := range []struct {
				name string
				data []time.Duration
			}{{"ttfb", firstByte}, {"total", samples}} {
				slices.Sort(metric.data)
				for _, p := range []struct {
					name  string
					value int
				}{{"p50", 50}, {"p95", 95}, {"p99", 99}} {
					index := (p.value*len(metric.data)+99)/100 - 1
					b.ReportMetric(float64(metric.data[index])/float64(time.Millisecond), p.name+"-"+metric.name+"-ms")
				}
			}
		})
	}
}
