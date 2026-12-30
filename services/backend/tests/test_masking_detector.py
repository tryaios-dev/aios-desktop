"""Detector fixes shared by typed, spoken and document text (Document masking specs v1.0, section
07, "Fixes to the detector"; Voice masking specs v1.0, B6 and B8, with the voice test script).

* Full sentences (voice B6): a full stop after a phone number, "is" after date of birth, account
  or passport, dates such as the 5th of March, the Italian forms.
* Passwords in settings files, and to the end of the sentence after "password is" (voice B8).
* Company names with a legal form (Rossi Industriale S.p.A.).
* Linked names (B9): every form of a known name gets its placeholder; two people who share a
  surname stay apart (C3); a first name or initials alone are left as written (C4, C5).
* Single words are not spread (B10): a one-word find of the entity model is hidden where it stands.
"""

import json
from collections.abc import Callable, Iterable

import pytest

from aios_backend import privacy
from aios_backend.privacy import entities
from aios_backend.privacy import rules as rules_module


def _content(
    text: str, rules: privacy.Policy | None = None, table: dict[str, str] | None = None
) -> str:
    masked = privacy.mask([{"role": "user", "content": text}], rules, instruct=False, table=table)
    return masked.messages[-1]["content"]


def _model(*names: tuple[str, str]) -> Callable[[str], Iterable[tuple[int, int, str]]]:
    """A stand-in entity model that finds only the first copy of each name, as written."""

    def finder(text: str) -> Iterable[tuple[int, int, str]]:
        for value, kind in names:
            at = text.find(value)
            if at >= 0:
                yield at, at + len(value), kind

    return finder


@pytest.fixture
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules_module, "ENTITIES", _model())


# --------------------------------------------------------------- phones and dates (voice test)
@pytest.mark.parametrize(
    ("text", "phone"),
    [
        ("Call me on 07700 900461.", "07700 900461"),
        ("My mobile is +44 7700 900318.", "+44 7700 900318"),
        ("The hotel's number is (212) 555-0147.", "(212) 555-0147"),
        ("Chiamami al 347 128 4569.", "347 128 4569"),
        ("Il mio cellulare è +39 335 821 0476.", "+39 335 821 0476"),
        ("Il numero dell’hotel è 02 4855 1920.", "02 4855 1920"),
        ("tel. 02 4855 1920.", "02 4855 1920"),
    ],
)
def test_ac_dm_t3_a_phone_number_ending_a_sentence(no_model: None, text: str, phone: str) -> None:
    out = _content(text)
    assert phone not in out and "[PHONE_1]." in out


@pytest.mark.parametrize(
    ("text", "date"),
    [
        ("My date of birth is the 12th of July 1985.", "12th of July 1985"),
        ("She was born on the 3rd of May 1990.", "3rd of May 1990"),
        ("La mia data di nascita è il 14 marzo 1984.", "14 marzo 1984"),
        ("È nata il 2 giugno 1991.", "2 giugno 1991"),
        ("nata il 14/03/1984", "14/03/1984"),
        ("Nato il 01.02.1979 a Roma", "01.02.1979"),
        ("He was born on the 5th of March, in Leeds.", "5th of March"),
    ],
)
def test_ac_dm_t3_a_date_of_birth_as_people_say_it(no_model: None, text: str, date: str) -> None:
    out = _content(text)
    assert date not in out and "[DATE_OF_BIRTH_1]" in out


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("My passport number is 532187649.", "532187649"),
        ("His driving licence number is HARLO804125JA9XY.", "HARLO804125JA9XY"),
        ("Il mio numero di passaporto è YA4827153.", "YA4827153"),
    ],
)
def test_ac_dm_t3_an_id_number_after_is(no_model: None, text: str, number: str) -> None:
    out = _content(text)
    assert number not in out and "[ID_NUMBER_1]" in out


@pytest.mark.parametrize(
    "text", ["My account number is 12345678.", "Il numero di conto è 12345678."]
)
def test_voice_b6_an_account_number_after_is(no_model: None, text: str) -> None:
    out = _content(text)
    assert "12345678" not in out and "[BANK_ACCOUNT_1]." in out


