import json
from collections.abc import Callable

import pytest

from kirani_server.pantry import Change
from kirani_server.parsing import (
    BadReplyError,
    CouldNotParseError,
    Question,
    apply_edits,
    build_fix_prompt,
    build_prompt,
    check_fix_reply,
    check_reply,
    parse_fix,
    parse_message,
)


def reply(intent: str, changes: list | None = None, question: dict | None = None) -> str:
    return json.dumps({"intent": intent, "changes": changes or [], "question": question})


def fake_model(*replies: str) -> tuple[Callable[[str, dict], str], list[str]]:
    """Stands in for Ollama: hands out the saved replies in order and records each prompt."""
    prompts: list[str] = []
    queue = list(replies)

    def ask(prompt: str, schema: dict) -> str:
        prompts.append(prompt)
        return queue.pop(0)

    return ask, prompts


def test_update_becomes_changes() -> None:
    parsed = check_reply(
        reply("update", [{"item": "Milk", "state": "out"}, {"item": "eggs", "state": "low"}])
    )

    assert parsed.intent == "update"
    assert parsed.changes == [Change("milk", "out"), Change("eggs", "low")]
    assert parsed.question is None


def test_question_never_carries_changes() -> None:
    parsed = check_reply(
        reply("question", [{"item": "rice", "state": "out"}], {"kind": "have", "item": " Rice "})
    )

    assert parsed.changes == []
    assert parsed.question == Question("have", "rice")


def test_unknown_intent_is_fine() -> None:
    parsed = check_reply(reply("unknown"))

    assert parsed.intent == "unknown"
    assert parsed.changes == [] and parsed.question is None


@pytest.mark.parametrize(
    "raw",
    [
        "not json at all",
        reply("update", [{"item": "milk", "state": "gone"}]),  # state not have/low/out
        reply("update", [{"item": "  ", "state": "out"}]),  # empty item name
        reply("update", []),  # update with nothing to change
        reply("question", [], {"kind": "have", "item": ""}),  # question about nothing
        reply("question", [], None),  # question missing
        reply("question", [], {"kind": "cheapest", "item": ""}),  # cheapest of nothing
        reply("order pizza"),  # intent not allowed
    ],
)
def test_bad_replies_are_rejected(raw: str) -> None:
    with pytest.raises(BadReplyError):
        check_reply(raw)


def test_same_item_twice_keeps_the_last() -> None:
    parsed = check_reply(
        reply("update", [{"item": "milk", "state": "low"}, {"item": "MILK", "state": "out"}])
    )

    assert parsed.changes == [Change("milk", "out")]


def test_prompt_lists_known_items_and_the_message() -> None:
    prompt = build_prompt("out of milk", ["milk", "basmati rice"])

    assert "milk, basmati rice" in prompt
    assert prompt.rstrip().endswith("out of milk")


def test_parse_retries_once_after_a_bad_reply() -> None:
    ask, prompts = fake_model("garbage", reply("update", [{"item": "milk", "state": "out"}]))

    parsed = parse_message("out of milk", [], ask)

    assert parsed.changes == [Change("milk", "out")]
    assert len(prompts) == 2


def test_parse_gives_up_after_two_bad_replies() -> None:
    ask, prompts = fake_model("garbage", "more garbage")

    with pytest.raises(CouldNotParseError):
        parse_message("out of milk", [], ask)
    assert len(prompts) == 2


def edits(*items: dict) -> str:
    return json.dumps({"edits": list(items)})


