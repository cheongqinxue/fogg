# Google Maps quota safety and billing reconciliation

**Reviewed:** 2026-11-14. **No live Google Maps requests are needed** to use or
verify these controls.

## What local enforcement guarantees

For an uncached Google Maps request, the standalone gateway atomically reserves
estimated SKU units for the credential and its billing group before forwarding
the request. Matrix reservations count origin-destination pairs. The gateway
refunds a failure before the client acquires an upstream connection. Ambiguous
failures and provider HTTP errors remain counted. Each application retry needs
its own reservation.

The gateway rejects unsupported Places fields and wildcard masks. Routes
Two-Wheeler mode maps to Enterprise. Update the billing rules when adding
request features. See [Google Maps pricing](google-maps-pricing.md).

The gateway fails closed when its Redis quota store is unavailable. Usage by
direct callers and other projects can still consume the shared allowance.
Keep a shared gateway billing group for keys on the same billing account,
account for existing usage before switching traffic over, and use Google-side
quotas where an independent breaker is needed.

## Add a Google-side hard stop

Set per-API daily quotas in Google Cloud Console as an independent breaker.
Google says daily quotas reset at midnight Pacific Time. For a conservative
monthly free-tier ceiling, choose the **lowest free cap among SKUs that API can
trigger** and set its daily quota no higher than `floor(monthly free cap / 31)`;
use the SKU's billable unit. For example, 10,000 units gives 322/day; 5,000
gives 161; 1,000 gives 32.
For Compute Route Matrix, the quota must be measured in elements, not API
requests. A request with 20 elements consumes 20 units. This daily setting can
stop service for the rest of the day and must account for any other clients
sharing that project. It is a hard per-project API quota, but it does **not**
reserve the billing account's free allowance for this project. Google
documents daily quota controls in
[Manage costs](https://developers.google.com/maps/billing-and-pricing/manage-costs).

Google's monthly free-use thresholds and the monthly local counter are not a
substitute for this daily project quota: Google billing can aggregate usage at
a broader billing-account scope, while this Redis counter only sees this
service's traffic.

## Compare local use with billing the next day

The gateway updates Pacific daily and monthly counters in the same Redis
operation. Use its [daily quota report](../gateway/README.md#reconcile-google-maps-usage)
for traffic sent through the gateway. For historical traffic from the direct
Python client, run its separate report against the legacy Redis or SQLite store.

```bash
uv run --project agent python -m gmaps.quota.report --day YYYY-MM-DD
```

Enable **Cloud Billing standard usage cost export** to BigQuery for the billing
account. Billing export is delayed and has no delivery-time guarantee, so check
the prior day's usage after it appears; a discrepancy is detection, not a
real-time blocker. Do not interpret cost alone as request count: compare SKU,
usage amount, usage unit, project, and Pacific usage date. Exclude credits when
comparing raw usage. Google documents the export schema and its latency caveat
in [Export Cloud Billing data to BigQuery](https://cloud.google.com/billing/docs/how-to/export-data-bigquery)
and [standard usage cost data](https://cloud.google.com/billing/docs/how-to/export-data-bigquery-tables/standard-usage).

Example query for the standard export table (replace the table identifier and
project ID):

```sql
SELECT
  DATE(usage_start_time, "America/Los_Angeles") AS pacific_day,
  project.id AS project_id,
  sku.description AS sku,
  usage.unit AS usage_unit,
  SUM(usage.amount) AS usage_amount,
  SUM(cost) AS gross_cost
FROM `BILLING_PROJECT.BILLING_DATASET.gcp_billing_export_v1_BILLING_ACCOUNT_ID`
WHERE service.description = "Google Maps Platform"
  AND project.id = "YOUR_MAPS_PROJECT_ID"
  AND DATE(usage_start_time, "America/Los_Angeles") = DATE_SUB(
    CURRENT_DATE("America/Los_Angeles"), INTERVAL 1 DAY
  )
GROUP BY pacific_day, project_id, sku, usage_unit
ORDER BY sku;
```

SKU labels in billing may not match internal names one-to-one. Maintain a
reviewed mapping from each billing SKU description and unit to the internal
SKU in `gmaps/requests/sku.py`; investigate any billing row without a mapping
and any material local-vs-billing count difference. BigQuery storage and query
usage can themselves incur charges; apply the project's normal controls.

## Operational checks

- Keep paid provider traffic routed through the same standalone gateway and its persistent quota store.
- Use Redis persistence and backups appropriate for quota state. The gateway uses AOF with fsync on each quota write. After data loss, pause Maps traffic until counters are reconciled.
- Review the prior Pacific day after billing export arrives and investigate
  mismatches before continuing if local usage appears understated.
- Review monthly usage in Google Cloud Billing; local enforcement cannot
  observe calls made elsewhere on the billing account.
- Use explicit Places field masks for the SKU you intend to request.
