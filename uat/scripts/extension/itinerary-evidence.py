"""Read saved itinerary summaries and ordered step labels from isolated UAT Postgres."""

import json
import os

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def main() -> None:
    """Print the seeded account's trip evidence without saving chat or profile data."""
    url = os.environ["AGENT_DATABASE_URL"]
    target = conninfo_to_dict(url)
    if (
        not os.environ.get("UAT_RUN_DIR")
        or target.get("host") != "127.0.0.1"
        or target.get("password") != "fogg-uat"
    ):
        raise SystemExit("Itinerary evidence requires the isolated UAT database.")

    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        account = conn.execute(
            "SELECT account_id FROM user_password_credentials WHERE email = %s",
            (os.environ.get("UAT_LOGIN_EMAIL", "user@fogg.com").strip().lower(),),
        ).fetchone()
        if account is None:
            raise SystemExit("The UAT login account has not been created.")
        trips = conn.execute(
            """SELECT t.trip_id, t.status, t.starts_on, t.ends_on,
                      v.itinerary_version_id, v.version_number, v.name AS itinerary_name,
                      coalesce(steps.items, '[]'::jsonb) AS steps
               FROM trips t
               LEFT JOIN itinerary_versions v
                 ON v.trip_id = t.trip_id AND v.itinerary_version_id = t.head_itinerary_version_id
               LEFT JOIN LATERAL (
                   SELECT jsonb_agg(jsonb_build_object('kind', s.kind, 'label', s.details->>'label')
                                    ORDER BY s.sequence) AS items
                   FROM itinerary_version_steps s
                   WHERE s.itinerary_version_id = v.itinerary_version_id
               ) steps ON true
               WHERE t.account_id = %s
               ORDER BY t.created_at, t.trip_id""",
            (account["account_id"],),
        ).fetchall()
    print(json.dumps({"trips": trips}, default=str))


if __name__ == "__main__":
    main()
