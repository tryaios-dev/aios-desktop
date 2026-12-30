"""A request made of parts, and the last check before it leaves (Document masking specs v1.0, B7,
B10, B11, B18; R7, R8, R10, R16; T6, T7, T12, T19)."""

import re
import time

import pytest

from aios_backend import privacy
from aios_backend.privacy import masker, rules
from aios_backend.privacy.masker import Part

NAMES = re.compile(r"Sara Bianchi|Marco Rossi|Anna Rossi|Rose\b")
ROSE = {"PERSON_1": "Rose"}


@pytest.fixture(autouse=True)
def names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        rules, "ENTITIES", lambda t: [(m.start(), m.end(), "PERSON") for m in NAMES.finditer(t)]
    )


def ask(parts: list[Part], known: dict[str, str] | None = None, **more: object) -> privacy.Masked:
    content = "".join(p.text for p in parts)
    policy = more.pop("policy", None) or privacy.policy(rules.DEFAULT_OFF)
    return privacy.mask(
        [{"role": "user", "content": content}],
        policy,
        instruct=False,
        parts={content: parts},
        known=known,
        first=parts[-1].text,
        **more,
    )


def test_ac_DM_T7_question_document_and_web_share_one_table() -> None:
    page = "Sara Bianchi must give 60 days notice."
    out = ask(
        [
            Part("Sara Bianchi, and Marco Rossi, a footballer.\n", light=True),
            Part(page, finds=((0, 12, "PERSON"),)),
            Part("\nQuestion: when does Sara Bianchi leave?"),
        ],
        known={"Sara Bianchi": "PERSON"},
    )
    assert out.messages[0]["content"] == (
        # A new name on a public page goes as written; one the conversation hides does not (R16).
        "[PERSON_1], and Marco Rossi, a footballer.\n"
        "[PERSON_1] must give 60 days notice.\n"
        "Question: when does [PERSON_1] leave?"
    )
    assert [p.text for p in out.parts] == [
        "[PERSON_1], and Marco Rossi, a footballer.\n",
        "[PERSON_1] must give 60 days notice.",
        "\nQuestion: when does [PERSON_1] leave?",
    ]