@pytest.mark.parametrize(
    "text",
    [
        "The offsite is from the 9th to the 11th of March, for 12 people.",
        "Card fees went up in 2023, 2024 and 2025.",
        "The invoice total is 4,250 euros, due in 30 days.",
        "Book the room for 3 nights, from the 2nd to the 5th of April.",
        "The meeting moved from 10:30 to 2:15.",
        "The train leaves at 7:42 from platform 9.",
        "Room 214 is on the 2nd floor, next to room 216.",
        "Il ritiro aziendale è dal 9 all’11 marzo, per 12 persone.",
        "Il totale della fattura è 4.250 euro, da pagare entro 30 giorni.",
        "La riunione è stata spostata dalle 10:30 alle 14:15.",
        "Our passport office is closed.",
        "He was born 12 years after the war.",
    ],
)
def test_ac_dm_t5_ordinary_numbers_and_dates_are_kept(no_model: None, text: str) -> None:
    assert _content(text) == text


# ------------------------------------------------------------------------ passwords and keys
@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("DB_PASSWORD=Xq7rT2mpL9", "Xq7rT2mpL9"),
        ("smtp_password: hunter22x", "hunter22x"),
        ("admin_pin: 4821", "4821"),
        ("MAIL-PWD = s3cr3tpw", "s3cr3tpw"),
        ("backup_passphrase: 'blue fox 99'", "blue fox 99"),
    ],
)
def test_ac_dm_t2_passwords_in_settings_files(no_model: None, text: str, secret: str) -> None:
    out = _content(text)
    assert secret not in out and "[PASSWORD_1]" in out


@pytest.mark.parametrize(
    ("text", "secret", "after"),
    [
        ("The Wi-Fi password is Harbour 7 Lantern.", "Harbour 7 Lantern", "."),
        ("La password del wifi è Gabbiano 58 Rosso.", "Gabbiano 58 Rosso", "."),
        (
            "my password is hunter22 and then admin\nNext line",
            "hunter22 and then admin",
            "\nNext line",
        ),
        ("The PIN is 4821. Thanks", "4821", ". Thanks"),
        ("my password is Summer2026! Thanks", "Summer2026!", " Thanks"),
    ],
)
def test_voice_b8_a_password_is_hidden_to_the_end_of_its_sentence(
    no_model: None, text: str, secret: str, after: str
) -> None:
    out = _content(text)
    for word in secret.split():
        assert word not in out
    assert out.endswith("[PASSWORD_1]" + after)


def test_voice_b8_a_password_stops_at_twelve_words(no_model: None) -> None:
    words = " ".join(f"wd{i:02}" for i in range(1, 16))
    out = _content(f"the password is {words}")
    assert out == "the password is [PASSWORD_1] wd13 wd14 wd15"


@pytest.mark.parametrize(
    "text",
    ["My password is not working.", "my password is wrong", "La password è scaduta."],
)
def test_voice_t5_ordinary_words_after_password_is_stay(no_model: None, text: str) -> None:
    assert _content(text) == text


def test_voice_b8_a_stop_word_ends_the_password(no_model: None) -> None:
    out = _content("the password is Tr0ub4dor but not working")
    assert out == "the password is [PASSWORD_1] not working"


# ------------------------------------------------------------------- companies with a legal form
def test_ac_dm_t6_a_company_with_a_legal_form_has_one_placeholder(no_model: None) -> None:
    out = _content(
        "Rossi Industriale S.p.A. and Rossi Industriale signed with Kjærgaard & Søn A/S."
    )
    assert out == "[COMPANY_1] and [COMPANY_1] signed with [COMPANY_2]."


def test_a_legal_form_needs_a_name_before_it(no_model: None) -> None:
    text = "The AG and the board met. Ltd liability applies."
    assert _content(text) == text


def test_the_code_filter_keeps_a_company_with_a_legal_form() -> None:
    assert entities._keep("Rossi Industriale S.p.A.", "COMPANY")
    assert entities._keep("Kjærgaard & Søn A/S", "COMPANY")
    assert not entities._keep("user.name", "PERSON")


def test_company_names_stay_switched_off_by_default(no_model: None) -> None:
    text = "Rossi Industriale S.p.A. signed."
    assert _content(text, privacy.policy(off=rules_module.DEFAULT_OFF)) == text


