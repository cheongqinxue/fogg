package main

import (
	"encoding/json"
	"errors"
	"strings"
)

// These are the field groups accepted by the existing Travel Assistant Places adapters.
// See docs/google-maps-pricing.md and agent/src/gmaps/requests/places_billing.py.
const (
	placesIDs               = "attributions consumeralert id movedplace movedplaceid name nextpagetoken"
	placesSearchPro         = "accessibilityoptions addresscomponents addressdescriptor adrformataddress businessstatus containingplaces displayname entrances formattedaddress googlemapslinks googlemapstypelabel googlemapsuri iconbackgroundcolor iconmaskbaseuri id location navigationpoints openingdate photos pluscode postaladdress primarytype primarytypedisplayname pureserviceareabusiness searchuri shortformattedaddress subdestinations timezone types utcoffsetminutes viewport"
	placesDetailsEssentials = "addresscomponents addressdescriptor adrformataddress formattedaddress location pluscode postaladdress shortformattedaddress types viewport"
	placesDetailsPro        = "accessibilityoptions businessstatus containingplaces displayname entrances googlemapslinks googlemapstypelabel googlemapsuri iconbackgroundcolor iconmaskbaseuri navigationpoints openingdate primarytype primarytypedisplayname pureserviceareabusiness subdestinations timezone utcoffsetminutes"
	placesEnterprise        = "currentopeninghours currentsecondaryopeninghours internationalphonenumber nationalphonenumber pricelevel pricerange rating regularopeninghours regularsecondaryopeninghours transitstation userratingcount websiteuri"
	placesAtmosphere        = "allowsdogs curbsidepickup delivery dinein editorialsummary evchargeamenitysummary evchargeoptions fueloptions goodforchildren goodforgroups goodforwatchingsports hascurbsidepickup hasdelivery hasdinein haslivemusic hasmenuforchildren hasoutdoorseating hasrestroom hastakeout haswifi isgoodforchildren isgoodforgroups isgoodforwatchingsports isreservable livemusic menuforchildren neighborhoodsummary outdoorseating parkingoptions paymentoptions reservable restroom reviews reviewsummary routingsummaries servesbeer servesbreakfast servesbrunch servescocktails servescoffee servesdessert servesdinner serveslunch servesvegetarianfood serveswine takeout"
)

// googleMonthlyCaps uses the same SKU keys as gmaps.quota.caps. Zero denotes an
// unlimited-free SKU. Both implementations check their values against the shared test cases.
var googleMonthlyCaps = map[string]int64{
	"geocoding":                                  10_000,
	"places_autocomplete":                        10_000,
	"places_text_search_ids_only":                0,
	"places_text_search_pro":                     5_000,
	"places_text_search_enterprise":              1_000,
	"places_text_search_enterprise_atmosphere":   1_000,
	"places_nearby_search_pro":                   5_000,
	"places_nearby_search_enterprise":            1_000,
	"places_nearby_search_enterprise_atmosphere": 1_000,
	"places_details_ids_only":                    0,
	"places_details_essentials":                  10_000,
	"places_details_pro":                         5_000,
	"places_details_enterprise":                  1_000,
	"places_details_enterprise_atmosphere":       1_000,
	"routes_compute_essentials":                  10_000,
	"routes_compute_pro":                         5_000,
	"routes_compute_enterprise":                  1_000,
	"routes_matrix_essentials":                   10_000,
	"routes_matrix_pro":                          5_000,
	"routes_matrix_enterprise":                   1_000,
}

// googleCharge calculates the monthly bucket from the same headers and JSON being sent upstream.
func googleCharge(op operation, mask string, fields map[string]json.RawMessage) (string, int64, int64, error) {
	switch op.name {
	case "geocoding":
		return "geocoding", 1, googleMonthlyCaps["geocoding"], nil
	case "autocomplete":
		return "places_autocomplete", 1, googleMonthlyCaps["places_autocomplete"], nil
	case "compute", "matrix":
		return routeCharge(op.name, fields)
	}
	prefix, tier := "places_"+op.name, 0
	if op.name == "nearby_search" {
		tier = 2
	}
	for _, path := range strings.Split(mask, ",") {
		path = strings.ToLower(strings.TrimSpace(path))
		if op.name != "details" {
			path = strings.TrimPrefix(path, "places.")
		}
		field, _, _ := strings.Cut(path, ".")
		fieldTier := -1
		switch {
		case hasWord(placesAtmosphere, field):
			fieldTier = 4
		case hasWord(placesEnterprise, field):
			fieldTier = 3
		case hasWord(placesIDs, field), op.name == "details" && field == "photos":
			fieldTier = 0
		case op.name == "details" && hasWord(placesDetailsEssentials, field):
			fieldTier = 1
		case op.name == "details" && hasWord(placesDetailsPro, field),
			op.name != "details" && hasWord(placesSearchPro, field):
			fieldTier = 2
		default:
			return "", 0, 0, errors.New("unsupported Google Places field mask")
		}
		if fieldTier > tier {
			tier = fieldTier
		}
	}
	suffixes := [...]string{"ids_only", "essentials", "pro", "enterprise", "enterprise_atmosphere"}
	sku := prefix + "_" + suffixes[tier]
	return sku, 1, googleMonthlyCaps[sku], nil
}

func routeCharge(name string, fields map[string]json.RawMessage) (string, int64, int64, error) {
	var mode, routing string
	var optimize bool
	var intermediates, origins, destinations []json.RawMessage
	for field, target := range map[string]any{
		"travelMode": &mode, "routingPreference": &routing, "optimizeWaypointOrder": &optimize,
		"intermediates": &intermediates, "origins": &origins, "destinations": &destinations,
	} {
		if raw := fields[field]; raw != nil && json.Unmarshal(raw, target) != nil {
			return "", 0, 0, errors.New("invalid Google Routes parameters")
		}
	}
	mode = strings.ToUpper(mode)
	routing = strings.ToUpper(routing)
	if mode != "" && !hasWord("TRAVEL_MODE_UNSPECIFIED DRIVE BICYCLE WALK TWO_WHEELER TRANSIT", mode) ||
		routing != "" && !hasWord("ROUTING_PREFERENCE_UNSPECIFIED TRAFFIC_UNAWARE TRAFFIC_AWARE TRAFFIC_AWARE_OPTIMAL", routing) {
		return "", 0, 0, errors.New("unsupported Google Routes travel mode or routing preference")
	}
	tier := "essentials"
	if routing == "TRAFFIC_AWARE" || routing == "TRAFFIC_AWARE_OPTIMAL" || len(intermediates) > 10 || optimize {
		tier = "pro"
	}
	if mode == "TWO_WHEELER" {
		tier = "enterprise"
	}
	units := int64(1)
	if name == "matrix" {
		units = int64(len(origins)) * int64(len(destinations))
		if units < 1 || units > 625 {
			return "", 0, 0, errors.New("invalid Google route matrix size")
		}
		// Origin route modifiers can introduce additional billed features.
		for _, entry := range append(origins, destinations...) {
			var waypoint map[string]json.RawMessage
			if json.Unmarshal(entry, &waypoint) != nil || len(waypoint) != 1 || waypoint["waypoint"] == nil {
				return "", 0, 0, errors.New("unsupported matrix waypoint")
			}
		}
	}
	sku := "routes_" + name + "_" + tier
	return sku, units, googleMonthlyCaps[sku], nil
}