DRAFT = [Change("besan", "have"), Change("sooji", "have")]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            edits({"action": "set", "item": "Sooji", "state": "low"}),
            [Change("besan", "have"), Change("sooji", "low")],
        ),
        (
            edits({"action": "set", "item": "ghee"}),
            [*DRAFT, Change("ghee", "have")],
        ),  # added, "have" by default
        (edits({"action": "remove", "item": "besan"}), [Change("sooji", "have")]),
        (
            edits({"action": "rename", "item": "besan", "new_name": "Poha"}),
            [Change("poha", "have"), Change("sooji", "have")],
        ),
        (edits({"action": "remove", "item": "bread"}), DRAFT),  # not in the draft: nothing to remove
        (edits(), DRAFT),  # nothing to change
        (edits({"action": "remove", "item": "besan"}, {"action": "remove", "item": "sooji"}), []),
    ],
)
def test_fix_edits_are_applied_by_python(raw: str, expected: list[Change]) -> None:
    assert apply_edits(DRAFT, check_fix_reply(raw)) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "nope",
        json.dumps({"changes": []}),  # wrong shape
        edits({"action": "explode", "item": "besan"}),  # unknown action
        edits({"action": "set", "item": "besan", "state": "gone"}),  # bad state
        edits({"action": "set", "item": "low", "state": "low"}),  # a state word is not an item
        edits({"action": "rename", "item": "besan"}),  # rename without a new name
    ],
)
def test_bad_fix_replies_are_rejected(raw: str) -> None:
    with pytest.raises(BadReplyError):
        apply_edits(DRAFT, check_fix_reply(raw))


@pytest.mark.parametrize(
    "raw",
    [
        edits(
            {"action": "rename", "item": "bread", "new_name": "poha"}
        ),  # renaming something not in the draft
        edits({"action": "set", "item": "besan"}),  # existing item, no state
    ],
)
def test_edits_that_dont_fit_the_draft_are_rejected(raw: str) -> None:
    with pytest.raises(BadReplyError):
        apply_edits(DRAFT, check_fix_reply(raw))


def test_state_words_are_not_item_names_in_updates_either() -> None:
    with pytest.raises(BadReplyError):
        check_reply(reply("update", [{"item": "out", "state": "out"}]))


def test_fix_prompt_shows_the_draft_and_the_correction() -> None:
    prompt = build_fix_prompt("make sooji low", DRAFT, ["besan"])

    assert "- besan: have\n- sooji: have" in prompt
    assert 'Correction: "make sooji low"' in prompt


def test_parse_fix_applies_the_edits() -> None:
    ask, _ = fake_model(edits({"action": "rename", "item": "besan", "new_name": "poha"}))

    assert parse_fix("it's poha not besan", DRAFT, [], ask) == [
        Change("poha", "have"),
        Change("sooji", "have"),
    ]


def test_retry_tells_the_model_what_was_wrong() -> None:
    ask, prompts = fake_model(
        edits({"action": "set", "item": "low", "state": "low"}),
        edits({"action": "set", "item": "sooji", "state": "low"}),
    )

    assert parse_fix("only low", DRAFT, [], ask) == [Change("besan", "have"), Change("sooji", "low")]
    assert prompts[0] in prompts[1]
    assert "Your previous reply was rejected" in prompts[1] and "low" in prompts[1].split("rejected")[1]


def test_parse_fix_gives_up_after_two_bad_replies() -> None:
    ask, _ = fake_model("garbage", "garbage")

    with pytest.raises(CouldNotParseError):
        parse_fix("make sooji low", DRAFT, [], ask)


@pytest.mark.parametrize("word", ["false", "True", "null", "none"])
def test_json_words_are_not_item_names(word: str) -> None:
    # The model once named an item "false" (receipt matching, 2026-12-07).
    with pytest.raises(BadReplyError):
        check_reply(reply("update", [{"item": word, "state": "have"}]))


@pytest.mark.parametrize("kind", ["list_all", "list_low", "list_out"])
def test_a_list_question_needs_no_item(kind: str) -> None:
    """ADR 0029: "what do we have?" is about the whole pantry; any item the model adds is dropped."""
    parsed = check_reply(reply("question", [], {"kind": kind, "item": "pantry contents"}))

    assert parsed.question == Question(kind, "")
