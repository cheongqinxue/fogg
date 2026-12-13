"""Read the account's seeded idea summary without exposing captured HTML."""

import json
import os

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def main() -> None:
    """Print ready ideas and their account-scoped place links for UAT assertions."""
    url = os.environ["AGENT_DATABASE_URL"]
    target = conninfo_to_dict(url)
    if (
        not os.environ.get("UAT_RUN_DIR")
        or target.get("host") != "127.0.0.1"
        or target.get("password") != "fogg-uat"
    ):
        raise SystemExit("Retrieval evidence requires the isolated UAT database.")

    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        account = conn.execute(
            "SELECT account_id FROM user_password_credentials WHERE email = %s",
            (os.environ.get("UAT_LOGIN_EMAIL", "user@fogg.com").strip().lower(),),
        ).fetchone()
        if account is None:
            raise SystemExit("The UAT login account has not been created.")
        ideas = conn.execute(
            """SELECT i.idea_id, i.status, i.capture->>'page_title' AS title,
                      i.enrichment_result->>'location_name' AS location_name,
                      i.enrichment_result->>'location_resolution' AS location_resolution,
                      p.name AS place_name, p.country_code, p.parent_region
               FROM ideas i
               LEFT JOIN idea_places ip USING (account_id, idea_id)
               LEFT JOIN places p USING (account_id, place_id)
               WHERE i.account_id = %s ORDER BY i.created_at, i.idea_id""",
            (account["account_id"],),
        ).fetchall()
    print(json.dumps({"ideas": ideas}, default=str))


if __name__ == "__main__":
    main()
