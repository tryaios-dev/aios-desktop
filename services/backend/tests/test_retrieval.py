"""Long documents for the local model (aios_backend.retrieval): only the parts that answer the
question, by page, as many as fit; nothing is trained, nothing leaves the computer."""

from aios_backend import retrieval

FILLER = "planning budget review market team project quarter results growth customer "


def page_text(pages: int, extra: dict[int, str] | None = None, words: int = 300) -> str:
    out = []
    for n in range(1, pages + 1):
        body = (FILLER * (words // 10)).strip()
        if extra and n in extra:
            body += " " + extra[n]
        out.append(f"{retrieval.page_mark(n)}\n{body}")
    return "\n\n".join(out)


def test_marked_pages_keep_their_numbers() -> None:
    parts = retrieval.split(0, page_text(3))
    assert [p.page for p in parts] == [1, 2, 3]
    assert retrieval.count_pages(page_text(7)) == 7


def test_text_without_pages_is_counted_at_500_words_a_page() -> None:
    text = " ".join(["word"] * 1_200)
    assert retrieval.count_pages(text) == 3
    assert {p.page for p in retrieval.split(0, text)} == {1, 2, 3}
    # a PDF read before pages were marked: cut into the pages it says it has
    assert {p.page for p in retrieval.split(0, text, pages=4)} == {1, 2, 3, 4}


def test_a_long_page_is_split_into_parts() -> None:
    parts = retrieval.split(0, page_text(1, words=1_500))
    assert len(parts) == 5 and all(p.page == 1 for p in parts)  # 1,500 words in 300-word parts


def test_the_words_of_the_question_find_the_page() -> None:
    parts = retrieval.split(0, page_text(40, {27: "The warehouse lease ends in October."}))
    best = retrieval.rank(parts, "When does the warehouse lease end?")[0]
    assert best.page == 27


def test_a_page_the_question_names_comes_first() -> None:
    parts = retrieval.split(0, page_text(40))
    assert retrieval.rank(parts, "What is written on page 20?")[0].page == 20
    assert retrieval.rank(parts, "What does the last page say?")[0].page == 40
    assert retrieval.rank(parts, "Read me the first page")[0].page == 1


def test_with_no_words_in_common_the_whole_document_is_covered() -> None:
    parts = retrieval.split(0, page_text(9))
    first = [p.page for p in retrieval.rank(parts, "Summarise this")[:3]]
    assert first == [1, 9, 5]  # the start, the end and the middle, not only the beginning


def test_documents_that_fit_are_given_whole() -> None:
    chosen = retrieval.select([("a.txt", "Short note.", None)], "anything", 10_000)
    assert chosen == [("a.txt", "Short note.")]


def test_a_long_document_gives_the_parts_that_answer_in_page_order() -> None:
    text = page_text(40, {3: "Kickoff is in Lahore.", 40: "The secret code is BLUE-MANGO-4721."})
    chosen = retrieval.select([("big.pdf", text, 40)], "secret code on the last page", 4_000)
    ((name, body),) = chosen
    assert name == "big.pdf" and len(body) <= 4_500
    assert "[Page 40]" in body and "BLUE-MANGO-4721" in body
    assert "40-page document" in body  # the model is told it sees only parts
    pages = [int(n) for n in retrieval.PAGE_MARK.findall(body)]
    assert pages == sorted(pages)  # in the document's order


def test_a_page_named_for_one_document_leaves_room_for_the_others() -> None:
    """ "the last page of report.pdf" is that document's last page, not every document's, and a
    named page sends only its best part, so answers from the other documents still fit."""
    handbook = page_text(50, {1: "The handbook owner is Sara Malik."}, words=600)
    report = page_text(40, {40: "The secret code is BLUE-MANGO-4721."}, words=600)
    stock = "Blue valve X9, Quetta, 777"
    docs = [("stock.xlsx", stock, None), ("handbook.pdf", handbook, 50), ("report.pdf", report, 40)]
    question = (
        "Which warehouse has the Blue valve X9, who is the owner of the handbook, "
        "and what is the secret code on the last page of report.pdf?"
    )
    text = " ".join(body for _, body in retrieval.select(docs, question, 5_800))
    assert "Quetta" in text and "Sara Malik" in text and "BLUE-MANGO-4721" in text


def test_forms_of_a_word_find_the_same_page() -> None:
    """ "who owns" finds a page that says "owner"; plurals and -ing forms match too."""
    text = page_text(30, {12: "The handbook owner is Sara Malik.", 21: "Visitors use the parking."})
    parts = retrieval.split(0, text)
    assert retrieval.rank(parts, "Who owns the handbook?")[0].page == 12
    assert retrieval.rank(parts, "Where does a visitor park?")[0].page == 21


def test_every_chosen_document_is_seen() -> None:
    """With several documents and a general question, each one sends at least its best part."""
    big = page_text(40, words=600)
    slides = page_text(20, {17: "Launch date: the new mobile app launches on 15 March."}, words=40)
    stock = "Part 001, Karachi, 12\n" * 200
    docs = [("stock.xlsx", stock, None), ("roadmap.pptx", slides, 20), ("report.pdf", big, 40)]
    chosen = dict(retrieval.select(docs, "what is the content inside these documents", 5_800))
    assert set(chosen) == {"stock.xlsx", "roadmap.pptx", "report.pdf"}
