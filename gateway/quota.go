package main

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"log"
	"math"
	"strconv"
	"time"

	"github.com/redis/go-redis/v9"
)

type reservation struct {
	keys         []string
	monthlyCount int
	units        int64
	cap          int64
	ttl          time.Duration
	slot         bool
	sku          string
}

type quotaStore interface {
	reserve(context.Context, reservation) (bool, error)
	refund(context.Context, reservation) error
	ping(context.Context) error
}

type redisQuota struct {
	client        *redis.Client
	warnRatio     float64
	warnRemaining int64
}

// Monthly counters are checked against the cap. Daily counters record the same
// units in the same transaction. Zero cap represents an unlimited-free SKU.
var reserveScript = redis.NewScript(`
local units, cap, ttl, monthly, count, warn_at =
    tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3]),
    tonumber(ARGV[4]), tonumber(ARGV[5]), tonumber(ARGV[6])
local totals = {}
for i = 1, count do
    local raw = redis.call('GET', KEYS[i]) or '0'
    local used = tonumber(raw)
    if not used or used < 0 or not string.match(raw, '^%d+$') or used + units > 9007199254740991 then
        return redis.error_reply('invalid quota counter')
    end
    totals[i] = used + units
    if i <= monthly and cap > 0 and totals[i] > cap then return 0 end
end
for i = 1, count do
    redis.call('INCRBY', KEYS[i], units)
    redis.call('PEXPIRE', KEYS[i], ttl)
end
if #KEYS > count and totals[monthly] >= warn_at then
    if redis.call('SET', KEYS[count + 1], '1', 'PX', ttl, 'NX') then
        return totals[monthly] + 1
    end
end
return 1
`)

// Refund only a known unsent attempt. Never recreate missing counters.
var refundScript = redis.NewScript(`
local units = tonumber(ARGV[1])
for _, key in ipairs(KEYS) do
    local raw = redis.call('GET', key) or '0'
    if not string.match(raw, '^%d+$') or tonumber(raw) > 9007199254740991 then
        return redis.error_reply('invalid quota counter')
    end
end
for _, key in ipairs(KEYS) do
    local used = tonumber(redis.call('GET', key) or '0')
    if used > 0 then redis.call('DECRBY', key, math.min(used, units)) end
end
return 1
`)

func (store redisQuota) reserve(ctx context.Context, req reservation) (bool, error) {
	if req.slot {
		return store.client.SetNX(ctx, req.keys[0], "1", req.ttl).Result()
	}
	// Keep closed periods available for reconciliation without carrying them into the new period.
	retention := req.ttl + 35*24*time.Hour
	keys, warnAt := req.keys, int64(0)
	if req.sku != "" && req.cap > 0 && store.warnRatio >= 0 {
		keys = append(append([]string(nil), keys...), keys[req.monthlyCount-1]+":warned")
		warnAt = min(int64(math.Ceil(float64(req.cap)*store.warnRatio)), req.cap-store.warnRemaining)
	}
	result, err := reserveScript.Run(ctx, store.client, keys, req.units, req.cap, retention.Milliseconds(),
		req.monthlyCount, len(req.keys), warnAt).Int64()
	if err == nil && result > 1 {
		used := result - 1
		log.Printf("Google Maps quota threshold for %s: used %d of %d (%d remaining)", req.sku, used, req.cap, req.cap-used)
	}
	return result > 0, err
}

func (store redisQuota) refund(ctx context.Context, req reservation) error {
	return refundScript.Run(ctx, store.client, req.keys, req.units).Err()
}

func (store redisQuota) ping(ctx context.Context) error { return store.client.Ping(ctx).Err() }

func fingerprint(secret []byte, provider, key string) string {
	mac := hmac.New(sha256.New, secret)
	mac.Write([]byte(provider))
	mac.Write([]byte{0})
	mac.Write([]byte(key))
	return hex.EncodeToString(mac.Sum(nil))
}

func googleDailyKey(day, sku, scope string) string {
	return "gateway:v1:google_maps:daily:" + day + ":" + sku + ":" + scope
}

func monthlyReservation(now time.Time, provider, sku, id, group string, units, cap int64) reservation {
	startOfNextMonth := time.Date(now.Year(), now.Month()+1, 1, 0, 0, 0, 0, now.Location())
	prefix := "gateway:v1:" + provider + ":" + now.Format("2006-01") + ":" + sku
	scopes := []string{"credential:" + id}
	if group != "" {
		scopes = append(scopes, "billing:"+group)
	}
	req := reservation{monthlyCount: len(scopes), units: units, cap: cap, ttl: max(time.Millisecond, startOfNextMonth.Sub(now))}
	for _, scope := range scopes {
		req.keys = append(req.keys, prefix+":"+scope)
	}
	if provider == googleMaps {
		req.sku = sku
		for _, scope := range scopes {
			req.keys = append(req.keys, googleDailyKey(now.Format("2006-01-02"), sku, scope))
		}
	}
	return req
}

func retryAfter(wait time.Duration) string {
	return strconv.FormatInt(int64((wait+time.Second-1)/time.Second), 10)
}
