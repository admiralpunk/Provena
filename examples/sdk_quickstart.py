"""Remember a decision and recall it with the typed client.

    export PROVENA_API_KEY=... PROVENA_SCOPE_ID=...   # or: Provena.from_env(host="claude")
    python examples/sdk_quickstart.py

CI type-checks this file with ``mypy --strict`` as a consumer of provena.client.
"""

import asyncio

from provena.client import AsyncProvena, Provena, ProvenaAPIError, RecalledClaim


def show(claim: RecalledClaim) -> str:
    authority = ", ".join(source["authority"] for source in claim["sources"])
    return f"{claim['subject']} {claim['predicate']} {claim['value']} [{claim['status']}; authority: {authority}]"


def main() -> None:
    with Provena.from_env() as memory:
        saved = memory.remember("We chose PostgreSQL for the billing service", "billing service", "database", {"engine": "PostgreSQL"})
        if saved["claim"] is not None:
            print("saved candidate claim", saved["claim"]["id"])
        try:
            for claim in memory.recall("what database does billing use?", limit=3)["claims"]:
                print(show(claim))  # provisional context: candidate claims are unreviewed
        except ProvenaAPIError as error:
            print("recall failed:", error.status_code, error.detail)


async def recall_async(question: str) -> list[str]:
    async with AsyncProvena.from_env() as memory:
        return [show(claim) for claim in (await memory.recall(question))["claims"]]


if __name__ == "__main__":
    main()
    print(asyncio.run(recall_async("billing database")))
