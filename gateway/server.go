package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"net/http/httptrace"
	"net/url"
	"strings"
	"sync/atomic"
	"time"
)

const maxRequestBody = 1 << 20

type webBudget struct {
	MonthlyLimit int64 `json:"monthly_limit"`
	SearchUnits  int64 `json:"search_units"`
	ExtractUnits int64 `json:"extract_units"`
}

type gateway struct {
	client         *http.Client
	quotas         quotaStore
	serviceToken   [32]byte
	quotaSecret    []byte
	billingGroups  map[string]string
	webBudgets     map[string]webBudget
	localNominatim *url.URL
	pacific        *time.Location
	now            func() time.Time
}

type forwardRequest struct {
	URL     string            `json:"url"`
	JSON    json.RawMessage   `json:"json"`
	Headers map[string]string `json:"headers"`
}

func (g *gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	switch r.URL.Path {
	case "/healthz":
		if r.Method != http.MethodGet {
			methodNotAllowed(w, http.MethodGet)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), time.Second)
		defer cancel()
		if err := g.quotas.ping(ctx); err != nil {
			writeError(w, http.StatusServiceUnavailable, "quota_unavailable", "Quota store unavailable")
			return
		}
		w.Header().Set("Content-Type", "application/json")
		io.WriteString(w, "{\"status\":\"ok\"}\n")
	case "/v1/forward":
		if r.Method != http.MethodPost {
			methodNotAllowed(w, http.MethodPost)
			return
		}
		g.forward(w, r)
	default:
		writeError(w, http.StatusNotFound, "not_found", "Endpoint not found")
	}
}

func (g *gateway) forward(w http.ResponseWriter, r *http.Request) {
	scheme, token, ok := strings.Cut(r.Header.Get("Authorization"), " ")
	digest := sha256.Sum256([]byte(token))
	if !ok || !strings.EqualFold(scheme, "Bearer") || subtle.ConstantTimeCompare(digest[:], g.serviceToken[:]) != 1 {
		w.Header().Set("WWW-Authenticate", "Bearer")
		writeError(w, http.StatusUnauthorized, "unauthorized", "Gateway service credential required")
		return
	}
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, maxRequestBody))
	decoder.DisallowUnknownFields()
	var input forwardRequest
	err := decoder.Decode(&input)
	if err == nil {
		if tail := decoder.Decode(new(any)); tail != io.EOF {
			err = tail
			if tail == nil {
				err = errors.New("multiple JSON values")
			}
		}
	}
	if err != nil || input.URL == "" || input.JSON == nil || input.Headers == nil {
		var tooLarge *http.MaxBytesError
		if errors.As(err, &tooLarge) {
			writeError(w, http.StatusRequestEntityTooLarge, "request_too_large", "Gateway request exceeds 1 MiB")
		} else {
			writeError(w, http.StatusBadRequest, "invalid_request", "Supply url, json and headers")
		}
		return
	}
	upstream, op, err := resolveOperation(input.URL, g.localNominatim)
	if err != nil {
		writeError(w, http.StatusBadRequest, "unsupported_upstream", err.Error())
		return
	}
	headers, credential, err := prepareHeaders(input.Headers, op)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_headers", err.Error())
		return
	}
	fields, body, err := prepareBody(input.JSON, op)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_payload", err.Error())
		return
	}

	req, err := http.NewRequestWithContext(r.Context(), op.method, upstream.String(), bytes.NewReader(body))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_request", "Cannot build upstream request")
		return
	}
	req.Header = headers
	charge, err := g.charge(op, headers, credential, fields)
	if errors.Is(err, errNoBudget) {
		writeError(w, http.StatusServiceUnavailable, "quota_unconfigured", "Provider budget is not configured")
		return
	}
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_payload", err.Error())
		return
	}
	if len(charge.keys) > 0 {
		if req.Method == http.MethodGet {
			// A bodyless GET is replayable to net/http after certain ambiguous
			// connection failures. Send zero bytes with a non-rewindable body
			// so an attempt that may have reached the provider stays counted once.
			req.Body = io.NopCloser(strings.NewReader(""))
			req.GetBody = nil
		}
		ctx, cancel := context.WithTimeout(r.Context(), time.Second)
		allowed, err := g.quotas.reserve(ctx, charge)
		cancel()
		if err != nil {
			writeError(w, http.StatusServiceUnavailable, "quota_unavailable", "Quota reservation failed")
			return
		}
		if !allowed {
			w.Header().Set("Retry-After", retryAfter(charge.ttl))
			writeError(w, http.StatusTooManyRequests, "resource_exhausted", "Provider quota exhausted")
			return
		}
	}

	var gotConnection atomic.Bool
	if charge.sku != "" {
		trace := &httptrace.ClientTrace{
			GotConn: func(httptrace.GotConnInfo) { gotConnection.Store(true) },
		}
		req = req.WithContext(httptrace.WithClientTrace(req.Context(), trace))
	}
	response, err := g.client.Do(req)
	if err != nil {
		// A request may have been sent once a connection was acquired. Keep
		// ambiguous attempts, including timeouts while reading a response.
		if charge.sku != "" && !gotConnection.Load() {
			ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), time.Second)
			if err := g.quotas.refund(ctx, charge); err != nil {
				log.Printf("Google Maps quota refund unavailable for %s", charge.sku)
			}
			cancel()
		}
		if errors.Is(err, context.DeadlineExceeded) {
			writeError(w, http.StatusGatewayTimeout, "upstream_timeout", "Provider request timed out")
		} else {
			writeError(w, http.StatusBadGateway, "upstream_unavailable", "Provider request failed")
		}
		return
	}
	defer response.Body.Close()
	if response.StatusCode >= 300 && response.StatusCode < 400 {
		writeError(w, http.StatusBadGateway, "upstream_redirect", "Provider returned a redirect")
		return
	}
	for _, name := range []string{"Content-Type", "Content-Encoding", "Content-Length", "Retry-After"} {
		if value := response.Header.Get(name); value != "" {
			w.Header().Set(name, value)
		}
	}
	w.WriteHeader(response.StatusCode)
	controller := http.NewResponseController(w)
	if err := controller.Flush(); err != nil && !errors.Is(err, http.ErrNotSupported) {
		return
	}
	var dst io.Writer = w
	if response.ContentLength < 0 || strings.HasPrefix(response.Header.Get("Content-Type"), "text/event-stream") {
		dst = flushingWriter{Writer: w, flush: controller.Flush}
	}
	if _, err := io.Copy(dst, response.Body); err != nil {
		panic(http.ErrAbortHandler) // Close the downstream stream instead of signalling successful EOF.
	}
}