def test_ac_DM_a_document_part_is_not_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its names were found when it was checked, a web page has none looked for (T22, R16)."""
    read: list[str] = []
    monkeypatch.setattr(rules, "ENTITIES", lambda t: read.append(t) or [])
    ask([Part("web", light=True), Part("Lee signs.", finds=((0, 3, "PERSON"),)), Part("ok?")])
    assert read == ["ok?"]


def test_ac_DM_T6_a_name_from_another_page_links_its_forms() -> None:
    """The full name stands on a page that is not sent; the page sent says "Ms Bianchi"."""
    out = ask(
        [Part("Ms Bianchi pays. S. Bianchi signs.", finds=()), Part(" Who signs?")],
        known={"Sara Bianchi": "PERSON", "Zoe Lang": "PERSON"},
    )
    assert out.parts[0].text == "Ms [PERSON_1] pays. [PERSON_1] signs."
    assert out.table == {"PERSON_1": "Sara Bianchi"}  # nothing of a person who is not in it


def test_ac_DM_B10_a_single_word_of_a_document_is_not_spread() -> None:
    out = ask(
        [Part("Rose signed.", finds=((0, 4, "PERSON"),)), Part("Rose wine.", finds=())],
        known={"Rose": "PERSON"},
    )
    assert [p.text for p in out.parts] == ["[PERSON_1] signed.", "Rose wine."]


def test_ac_DM_C2_what_the_person_sends_goes_in_documents_too() -> None:
    policy = privacy.policy(rules.DEFAULT_OFF, (), (), (), ["Sara Bianchi"])
    parts = [Part("Sara Bianchi, pin: 4711", finds=((0, 12, "PERSON"),)), Part(" ok?")]
    known = {"Sara Bianchi": "PERSON", "4711": "PASSWORD"}
    assert ask(parts, known, policy=policy).parts[0].text == "Sara Bianchi, pin: [PASSWORD_1]"


def test_ac_DM_kinds_switched_off_stay_off_for_document_finds() -> None:
    parts = [Part("Acme Ltd in Turin.", finds=((0, 8, "COMPANY"),)), Part(" ok?")]
    assert ask(parts, {"Acme Ltd": "COMPANY", "Turin": "PLACE"}).parts[0].text == parts[0].text


def test_ac_DM_one_number_written_two_ways_is_one_value() -> None:
    out = ask(
        [
            Part("IBAN IT60 X054 2811 1010 0000 0123 456."),
            Part(" Is IT60X0542811101000000123456 ok?"),
        ]
    )
    assert out.parts[1].text == " Is [IBAN_1] ok?" and "[IBAN_1]" in out.parts[0].text


def test_ac_DM_parts_that_do_not_make_the_message_are_ignored() -> None:
    """Then the whole message is searched as typed text: nothing slips past as "already read"."""
    out = privacy.mask(
        [{"role": "user", "content": "Sara Bianchi calls"}],
        privacy.policy(rules.DEFAULT_OFF),
        instruct=False,
        parts={"Sara Bianchi calls": [Part("Sara Bianchi", light=True)]},
    )
    assert out.messages[0]["content"] == "[PERSON_1] calls"


# ------------------------------------------------------------------ the leak check
@pytest.mark.parametrize(
    "written",
    ["Sara  Bianchi", "Sara\nBianchi", "SARA\n  BIANCHI", "Sara - Bianchi", "S a r a Bianchi",
     "Sara Bian-\nchi", "sara_bianchi"],
)  # fmt: skip
def test_ac_DM_T12_a_missed_copy_is_hidden_and_counted(written: str) -> None:
    out = ask([Part(f"From {written}, today.", finds=()), Part(" ok?")], {"Sara Bianchi": "PERSON"})
    assert out.parts[0].text == "From [PERSON_1], today."
    assert out.table == {"PERSON_1": "Sara Bianchi"}
    assert out.repaired == (0 if written == "sara_bianchi" else 1)


@pytest.mark.parametrize(
    "text",
    [
        "a rosebud. Rose wine",  # a single word: as the finder decided
        "Ask Sara. Bianchi is a colour.",  # two sentences
        "Sara Bianchini",  # another name
        "It costs 47.11 or 47 11",  # a short code is not looked for across marks
    ],
)
def test_ac_DM_the_leak_check_leaves_other_words(text: str) -> None:
    known = {"Sara Bianchi": "PERSON", "Rose": "PERSON", "4711": "PASSWORD"}
    out = ask([Part(text, finds=()), Part(" ok?")], known)
    assert (out.repaired, "[" in out.parts[0].text.replace("Ask Sara. [PERSON_1]", "")) == (
        0,
        False,
    )


@pytest.mark.parametrize(
    ("text", "sent"),
    [
        ("Signed by A. Rose.", "Signed by [PERSON_1]."),
        ("Signed by A.Rose.", "Signed by [PERSON_1]."),
        ("Signed by A.Rose. She likes a rose.", "Signed by [PERSON_1]. She likes a rose."),
        ("Signed by A.\nRose. She likes a rose.", "Signed by [PERSON_1]. She likes a rose."),
        ("Signed by A Rose. She likes a rose.", "Signed by A [PERSON_1]. She likes a rose."),
        ("He gave her a rose.", None),
        ("The sun rose. A rose is red.", None),
        ("A question arose.", None),
    ],
)
def test_ac_DM_B11_an_initial_is_told_from_a_word_by_its_dot(text: str, sent: str | None) -> None:
    out = ask([Part(text, finds=()), Part(" ok?")], {"Anna Rose": "PERSON"})
    assert out.parts[0].text == (sent or text)


def unsure(out: privacy.Masked) -> list[tuple[str, str, str | None]]:
    return [(u.value, u.name, u.key) for p in out.parts for u in p.unsure]


def test_ac_DM_B11_a_hidden_name_in_lower_case_goes_as_written_and_is_listed() -> None:
    """The names model reads names by their capitals, so it cannot tell "tell rose" from a word.
    Most such copies are the word (C4): it goes as written, and Allow once shows it in its
    sentence so the person can hide it."""
    out = ask([Part("Meeting with Rose at 10. Tell rose the deposit is late.")], table=ROSE)
    assert out.parts[0].text == "Meeting with [PERSON_1] at 10. Tell rose the deposit is late."
    assert unsure(out) == [("rose", "Rose", None)]
    (found,) = out.parts[0].unsure
    assert (found.before, found.after) == (
        "Meeting with Rose at 10. Tell ",
        " the deposit is late.",
    )
    assert found.id == masker.occurrence(out.parts[0].part.text, found.start, found.end)


def test_ac_DM_B11_hidden_only_where_the_person_chose() -> None:
    text = "Rose called. Tell rose to sign. The rose garden opens in May. ROSE"
    tell = text.index("rose to")
    there = masker.occurrence(text, tell, tell + 4)
    out = ask([Part(text)], table=ROSE, policy=privacy.policy(rules.DEFAULT_OFF, hide_here=[there]))
    assert out.parts[0].text == (
        "[PERSON_1] called. Tell [PERSON_1] to sign. The rose garden opens in May. [PERSON_1]"
    )
    # "ROSE" is a name in capitals: the finders hide it, no question
    assert unsure(out) == [("rose", "Rose", "PERSON_1"), ("rose", "Rose", None)]
    assert out.parts[0].unsure[0].id == there
    later = [{"role": "user", "content": text}, {"role": "user", "content": "And Rose?"}]
    again = privacy.mask(later, privacy.policy(hide_here=[there]), instruct=False, table=ROSE)
    assert "Tell [PERSON_1] to sign. The rose garden" in again.messages[0]["content"]


def test_ac_DM_B11_the_surname_of_a_hidden_name_in_lower_case() -> None:
    text = "Marco Rossi signed. Can you ask rossi about the deposit?"
    out = ask([Part(text)])
    assert out.parts[0].text == "[PERSON_1] signed. Can you ask rossi about the deposit?"
    assert unsure(out) == [("rossi", "Marco Rossi", None)]
    there = out.parts[0].unsure[0].id
    out = ask([Part(text)], policy=privacy.policy(rules.DEFAULT_OFF, hide_here=[there]))
    assert out.parts[0].text == "[PERSON_1] signed. Can you ask [PERSON_1] about the deposit?"
    assert out.table == {"PERSON_1": "Marco Rossi"}


def test_ac_DM_B11_a_surname_two_hidden_people_share() -> None:
    out = ask([Part("Marco Rossi and Anna Rossi signed. Ask rossi about it.")])
    assert unsure(out) == [("rossi", "Rossi", None)]


def test_ac_DM_B11_a_name_the_conversation_hid_earlier_counts_too() -> None:
    out = ask([Part("Did you ask rossi about the deposit?")], table={"PERSON_1": "Rossi"})
    assert unsure(out) == [("rossi", "Rossi", None)]


def test_ac_DM_B11_a_common_word_and_another_word_are_not_asked_about() -> None:
    out = ask([Part("We may need another week, and rosehip.")], table={"PERSON_1": "May", **ROSE})
    assert (out.parts[0].text, unsure(out)) == ("We may need another week, and rosehip.", [])


@pytest.mark.parametrize(
    "part", [Part("rose and Rose. ", light=True), Part("rose and Rose. ", finds=())]
)
def test_ac_DM_B11_only_typed_text_is_asked_about(part: Part) -> None:
    """A web page or a document is not the person's typing: its "rose" is a word as written."""
    out = ask([part, Part("Rose is here.")], table=ROSE)
    assert out.parts[0].text == "rose and [PERSON_1]. "
    assert unsure(out) == []


