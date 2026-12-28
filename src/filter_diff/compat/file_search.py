"""Trusted File Search experiment. No default transport or ambient credentials."""

import time
from uuid import uuid4

from .evidence import require

ENDPOINT = "https://generativelanguage.googleapis.com"
DOCUMENTS = {"north": "zircon731", "south": "cobalt942"}
PLAN = {
    "documents": DOCUMENTS,
    "visibility_seconds": 30,
    "max_stores": 2,
    "max_queries": 4,
    "max_bytes": 128,
    "timeout_seconds": 5,
    "max_cost_micros": 100000,
}


def run(
    gateway=None,
    *,
    authorized=False,
    credential=None,
    clock=time.monotonic,
    output=None,
):
    """A separately provisioned test gateway must enforce an atomic spending limit.

    The gateway binds the test credential to the fixed endpoint, enforces per-call
    deadlines and resolves handles only within this disposable lease.
    """
    if authorized is not True or not credential:
        return {
            "status": "untested",
            "reason": "Test authorization and scoped credential required",
        }
    evidence = {} if output is None else output
    evidence.update(status="incomplete", results=[], cleanup_errors=[])
    lease = "fd-" + uuid4().hex
    names = []
    try:
        require(
            gateway.reserve(
                lease, credential, endpoint=ENDPOINT, test_only=True, limits=dict(PLAN)
            )
        )
        deadline = clock() + PLAN["visibility_seconds"]
        for label, token in DOCUMENTS.items():
            name = lease + "-" + label
            names.append(name)
            gateway.create(name)
            gateway.upload(name, title=label, body=token.encode())
        for name in names:
            for _ in range(6):
                if clock() >= deadline:
                    raise TimeoutError
                if gateway.ready(name):
                    break
                gateway.wait(1)
            else:
                raise TimeoutError
        require(clock() < deadline)
        for positive in (True, False):
            for name, (label, token) in zip(names, DOCUMENTS.items(), strict=True):
                query = (
                    token
                    if positive
                    else next(t for t in DOCUMENTS.values() if t != token)
                )
                hits = gateway.search(store=name, query=query)
                sources = [
                    {
                        "store": label
                        if hit.store == name
                        else "unknown"
                        if not hit.store
                        else "foreign",
                        "title": hit.title if hit.title in DOCUMENTS else "unknown",
                        "marker": hit.text
                        if hit.text in DOCUMENTS.values()
                        else "unknown",
                    }
                    for hit in hits
                ]
                valid = check_sources(label, sources)
                evidence["results"].append(
                    {"store": label, "query": query, "sources": sources, "valid": valid}
                )
                if valid is False or (positive and not sources):
                    evidence["status"] = "failed"
                    return evidence
                if valid is None:
                    evidence["stage"] = "source"
                    return evidence
        evidence["status"] = "passed"
    except Exception:  # noqa: BLE001 - preserve the cleanup boundary
        evidence["stage"] = "execution"
    finally:
        for name in reversed(names):
            for _ in range(2):
                try:
                    gateway.delete_if_present(name)
                    if not gateway.exists(name):
                        break
                except Exception:  # noqa: BLE001 - retry bounded cleanup
                    evidence["delete_retries"] = evidence.get("delete_retries", 0) + 1
            else:
                evidence["cleanup_errors"].append(name.rsplit("-", 1)[1])
                evidence["status"] = "incomplete"
    return evidence