# ------------------------------------------------------------------------ linked names (B9)
def test_ac_dm_t6_every_form_of_a_name_gets_its_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Section 04, "One person, one placeholder": the model finds the full name once."""
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Sara Bianchi", "PERSON")))
    text = (
        "Sara Bianchi signed. Ms Bianchi must give 60 days notice.\n"
        "SARA BIANCHI\nBianchi Sara, S. Bianchi, Bianchi, Sara, sara_bianchi"
    )
    masked = privacy.mask([{"role": "user", "content": text}], instruct=False)
    assert masked.messages[-1]["content"] == (
        "[PERSON_1] signed. Ms [PERSON_1] must give 60 days notice.\n"
        "[PERSON_1]\n[PERSON_1], [PERSON_1], [PERSON_1], [PERSON_1]"
    )
    assert masked.table == {"PERSON_1": "Sara Bianchi"}
    assert masked.restore("[PERSON_1] must give 60 days notice.") == (
        "Sara Bianchi must give 60 days notice."
    )


def test_ac_dm_c3_two_people_who_share_a_surname_stay_apart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rules_module, "ENTITIES", _model(("Sara Bianchi", "PERSON"), ("Marco Bianchi", "PERSON"))
    )
    out = _content("Sara Bianchi and Marco Bianchi met. Bianchi called M. Bianchi and S. Bianchi.")
    assert out == ("[PERSON_1] and [PERSON_2] met. [PERSON_3] called [PERSON_2] and [PERSON_1].")


def test_ac_dm_c4_c5_a_first_name_or_initials_alone_are_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Bill Turner", "PERSON")))
    out = _content("Bill Turner sent the bill. Bill paid it, BT signed.")
    assert out == "[PERSON_1] sent the bill. Bill paid it, BT signed."


def test_ac_dm_c4_a_capitalised_surname_is_hidden_even_where_the_text_writes_the_word(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Capitalised, Rose is the person, whatever else the text writes in lower case; "a rose"
    goes as written (on purpose, not C4 as written: ADR 0023)."""
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Anna Rose", "PERSON")))
    out = _content("Anna Rose planted a rose. Ms Rose waters it. Rose, Anna signed.")
    assert out == "[PERSON_1] planted a rose. Ms [PERSON_1] waters it. [PERSON_1] signed."


def test_a_single_word_name_is_linked_only_as_written_capitalised_or_in_capitals(
    no_model: None,
) -> None:
    out = _content("Ms Rose waters the ROSE beds; rose", table={"PERSON_1": "Rose"})
    assert out == "Ms [PERSON_1] waters the [PERSON_1] beds; rose"


@pytest.mark.parametrize(
    ("found", "text"),
    [
        # Cells of a sheet read across a line break, a heading read with the name, a job title.
        ("Notes\nCustomer", "Notes\nCustomer: Bellini. Customer: Rossi. Customer: Vogel."),
        ("AHMED KHAN Senior Data", "AHMED KHAN Senior Data Engineer. Head of Data, Data team."),
    ],
)
def test_a_find_that_does_not_look_like_a_name_spreads_no_forms(
    monkeypatch: pytest.MonkeyPatch, found: str, text: str
) -> None:
    monkeypatch.setattr(rules_module, "ENTITIES", _model((found, "PERSON")))
    out = _content(text)
    assert out.count("[PERSON_") == 1 and out.startswith(text[: text.index(found)] + "[PERSON_1]")


def test_a_job_title_read_as_a_name_is_hidden_like_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """It has a name's shape, so its last word is hidden where capitalised: too much, never too
    little."""
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Finance Manager", "PERSON")))
    out = _content("Fatima, Finance Manager. Ask the Manager. A manager signs.")
    assert out == "Fatima, [PERSON_1]. Ask the [PERSON_1]. A manager signs."


def test_ac_dm_c1_a_name_the_conversation_hides_links_its_forms(no_model: None) -> None:
    out = _content("Please email Ms Bianchi and BIANCHI SARA.", table={"PERSON_1": "Sara Bianchi"})
    assert out == "Please email Ms [PERSON_1] and [PERSON_1]."


def test_ac_dm_c2_a_name_the_person_sends_goes_in_every_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Sara Bianchi", "PERSON")))
    text = "Sara Bianchi signed. Ms Bianchi pays."
    assert _content(text, privacy.policy(send=["Sara Bianchi"])) == text


