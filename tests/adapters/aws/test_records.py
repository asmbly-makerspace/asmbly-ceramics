"""`DynamoDbRecords`' requests and failures, on botocore's `Stubber` (and moto where a real
table answers better). The contract suite (`tests/adapters/contract/`) covers behavior."""

import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from botocore.exceptions import ConnectTimeoutError, NoCredentialsError, ReadTimeoutError
from botocore.stub import ANY, Stubber

from asmbly_ceramics.adapters.aws import keys
from asmbly_ceramics.adapters.aws.records import DynamoDbRecords
from asmbly_ceramics.domain.dropoff import DropOffState
from asmbly_ceramics.domain.email import EmailKind, EmailStatus, new_email
from asmbly_ceramics.domain.ids import DropOffId, ItemId, LoadId, NoteId
from asmbly_ceramics.domain.load import LIVE_STATUSES, LoadStatus
from asmbly_ceramics.domain.studio import CatalogList
from asmbly_ceramics.ports.errors import RecordsUnavailable
from asmbly_ceramics.ports.records import CommitOutcomeUnknown, Conflict, Put, Update
from tests.adapters.conftest import TABLE, a_client, assert_nothing_holds
from tests.domain.builders import (
    NOW,
    TEST_EMAIL,
    TEST_NAME,
    TEST_NOTE_TEXT,
    a_drop_off,
    a_load,
    a_note,
)

AWS_TEXT = "The conditional request failed for an item holding " + TEST_EMAIL


@pytest.fixture
def stubbed() -> Iterator[tuple[DynamoDbRecords, Stubber]]:
    client = a_client("dynamodb")
    with Stubber(client) as stubber:
        yield DynamoDbRecords(client, TABLE), stubber
        stubber.assert_no_pending_responses()


def item_of(entity: Any, version: int | None = 1) -> dict[str, Any]:
    return keys.to_item(entity, keys.item_key(entity), version)


