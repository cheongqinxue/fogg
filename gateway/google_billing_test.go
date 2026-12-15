package main

import (
	"encoding/json"
	"os"
	"testing"
)

func TestGoogleBillingParity(t *testing.T) {
	raw, err := os.ReadFile("testdata/google_billing.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Operation string
		FieldMask string `json:"field_mask"`
		Payload   map[string]json.RawMessage
		SKU       string
		Cap       *int64
		Units     int64
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	covered := make(map[string]bool)
	for i, example := range cases {
		sku, units, cap, err := googleCharge(operation{name: example.Operation}, example.FieldMask, example.Payload)
		var expectedCap int64
		if example.Cap != nil {
			expectedCap = *example.Cap
		}
		if err != nil || sku != example.SKU || cap != expectedCap || units != example.Units {
			t.Errorf("case %d: got %s/%d/%d (%v), want %s/%d/%d", i, sku, units, cap, err, example.SKU, example.Units, expectedCap)
		}
		covered[example.SKU] = true
	}
	for sku := range googleMonthlyCaps {
		if !covered[sku] {
			t.Errorf("missing parity case for %s", sku)
		}
	}
}
