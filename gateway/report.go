package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"io"
	"slices"
	"strconv"
	"time"

	"github.com/redis/go-redis/v9"
)

type dailySKU struct {
	SKU  string `json:"sku"`
	Used int64  `json:"used"`
}

type dailyReport struct {
	Day          string     `json:"day"`
	DayTimezone  string     `json:"day_timezone"`
	BillingGroup string     `json:"billing_group"`
	SKUs         []dailySKU `json:"skus"`
	Note         string     `json:"note"`
}

func runReport(args []string, out io.Writer) error {
	flags := flag.NewFlagSet("report", flag.ContinueOnError)
	day := flags.String("day", "", "Pacific billing day (YYYY-MM-DD, defaults to today)")
	group := flags.String("billing-group", "default", "gateway Google Maps billing group")
	if err := flags.Parse(args); err != nil {
		return err
	}
	if flags.NArg() != 0 || !groupName.MatchString(*group) {
		return errors.New("supply a valid Google Maps billing group")
	}
	pacific, err := time.LoadLocation("America/Los_Angeles")
	if err != nil {
		return err
	}
	if *day == "" {
		*day = time.Now().In(pacific).Format(time.DateOnly)
	}
	if _, err := time.Parse(time.DateOnly, *day); err != nil {
		return errors.New("supply --day in YYYY-MM-DD format")
	}
	client, err := openQuotaRedis()
	if err != nil {
		return err
	}
	defer client.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	report, err := readDailyReport(ctx, client, *day, *group)
	if err != nil {
		return err
	}
	encoder := json.NewEncoder(out)
	encoder.SetIndent("", "  ")
	return encoder.Encode(report)
}

func readDailyReport(ctx context.Context, client *redis.Client, day, group string) (dailyReport, error) {
	report := dailyReport{
		Day: day, DayTimezone: "America/Los_Angeles", BillingGroup: group,
		Note: "Local request attempts through the gateway; compare by SKU and billable unit.",
	}
	skus := make([]string, 0, len(googleMonthlyCaps))
	for sku := range googleMonthlyCaps {
		skus = append(skus, sku)
	}
	slices.Sort(skus)
	keys := make([]string, len(skus))
	for i, sku := range skus {
		keys[i] = googleDailyKey(day, sku, "billing:"+group)
	}
	counters, err := client.MGet(ctx, keys...).Result()
	if err != nil {
		return dailyReport{}, errors.New("gateway quota report unavailable")
	}
	report.SKUs = make([]dailySKU, len(skus))
	for i, sku := range skus {
		var used int64
		if counters[i] != nil {
			value, ok := counters[i].(string)
			used, err = strconv.ParseInt(value, 10, 64)
			if !ok || err != nil || used < 0 {
				return dailyReport{}, errors.New("invalid daily quota counter")
			}
		}
		report.SKUs[i] = dailySKU{SKU: sku, Used: used}
	}
	return report, nil
}