def test_get_uses_consistent_reads(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    stubber.add_response(
        "get_item",
        {"Item": item_of(a_drop_off(12))},
        {"TableName": TABLE, "Key": keys.drop_off_key(DropOffId(12)), "ConsistentRead": True},
    )
    stubber.add_response(
        "get_item", {}, {"TableName": TABLE, "Key": keys.load_key(LoadId(4)), "ConsistentRead": True}
    )
    assert records.drop_off(DropOffId(12)) == replace(a_drop_off(12), version=1)
    assert records.load(LoadId(4)) is None


def test_a_read_of_another_kind_under_a_key_is_none(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    stubber.add_response("get_item", {"Item": item_of(a_load(1))})
    assert records.drop_off(DropOffId(1)) is None


def test_commit_new_uses_attribute_not_exists(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    drop_off = a_drop_off(12)
    stubber.add_response(
        "transact_write_items",
        {},
        {
            "TransactItems": [
                {
                    "Put": {
                        "TableName": TABLE,
                        "Item": item_of(drop_off, 1),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            ],
            "ClientRequestToken": ANY,
        },
    )
    records.commit([Put(drop_off)])


def test_commit_update_checks_and_bumps_version(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    load = replace(a_load(4), version=3)
    stubber.add_response(
        "transact_write_items",
        {},
        {
            "TransactItems": [
                {
                    "Put": {
                        "TableName": TABLE,
                        "Item": item_of(load, 4),
                        "ConditionExpression": "#v = :expected",
                        "ExpressionAttributeNames": {"#v": "version"},
                        "ExpressionAttributeValues": {":expected": {"N": "3"}},
                    }
                }
            ],
            "ClientRequestToken": ANY,
        },
    )
    records.commit([Update(load)])


def test_each_commit_sends_its_own_request_token() -> None:
    client = a_client("dynamodb")
    tokens: list[str] = []
    with Stubber(client) as stubber:
        for _ in range(2):
            stubber.add_response("transact_write_items", {})
        client.meta.events.register(
            "provide-client-params.dynamodb.TransactWriteItems",
            lambda params, **_: tokens.append(params["ClientRequestToken"]),
        )
        records = DynamoDbRecords(client, TABLE)
        records.commit([Put(a_drop_off(1))])
        records.commit([Put(a_drop_off(1))])
    assert len(tokens) == 2
    assert tokens[0] != tokens[1]
    assert all(len(token) == 36 for token in tokens)  # a UUID, within the 36 allowed


def test_commit_close_removes_personal_attributes() -> None:
    closed = replace(a_drop_off(1, DropOffState.CLOSED), version=2)
    item = item_of(closed, 3)
    for name in ("contact_name", "contact_email", "contact_phone", "rejection_message"):
        assert name not in item
    assert "rejection_reason" in item  # what the counts and `is_item_used` need stays
    assert TEST_EMAIL not in repr(item)
    assert TEST_NAME not in repr(item)


def test_commit_refuses_more_than_100_changes_before_calling_aws(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, _ = stubbed  # no response queued: any call would fail the test
    with pytest.raises(ValueError, match="100"):
        records.commit([Put(a_drop_off(n)) for n in range(1, 102)])


def test_commit_refuses_two_changes_on_one_key(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, _ = stubbed
    with pytest.raises(ValueError, match="one key"):
        records.commit([Put(a_drop_off(1)), Update(replace(a_drop_off(1), version=1))])


def test_transaction_cancelled_maps_reasons_to_the_ids_that_conflicted(
    stubbed: tuple[DynamoDbRecords, Stubber], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    records, stubber = stubbed
    email = new_email(DropOffId(3), EmailKind.RECEIVED, NOW)
    stubber.add_client_error(
        "transact_write_items",
        service_error_code="TransactionCanceledException",
        service_message=AWS_TEXT,
        http_status_code=400,
        modeled_fields={
            "CancellationReasons": [
                {"Code": "None"},
                {"Code": "ConditionalCheckFailed", "Message": AWS_TEXT},
                {"Code": "TransactionConflict"},
            ]
        },
    )
    with pytest.raises(Conflict) as refused:
        records.commit([Put(a_drop_off(1)), Put(a_drop_off(2)), Put(email)])
    assert refused.value.ids == ("AC-2", "AC-3")
    assert AWS_TEXT not in str(refused.value)
    assert_nothing_holds(caplog.records, TEST_EMAIL)


def test_a_cancellation_for_another_reason_wrote_nothing_and_is_unavailable(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    stubber.add_client_error(
        "transact_write_items",
        service_error_code="TransactionCanceledException",
        modeled_fields={"CancellationReasons": [{"Code": "ThrottlingError"}]},
    )
    with pytest.raises(RecordsUnavailable) as raised:
        records.commit([Put(a_drop_off(1))])
    assert not isinstance(raised.value, CommitOutcomeUnknown)
    assert raised.value.code == "TransactionCanceledException"


@pytest.mark.parametrize(
    "code", ["ProvisionedThroughputExceededException", "ThrottlingException", "RequestLimitExceeded"]
)
def test_throttling_becomes_records_unavailable_and_logs_the_code_only(
    stubbed: tuple[DynamoDbRecords, Stubber], caplog: pytest.LogCaptureFixture, code: str
) -> None:
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    records, stubber = stubbed
    stubber.add_client_error("transact_write_items", service_error_code=code, service_message=AWS_TEXT)
    with pytest.raises(RecordsUnavailable) as raised:
        records.commit([Put(a_drop_off(1))])
    assert not isinstance(raised.value, CommitOutcomeUnknown)  # nothing was written
    assert raised.value.code == code
    [record] = [r for r in caplog.records if getattr(r, "event", "") == "aws_call_failed"]
    assert (vars(record)["kind"], vars(record)["error_code"]) == ("transact_write_items", code)
    assert_nothing_holds(caplog.records, TEST_EMAIL, AWS_TEXT)


@pytest.mark.parametrize("code", ["TransactionInProgressException", "InternalServerError"])
def test_an_answer_that_leaves_the_outcome_open_is_commit_outcome_unknown(
    stubbed: tuple[DynamoDbRecords, Stubber], code: str
) -> None:
    records, stubber = stubbed
    stubber.add_client_error("transact_write_items", service_error_code=code, http_status_code=500)
    with pytest.raises(CommitOutcomeUnknown) as raised:
        records.commit([Put(a_drop_off(1))])
    assert raised.value.code == code
    assert isinstance(raised.value, RecordsUnavailable)  # every caller of RecordsUnavailable copes


def test_an_error_after_botocores_retries_is_commit_outcome_unknown(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    # An earlier try may have timed out after DynamoDB took it.
    records, stubber = stubbed
    stubber.add_client_error(
        "transact_write_items",
        service_error_code="ThrottlingException",
        response_meta={"RetryAttempts": 2},
    )
    with pytest.raises(CommitOutcomeUnknown):
        records.commit([Put(a_drop_off(1))])


def raising(error: Exception) -> Any:
    def handler(**_: Any) -> None:
        raise error

    return handler


def test_a_timed_out_commit_is_commit_outcome_unknown() -> None:
    # TransactWriteItems' page: a timed-out request can be repeated with the same token;
    # until then it may land, even after a strongly consistent read found nothing.
    client = a_client("dynamodb")
    client.meta.events.register(
        "before-send.dynamodb.TransactWriteItems",
        raising(ReadTimeoutError(endpoint_url="https://dynamodb.us-east-2.amazonaws.com")),
    )
    with pytest.raises(CommitOutcomeUnknown) as raised:
        DynamoDbRecords(client, TABLE).commit([Put(a_drop_off(1))])
    assert raised.value.code == "ReadTimeoutError"


def test_a_connect_timeout_may_follow_a_retried_timeout_so_is_unknown() -> None:
    client = a_client("dynamodb")
    client.meta.events.register(
        "before-send.dynamodb.TransactWriteItems",
        raising(ConnectTimeoutError(endpoint_url="https://dynamodb.us-east-2.amazonaws.com")),
    )
    with pytest.raises(CommitOutcomeUnknown):
        DynamoDbRecords(client, TABLE).commit([Put(a_drop_off(1))])


def test_a_commit_without_credentials_wrote_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    client = a_client("dynamodb")
    client.meta.events.register("before-send.dynamodb.TransactWriteItems", raising(NoCredentialsError()))
    with pytest.raises(RecordsUnavailable) as raised:
        DynamoDbRecords(client, TABLE).commit([Put(a_drop_off(1))])
    assert not isinstance(raised.value, CommitOutcomeUnknown)
    assert raised.value.code == "NoCredentialsError"


def test_queries_follow_last_evaluated_key(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    first, second = a_drop_off(2), a_drop_off(1)
    page_key = keys.drop_off_key(first.id)
    stubber.add_response(
        "query",
        {"Items": [item_of(first)], "LastEvaluatedKey": page_key},
        {
            "TableName": TABLE,
            "IndexName": "GSI1",
            "KeyConditionExpression": "GSI1PK = :pk",
            "ExpressionAttributeValues": {":pk": {"S": "DROPOFF#waiting"}},
        },
    )
    stubber.add_response(
        "query",
        {"Items": [item_of(second)]},
        {
            "TableName": TABLE,
            "IndexName": "GSI1",
            "KeyConditionExpression": "GSI1PK = :pk",
            "ExpressionAttributeValues": {":pk": {"S": "DROPOFF#waiting"}},
            "ExclusiveStartKey": page_key,
        },
    )
    assert [d.id for d in records.drop_offs_in({DropOffState.WAITING})] == [DropOffId(1), DropOffId(2)]


def test_a_count_asks_for_no_item_and_sums_every_page(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    page_key = keys.drop_off_key(DropOffId(2))
    query = {
        "TableName": TABLE,
        "IndexName": "GSI1",
        "KeyConditionExpression": "GSI1PK = :pk",
        "FilterExpression": "#a = :v",
        "ExpressionAttributeNames": {"#a": "firing_type"},
        "ExpressionAttributeValues": {":pk": {"S": "DROPOFF#waiting"}, ":v": {"S": "bisque"}},
        "Select": "COUNT",
    }
    stubber.add_response("query", {"Count": 2, "ScannedCount": 3, "LastEvaluatedKey": page_key}, query)
    stubber.add_response("query", {"Count": 1, "ScannedCount": 1}, {**query, "ExclusiveStartKey": page_key})
    assert records.count_drop_offs_in({DropOffState.WAITING}, ItemId("bisque")) == 3


def test_a_count_of_every_firing_type_sends_no_filter(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    stubber.add_response(
        "query",
        {"Count": 4, "ScannedCount": 4},
        {
            "TableName": TABLE,
            "IndexName": "GSI1",
            "KeyConditionExpression": "GSI1PK = :pk",
            "ExpressionAttributeValues": {":pk": {"S": "DROPOFF#waiting"}},
            "Select": "COUNT",
        },
    )
    assert records.count_drop_offs_in({DropOffState.WAITING}) == 4


def test_a_count_of_no_state_sends_no_query(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, _ = stubbed
    assert records.count_drop_offs_in(set()) == 0  # the stubber has no response: a query would fail


def test_base_table_queries_are_consistent(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    stubber.add_response(
        "query",
        {"Items": []},
        {
            "TableName": TABLE,
            "KeyConditionExpression": "PK = :pk",
            "ExpressionAttributeValues": {":pk": {"S": "EMAIL#AC-1"}},
            "ConsistentRead": True,
        },
    )
    stubber.add_response(
        "query",
        {"Items": []},
        {
            "TableName": TABLE,
            "KeyConditionExpression": "PK = :pk AND begins_with(SK, :prefix)",
            "ExpressionAttributeValues": {":pk": {"S": "STUDIO"}, ":prefix": {"S": "HISTORY#"}},
            "ScanIndexForward": False,
            "ConsistentRead": True,
            "Limit": 7,
        },
    )
    assert records.emails_for(DropOffId(1)) == []
    assert records.history(5).changes == ()


def test_history_refuses_a_malformed_cursor_before_calling_aws(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    from asmbly_ceramics.ports.records import BadCursor

    records, _ = stubbed
    with pytest.raises(BadCursor):
        records.history(5, before="2026-11-13T18:30:00.000000Z#NOT-HEX-AT-ALL!")


@pytest.mark.parametrize(
    "call",
    [
        lambda r: r.drop_off(DropOffId(1)),
        lambda r: r.drop_offs_in({DropOffState.WAITING}),
        lambda r: r.emails_in({EmailStatus.PENDING}),
    ],
)
def test_a_read_failure_is_records_unavailable_with_the_code(
    stubbed: tuple[DynamoDbRecords, Stubber], call: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    records, stubber = stubbed
    operation = "get_item" if call.__code__.co_names[0] == "drop_off" else "query"
    stubber.add_client_error(operation, service_error_code="InternalServerError", service_message=AWS_TEXT)
    with pytest.raises(RecordsUnavailable) as raised:
        call(records)
    assert raised.value.code == "InternalServerError"
    assert AWS_TEXT not in str(raised.value)
    assert_nothing_holds(caplog.records, AWS_TEXT, TEST_EMAIL)


def test_an_unexpected_item_in_a_list_is_records_unavailable(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    stubber.add_response("query", {"Items": [item_of(a_load(1))]})
    with pytest.raises(RecordsUnavailable, match="UnexpectedItem"):
        records.drop_offs_in({DropOffState.WAITING})


def test_an_item_that_doesnt_parse_is_records_unavailable_not_a_crash(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    broken = item_of(a_drop_off(1))
    del broken["created_at"]
    stubber.add_response("get_item", {"Item": broken})
    with pytest.raises(RecordsUnavailable, match="UnexpectedItem") as raised:
        records.drop_off(DropOffId(1))
    assert raised.value.__suppress_context__


# A load's history, notes and date ranges (#42, #17) ---------------------------------------


def test_load_events_and_notes_query_only_their_prefix_in_the_load_partition(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    for prefix in ("EVENT#", "NOTE#"):
        stubber.add_response(
            "query",
            {"Items": []},
            {
                "TableName": TABLE,
                "KeyConditionExpression": "PK = :pk AND begins_with(SK, :prefix)",
                "ExpressionAttributeValues": {":pk": {"S": "LOAD#L-4"}, ":prefix": {"S": prefix}},
                "ConsistentRead": True,
            },
        )
    assert records.load_events(LoadId(4)) == []
    assert records.notes_for(LoadId(4)) == []


def test_note_reads_its_key_consistently(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, stubber = stubbed
    note = a_note(12, a_load(4))
    stubber.add_response(
        "get_item",
        {"Item": item_of(note)},
        {"TableName": TABLE, "Key": keys.note_key(LoadId(4), NoteId(12)), "ConsistentRead": True},
    )
    assert records.note(LoadId(4), NoteId(12)) == replace(note, version=1)


def test_loads_dated_between_reads_only_the_range_and_follows_pages(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    first, second = a_load(2, LoadStatus.FIRED), a_load(1, LoadStatus.FIRED)
    request = {
        "TableName": TABLE,
        "IndexName": "GSI1",
        "KeyConditionExpression": "GSI1PK = :pk AND GSI1SK BETWEEN :low AND :high",
        "ExpressionAttributeValues": {
            ":pk": {"S": "LOAD#fired"},
            ":low": {"S": "2026-11-01#"},
            ":high": {"S": "2026-11-30#~"},
        },
    }
    page_key = keys.load_key(first.id)
    stubber.add_response("query", {"Items": [item_of(first)], "LastEvaluatedKey": page_key}, request)
    stubber.add_response("query", {"Items": [item_of(second)]}, {**request, "ExclusiveStartKey": page_key})
    found = records.loads_dated_between({LoadStatus.FIRED}, date(2026, 11, 1), date(2026, 12, 1))
    assert [load.id for load in found] == [LoadId(1), LoadId(2)]


def test_an_empty_date_range_sends_nothing(stubbed: tuple[DynamoDbRecords, Stubber]) -> None:
    records, _ = stubbed  # DynamoDB refuses a BETWEEN whose low end is above its high end
    assert records.loads_dated_between({LoadStatus.FIRED}, date(2026, 11, 2), date(2026, 11, 1)) == []
    assert records.loads_dated_between({LoadStatus.FIRED}, date(2026, 11, 2), date(2026, 11, 2)) == []


def test_notes_written_between_reads_only_the_note_partition_s_range(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    stubber.add_response(
        "query",
        {"Items": []},
        {
            "TableName": TABLE,
            "IndexName": "GSI1",
            "KeyConditionExpression": "GSI1PK = :pk AND GSI1SK BETWEEN :low AND :high",
            "ExpressionAttributeValues": {
                ":pk": {"S": "NOTE"},
                ":low": {"S": "2026-11-13T18:30:00.000000Z"},
                ":high": {"S": "2026-11-14T18:30:00.000000Z"},
            },
        },
    )
    assert records.notes_written_between(NOW, NOW + timedelta(days=1)) == []


def test_an_item_s_use_stops_at_the_first_page_that_counts_one(
    stubbed: tuple[DynamoDbRecords, Stubber],
) -> None:
    records, stubber = stubbed
    first = next(status for status in LoadStatus if status in LIVE_STATUSES)
    stubber.add_response(
        "query",
        {"Count": 1, "ScannedCount": 1, "LastEvaluatedKey": keys.load_key(LoadId(1))},
        {
            "TableName": TABLE,
            "IndexName": "GSI1",
            "KeyConditionExpression": "GSI1PK = :pk",
            "FilterExpression": "#a = :v",
            "ExpressionAttributeNames": {"#a": "kiln"},
            "ExpressionAttributeValues": {":pk": {"S": keys.load_partition(first)}, ":v": {"S": "big-kiln"}},
            "Select": "COUNT",
        },
    )
    # The stubber has no second response: asking for the next page would fail.
    assert records.is_item_used(CatalogList.KILNS, ItemId("big-kiln"))


@pytest.mark.parametrize(
    ("which", "attribute"),
    [(CatalogList.CLAY_BODIES, "clay_bodies"), (CatalogList.GLAZE_TYPES, "glaze_types")],
)
def test_a_tag_s_use_is_counted_over_notes_that_aren_t_removed(
    stubbed: tuple[DynamoDbRecords, Stubber], which: CatalogList, attribute: str
) -> None:
    records, stubber = stubbed
    stubber.add_response(
        "query",
        {"Count": 1, "ScannedCount": 3},
        {
            "TableName": TABLE,
            "IndexName": "GSI1",
            "KeyConditionExpression": "GSI1PK = :pk",
            "FilterExpression": "contains(#a, :v)",
            "ExpressionAttributeNames": {"#a": attribute},
            "ExpressionAttributeValues": {":pk": {"S": "NOTE"}, ":v": {"S": "cinco-blanco"}},
            "Select": "COUNT",
        },
    )
    assert records.is_item_used(which, ItemId("cinco-blanco"))


@pytest.mark.parametrize(
    "call",
    [
        lambda r: r.load_events(LoadId(4)),
        lambda r: r.notes_for(LoadId(4)),
        lambda r: r.notes_written_between(NOW, NOW + timedelta(days=1)),
        lambda r: r.loads_dated_between({LoadStatus.FIRED}, date(2026, 11, 1), date(2026, 11, 2)),
        lambda r: r.is_item_used(CatalogList.CLAY_BODIES, ItemId("cinco-blanco")),
        lambda r: r.count_drop_offs_in({DropOffState.WAITING}),
    ],
)
def test_a_new_read_s_failure_is_records_unavailable_with_the_code_only(
    stubbed: tuple[DynamoDbRecords, Stubber], call: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    records, stubber = stubbed
    stubber.add_client_error("query", service_error_code="ThrottlingException", service_message=AWS_TEXT)
    with pytest.raises(RecordsUnavailable) as raised:
        call(records)
    assert raised.value.code == "ThrottlingException"
    assert AWS_TEXT not in str(raised.value)
    assert_nothing_holds(caplog.records, AWS_TEXT, TEST_EMAIL)


def test_a_note_s_text_is_never_logged_when_its_item_doesn_t_parse(
    stubbed: tuple[DynamoDbRecords, Stubber], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="asmbly_ceramics")
    records, stubber = stubbed
    broken = item_of(a_note(12, a_load(4)))
    broken["ruling"] = {"S": "maybe"}
    stubber.add_response("query", {"Items": [broken]})
    with pytest.raises(RecordsUnavailable, match="UnexpectedItem"):
        records.notes_for(LoadId(4))
    assert_nothing_holds(caplog.records, TEST_NOTE_TEXT)