def test_a_particle_belongs_to_the_surname(monkeypatch: pytest.MonkeyPatch) -> None:
    """Maria De Luca: the surname is De Luca, so Luca alone (a first name) is not hers."""
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Maria De Luca", "PERSON")))
    out = _content("Maria De Luca met Luca. Ms De Luca paid.")
    assert out == "[PERSON_1] met Luca. Ms [PERSON_1] paid."


# --------------------------------------------------------------- single words not spread (B10)
def test_ac_dm_t5_a_single_word_the_model_found_is_hidden_only_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Company", "COMPANY")))
    masked = privacy.mask(
        [
            {"role": "user", "content": "The Company agrees. The Company pays."},
            {"role": "user", "content": "The Company is late."},
        ],
        instruct=False,
    )
    assert [m["content"] for m in masked.messages] == [
        "The [COMPANY_1] agrees. The Company pays.",
        "The [COMPANY_1] is late.",
    ]


def test_a_name_of_two_words_the_model_found_once_is_spread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rules_module, "ENTITIES", _model(("Tom Reed", "PERSON")))
    out = _content("Tom Reed wrote. Ask Tom Reed again.")
    assert out == "[PERSON_1] wrote. Ask [PERSON_1] again."


def test_the_real_model_with_the_specs_example() -> None:
    """Page 1 of the specs, with spaCy's model on this computer."""
    masked = privacy.mask(
        [
            {
                "role": "user",
                "content": "Sara Bianchi (IBAN IT60X0542811101000000123456) must "
                "give 60 days notice. SARA BIANCHI, Ms Bianchi.",
            }
        ],
        instruct=False,
    )
    out = json.dumps(masked.messages)
    assert "Bianchi" not in out and "BIANCHI" not in out and "IT60" not in out


def test_one_name_in_any_case_has_one_placeholder_but_passwords_keep_their_case(
    no_model: None,
) -> None:
    masked = privacy.mask(
        [
            {
                "role": "user",
                "content": "Mail X@Example.com and x@example.com. "
                "password: Hunter22x then password: hunter22x",
            }
        ],
        instruct=False,
    )
    assert masked.messages[-1]["content"] == (
        "Mail [EMAIL_1] and [EMAIL_1]. password: [PASSWORD_1] then password: [PASSWORD_2]"
    )
    assert masked.table["PASSWORD_1"] == "Hunter22x" and masked.table["PASSWORD_2"] == "hunter22x"


def test_ac_dm_t6_a_surname_the_model_also_found_alone_is_linked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model finds the full name, and the surname alone further on, but not "Ms Bianchi"."""
    text = "Sara Bianchi is hired. Ms Bianchi starts Monday. Bianchi reports to L. Ferraris."

    def finder(t: str) -> Iterable[tuple[int, int, str]]:
        for value in ("Sara Bianchi", "Bianchi reports", "Luca Ferraris", "L. Ferraris"):
            if (at := t.find(value)) >= 0:
                yield at, at + len(value.split(" reports")[0]), "PERSON"

    monkeypatch.setattr(rules_module, "ENTITIES", finder)
    out = _content(text + " Luca Ferraris approves.")
    assert out == (
        "[PERSON_1] is hired. Ms [PERSON_1] starts Monday. [PERSON_1] reports to [PERSON_2]. "
        "[PERSON_2] approves."
    )


def test_voice_r6_a_value_the_conversation_hides_keeps_its_placeholder(no_model: None) -> None:
    table = {"PERSON_1": "Bianchi", "PERSON_2": "Sara Bianchi"}
    assert _content("Sara Bianchi and Ms Bianchi", table=table) == "[PERSON_2] and Ms [PERSON_1]"


def test_a_title_and_a_surname_the_model_found_are_one_person(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rules_module, "ENTITIES", _model(("Paolo Greco", "PERSON"), ("Mr Greco", "PERSON"))
    )
    assert _content("Paolo Greco wrote. Mr Greco signed.") == "[PERSON_1] wrote. [PERSON_1] signed."


def test_bin_and_ibn_belong_to_the_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        rules_module, "ENTITIES", _model(("Khalid bin Saeed Al-Mansouri", "PERSON"))
    )
    out = _content("Khalid bin Saeed Al-Mansouri signed. Mr Al-Mansouri pays.")
    assert out == "[PERSON_1] signed. Mr [PERSON_1] pays."
