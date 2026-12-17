"""Read sanitized Ideas evidence for the seeded account in disposable UAT Postgres."""

import json
import os
import sys

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def main() -> None:
    """Print capture, place, and notification evidence without exposing captured HTML."""
    url = os.environ["AGENT_DATABASE_URL"]
    target = conninfo_to_dict(url)
    if (
        not os.environ.get("UAT_RUN_DIR")
        or target.get("host") != "127.0.0.1"
        or target.get("password") != "fogg-uat"
    ):
        raise SystemExit("Idea evidence requires the isolated UAT database.")

    page_urls = sys.argv[1:]
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        account = conn.execute(
            "SELECT account_id FROM user_password_credentials WHERE email = %s",
            (os.environ.get("UAT_LOGIN_EMAIL", "user@fogg.com").strip().lower(),),
        ).fetchone()
        if account is None:
            raise SystemExit("The UAT login account has not been created.")
        account_id = account["account_id"]
        ideas = conn.execute(
            """SELECT idea_id, capture_id, capture->>'kind' AS kind, capture->>'source_url' AS source_url,
                      capture->>'page_url' AS page_url, capture->>'media_url' AS media_url,
                      coalesce(length(capture->>'page_context_html') > 0, false)
                          AS page_context_captured,
                      status, failure_reason, enrichment_result->>'location_name' AS location_name,
                      enrichment_result->>'location_resolution' AS location_resolution
               FROM ideas
               WHERE account_id = %s AND capture->>'page_url' = ANY(%s::text[])
               ORDER BY created_at, idea_id""",
            (account_id, page_urls),
        ).fetchall()
        idea_ids = [idea["idea_id"] for idea in ideas]
        places = conn.execute(
            """WITH linked_places AS (
                   SELECT account_id, place_id,
                          array_agg(idea_id ORDER BY idea_id) AS linked_idea_ids
                   FROM idea_places
                   WHERE account_id = %s AND idea_id = ANY(%s::uuid[])
                   GROUP BY account_id, place_id
               )
               SELECT p.place_id, p.name, p.country_code, p.parent_region,
                      p.provider, p.provider_place_id,
                      ST_X(p.point_geometry) AS longitude, ST_Y(p.point_geometry) AS latitude,
                      lp.linked_idea_ids
               FROM linked_places lp
               JOIN places p USING (account_id, place_id)
               ORDER BY p.name, p.place_id""",
            (account_id, idea_ids),
        ).fetchall()
        notification = conn.execute(
            """SELECT count(*) AS total
               FROM agent_chat_messages
               WHERE account_id = %s
                 AND message #>> '{data,additional_kwargs,lc_source}' = 'idea_ingestion'
                 AND message #>> '{data,additional_kwargs,lc_data,idea_id}' = ANY(%s::text[])""",
            (account_id, [str(idea_id) for idea_id in idea_ids]),
        ).fetchone()
    assert notification is not None
    print(
        json.dumps(
            {"ideas": ideas, "places": places, "notification_count": notification["total"]},
            default=str,
        )
    )


if __name__ == "__main__":
    main()
