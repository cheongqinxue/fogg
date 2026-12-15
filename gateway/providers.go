package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"strings"
)

type operation struct {
	provider string
	name     string
	method   string
	auth     string
	query    string
	fields   string
}

const googleMaps = "google_maps"

var operations = map[string]operation{
	"places.googleapis.com/v1/places:searchText": {
		googleMaps, "text_search", http.MethodPost, "X-Goog-Api-Key", "",
		"textQuery languageCode regionCode pageSize pageToken includedType openNow minRating locationRestriction locationBias",
	},
	"places.googleapis.com/v1/places:searchNearby": {
		googleMaps, "nearby_search", http.MethodPost, "X-Goog-Api-Key", "",
		"locationRestriction includedTypes maxResultCount languageCode rankPreference",
	},
	"places.googleapis.com/v1/places:autocomplete": {
		googleMaps, "autocomplete", http.MethodPost, "X-Goog-Api-Key", "",
		"input languageCode regionCode sessionToken",
	},
	"routes.googleapis.com/directions/v2:computeRoutes": {
		googleMaps, "compute", http.MethodPost, "X-Goog-Api-Key", "",
		"origin destination intermediates travelMode routingPreference computeAlternativeRoutes optimizeWaypointOrder languageCode units",
	},
	"routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix": {
		googleMaps, "matrix", http.MethodPost, "X-Goog-Api-Key", "",
		"origins destinations travelMode routingPreference",
	},
	"api.tavily.com/search":       {"tavily", "search", http.MethodPost, "Authorization", "", "query topic search_depth max_results include_answer include_raw_content country time_range"},
	"api.tavily.com/extract":      {"tavily", "extract", http.MethodPost, "Authorization", "", "urls extract_depth format"},
	"api.exa.ai/search":           {"exa", "search", http.MethodPost, "X-Api-Key", "", "query type numResults"},
	"api.exa.ai/contents":         {"exa", "extract", http.MethodPost, "X-Api-Key", "", "urls text"},
	"api.firecrawl.dev/v2/search": {"firecrawl", "search", http.MethodPost, "Authorization", "", "query limit sources"},
	"api.firecrawl.dev/v2/scrape": {"firecrawl", "extract", http.MethodPost, "Authorization", "", "url formats"},
	"nominatim.openstreetmap.org/search": {
		"nominatim_public", "search", http.MethodGet, "",
		"q format addressdetails namedetails polygon_geojson limit countrycodes", "",
	},
}

var placeID = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)

// resolveOperation keeps the supplied URL and query intact after checking the configured destinations.
func resolveOperation(raw string, localNominatim *url.URL) (*url.URL, operation, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" || u.User != nil || u.Opaque != "" || strings.Contains(raw, "#") {
		return nil, operation{}, errors.New("invalid upstream URL")
	}
	path := u.EscapedPath()
	var op operation
	if u.Scheme == "https" {
		op = operations[strings.ToLower(u.Host)+path]
		switch {
		case strings.EqualFold(u.Host, "places.googleapis.com") && placeID.MatchString(strings.TrimPrefix(path, "/v1/places/")) && strings.HasPrefix(path, "/v1/places/"):
			op = operation{googleMaps, "details", http.MethodGet, "X-Goog-Api-Key", "", ""}
		case strings.EqualFold(u.Host, "geocode.googleapis.com") && strings.HasPrefix(path, "/v4/geocode/address/"):
			address := strings.TrimPrefix(path, "/v4/geocode/address/")
			decoded := strings.TrimPrefix(u.Path, "/v4/geocode/address/")
			parts := strings.Split(decoded, "/")
			if address != "" && !strings.Contains(address, "/") && !slices.Contains(parts, ".") &&
				!slices.Contains(parts, "..") && !strings.Contains(decoded, "\\") {
				op = operation{googleMaps, "geocoding", http.MethodGet, "X-Goog-Api-Key", "regionCode", ""}
			}
		}
	}
	if op.name == "" && localNominatim != nil && u.Scheme == localNominatim.Scheme &&
		strings.EqualFold(u.Host, localNominatim.Host) && path == localNominatim.EscapedPath() {
		op = operation{"nominatim_local", "search", http.MethodGet, "", operations["nominatim.openstreetmap.org/search"].query, ""}
	}
	if op.name == "" {
		return nil, operation{}, errors.New("unsupported upstream operation")
	}
	query, err := url.ParseQuery(u.RawQuery)
	if err != nil {
		return nil, operation{}, errors.New("invalid upstream query")
	}
	for key, values := range query {
		if len(values) != 1 || !hasWord(op.query, key) {
			return nil, operation{}, errors.New("unsupported upstream query parameter")
		}
	}
	return u, op, nil
}

func hasWord(words, value string) bool {
	return value != "" && !strings.Contains(value, " ") && strings.Contains(" "+words+" ", " "+value+" ")
}

// prepareHeaders forwards only headers used by the registered provider.
func prepareHeaders(values map[string]string, op operation) (http.Header, string, error) {
	headers := make(http.Header, len(values)+1)
	for name, value := range values {
		name = http.CanonicalHeaderKey(name)
		allowed := name == "Accept" || name == "Content-Type" ||
			(op.auth != "" && name == op.auth) ||
			(op.provider == googleMaps && name == "X-Goog-Fieldmask") ||
			(op.auth == "" && name == "User-Agent")
		if !allowed || len(headers[name]) > 0 || strings.TrimSpace(value) == "" {
			return nil, "", errors.New("unsupported, duplicate, or empty upstream header")
		}
		for _, ch := range value {
			if ch < 32 || ch == 127 {
				return nil, "", errors.New("invalid upstream header value")
			}
		}
		headers.Set(name, value)
	}
	key := headers.Get(op.auth)
	if op.auth == "Authorization" {
		scheme, token, ok := strings.Cut(key, " ")
		if !ok || !strings.EqualFold(scheme, "Bearer") {
			return nil, "", errors.New("provider bearer credential required")
		}
		key = token
	}
	if op.auth != "" && (key == "" || strings.ContainsAny(key, " \t")) {
		return nil, "", errors.New("provider API key required")
	}
	if op.auth == "" && headers.Get("User-Agent") == "" {
		return nil, "", errors.New("Nominatim User-Agent required")
	}
	if op.provider == googleMaps && headers.Get("X-Goog-Fieldmask") == "" {
		return nil, "", errors.New("Google field mask required")
	}
	if op.method == http.MethodPost {
		headers.Set("Content-Type", "application/json")
	}
	return headers, key, nil
}

func prepareBody(raw json.RawMessage, op operation) (map[string]json.RawMessage, []byte, error) {
	if op.method == http.MethodGet {
		if string(raw) != "null" {
			return nil, nil, errors.New("use json null for upstream GET operations")
		}
		return nil, nil, nil
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil || fields == nil {
		return nil, nil, errors.New("upstream POST requires a JSON object")
	}
	for field := range fields {
		if !hasWord(op.fields, field) {
			return nil, nil, errors.New("unsupported upstream JSON field")
		}
	}
	body, err := json.Marshal(fields)
	return fields, body, err
}