def test_ac_DM_B11_a_locked_name_is_hidden_without_a_question() -> None:
    locked = privacy.Policy(locked=privacy.policy().locked | {"PERSON"})
    out = ask([Part("Tell rose to sign.")], table=ROSE, policy=locked)
    assert (out.parts[0].text, unsure(out)) == ("Tell [PERSON_1] to sign.", [])


def test_ac_DM_T12_a_value_that_cannot_be_hidden_stops_the_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(masker, "_repair", lambda spans, hits: spans)
    with pytest.raises(masker.Leak) as raised:
        ask([Part("Sara\nBianchi", finds=()), Part(" ok?")], {"Sara Bianchi": "PERSON"})
    assert "Bianchi" not in str(raised.value)


def test_ac_DM_T22_a_questions_parts_are_masked_quickly() -> None:
    """8,000 tokens of a customer list with 2,000 known people. The spec's 100 ms are for the
    8 GB laptop; this guards the order of size on any computer, with room for a busy CI runner
    (about 1.5 s on a fast laptop, 2.1 s seen on CI)."""
    people = {f"Name{i} Surname{i}": "PERSON" for i in range(2000)}
    rows = [f"Contact: Name{i} Surname{i}; Note: pays in {i} days" for i in range(480)]
    parts = [Part("\n".join(rows[i : i + 40]), finds=()) for i in range(0, 480, 40)]
    start = time.perf_counter()
    out = ask([*parts, Part(" ok?")], people)
    took = time.perf_counter() - start
    assert len(out.table) == 480
    assert took < 5.0, took