type flushingWriter struct {
	io.Writer
	flush func() error
}

func (w flushingWriter) Write(p []byte) (int, error) {
	n, err := w.Writer.Write(p)
	if err == nil {
		err = w.flush()
	}
	return n, err
}

var errNoBudget = errors.New("no provider budget")

func (g *gateway) charge(op operation, headers http.Header, credential string, fields map[string]json.RawMessage) (reservation, error) {
	switch op.provider {
	case "nominatim_local":
		return reservation{}, nil
	case "nominatim_public":
		return reservation{keys: []string{"gateway:v1:nominatim_public:slot"}, slot: true, ttl: 1100 * time.Millisecond}, nil
	}
	id := fingerprint(g.quotaSecret, op.provider, credential)
	group := g.billingGroups[op.provider+":"+id]
	if op.provider == googleMaps {
		sku, units, cap, err := googleCharge(op, headers.Get("X-Goog-Fieldmask"), fields)
		if err != nil {
			return reservation{}, err
		}
		if group == "" {
			group = "default"
		}
		return monthlyReservation(g.now().In(g.pacific), op.provider, sku, id, group, units, cap), nil
	}
	budget, ok := g.webBudgets[op.provider]
	if !ok {
		return reservation{}, errNoBudget
	}
	units := budget.SearchUnits
	if op.name == "extract" {
		units = budget.ExtractUnits
		// The existing clients extract one URL per call. Batch requests need their own unit rules.
		if op.provider != "firecrawl" {
			var urls []string
			if json.Unmarshal(fields["urls"], &urls) != nil || len(urls) != 1 {
				return reservation{}, errors.New("extract requires one URL")
			}
		}
	}
	return monthlyReservation(g.now().UTC(), op.provider, "credits", id, group, units, budget.MonthlyLimit), nil
}

func methodNotAllowed(w http.ResponseWriter, method string) {
	w.Header().Set("Allow", method)
	writeError(w, http.StatusMethodNotAllowed, "method_not_allowed", "Method not allowed")
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Provider-Gateway-Error", code)
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(map[string]string{"code": code, "message": message})
}