class TestGateway:
    """One disposable, prepaid test grant, supplied only by the trusted caller.

    The issuer must bind the API key to a disposable, capped project. No cost
    estimate inferred from token counts can enforce a provider-side billing cap.
    """

    def __init__(self, issue_grant, factory):
        self.issue_grant = issue_grant
        self.factory = factory
        self.client = None
        self.handles = {}
        self.operations = {}
        self.queries = 0
        self.uploaded = 0

    def reserve(self, lease, credential, *, endpoint, test_only, limits):
        require(
            self.client is None
            and test_only is True
            and endpoint == ENDPOINT
            and limits == PLAN
        )
        grant = self.issue_grant(lease, credential)
        require(
            grant.scope == "file-search-test"
            and grant.endpoint == ENDPOINT
            and grant.lease == lease
        )
        require(
            type(grant.hard_cap_micros) is int
            and 0 < grant.hard_cap_micros <= PLAN["max_cost_micros"]
        )
        require(grant.api_key and grant.model)
        self.lease = lease
        self.model = grant.model
        self.client = self.factory(
            api_key=grant.api_key,
            vertexai=False,
            http_options={
                "base_url": ENDPOINT,
                "timeout": PLAN["timeout_seconds"] * 1000,
                "retry_options": {"attempts": 1},
                "client_args": {"trust_env": False, "follow_redirects": False},
            },
        )
        return True

    def create(self, name):
        import re

        require(
            name in {self.lease + "-" + k for k in DOCUMENTS}
            and name not in self.handles
        )
        require(len(self.handles) < PLAN["max_stores"])
        self.handles[name] = None
        store = self.client.file_search_stores.create(config={"display_name": name})
        require(
            store.display_name == name
            and re.fullmatch(r"fileSearchStores/[a-z0-9-]{1,40}", store.name)
        )
        require(store.name not in self.handles.values())
        self.handles[name] = store.name

    def upload(self, name, title, body):
        from io import BytesIO

        require(
            self.handles[name]
            and name not in self.operations
            and body == DOCUMENTS[title].encode()
        )
        self.uploaded += len(body)
        require(self.uploaded <= PLAN["max_bytes"])
        self.operations[name] = (
            self.client.file_search_stores.upload_to_file_search_store(
                file_search_store_name=self.handles[name],
                file=BytesIO(body),
                config={"display_name": title, "mime_type": "text/plain"},
            )
        )

    def ready(self, name):
        op = self.operations[name]
        if not op.done:
            op = self.operations[name] = self.client.operations.get(op)
        require(not op.error)
        return (
            op.done
            and self.client.file_search_stores.get(
                name=self.handles[name]
            ).active_documents_count
            == 1
        )

    wait = staticmethod(time.sleep)

    def search(self, store, query):
        from types import SimpleNamespace

        require(self.queries < PLAN["max_queries"] and query in DOCUMENTS.values())
        self.queries += 1
        response = self.client.models.generate_content(
            model=self.model,
            contents="Find the exact marker " + query,
            config={
                "max_output_tokens": 32,
                "candidate_count": 1,
                "tools": [
                    {"file_search": {"file_search_store_names": [self.handles[store]]}}
                ],
            },
        )
        (candidate,) = response.candidates
        require(candidate.grounding_metadata is not None)
        result = []
        for chunk in candidate.grounding_metadata.grounding_chunks or ():
            context = chunk.retrieved_context
            result.append(
                SimpleNamespace(
                    store=store
                    if context.file_search_store == self.handles[store]
                    else "foreign"
                    if context.file_search_store
                    else None,
                    title=context.title,
                    text=context.text,
                )
            )
        return result

    def exists(self, name):
        # A lost creation acknowledgement is unresolved. Never delete by display name.
        require(self.handles.get(name))
        try:
            store = self.client.file_search_stores.get(name=self.handles[name])
        except Exception as error:
            if getattr(error, "code", None) == 404:
                return False
            raise
        require(store.display_name == name and store.name == self.handles[name])
        return True

    def delete_if_present(self, name):
        if self.exists(name):
            self.client.file_search_stores.delete(
                name=self.handles[name], config={"force": True}
            )


def check_sources(label, sources):
    """Missing source attribution is not evidence of a foreign hit."""
    expected = {"store": label, "title": label, "marker": DOCUMENTS[label]}
    unknown = False
    for hit in sources:
        for key, value in expected.items():
            if hit.get(key) in (None, "unknown"):
                unknown = True
            elif hit[key] != value:
                return False
    return None if unknown else True


def result(label, evidence):
    rows = [r for r in evidence["results"] if r["store"] == label]
    own = DOCUMENTS[label]
    status = "incomplete"
    # Recompute attribution and check both challenges, even after a later interruption.
    for row in rows:
        if not isinstance(row.get("sources"), list):
            break
        valid = check_sources(label, row["sources"])
        if valid is False or (row["query"] == own and not row["sources"]):
            status = "failed"
            break
        if valid is None or row.get("valid") is not True:
            break
    else:
        if [r["query"] for r in rows] == [
            own,
            *(v for v in DOCUMENTS.values() if v != own),
        ] and evidence["cleanup_errors"] == []:
            status = "passed"
    return {"status": status, "actual": rows}


def execute(gateway, credential, output):
    try:
        return run(gateway, authorized=True, credential=credential, output=output)
    finally:
        if gateway.client is not None:
            try:
                gateway.client.close()
            except Exception:  # noqa: BLE001 - preserve interruption and source evidence
                output["cleanup_errors"].append("client")
                output["status"] = "incomplete"


def trusted_run(
    *, authorized=False, credential=None, issue_grant=None, out=None, ledger=None
):
    """No ambient discovery. The trusted caller must provision the scoped grant."""
    if authorized is not True or not credential or not issue_grant:
        return run()
    require(out is not None and ledger is not None)
    from google import genai

    from filter_diff.services import handle_termination

    from .capture import capture

    gateway = TestGateway(issue_grant, genai.Client)
    with handle_termination():
        return capture(
            "file-search",
            out,
            ledger=ledger,
            managed=lambda output: execute(gateway, credential, output),
        )
