"""The test library of the whole-library spec (section 06), built before the code is measured.

At least 400 files in English, Italian and German, covering every kind of file AIOS reads (PDF,
Word, RTF, Excel, CSV, PowerPoint, text, Markdown, web pages), with copies, versions and a few
files it cannot read; and 150 questions with expected answers: the four kinds, questions that
need no documents, and questions the library cannot answer.

Everything is made up and made the same way every time (no randomness), so the measures can be
compared between runs. Names are invented words, so a question names one supplier only.
"""

import os
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

# --------------------------------------------------------------------- invented names
_A = ["ar", "bel", "cor", "dan", "el", "fen", "gal", "hor", "ix", "jor", "kal", "lum"]
_B = ["vento", "dris", "maro", "tekk", "quin", "sora", "brax", "lune", "pell", "zuna"]
SUPPLIERS = [f"{a.capitalize()}{b}" for a in _A for b in _B][:90]  # Arvento, Ardris, ...

LANGS = ("en", "it", "de")


def _lang(i: int) -> str:
    return "en" if i % 5 in (0, 1, 2) else "it" if i % 5 == 3 else "de"


@dataclass(frozen=True)
class Question:
    text: str
    kind: str  # find | answer | summarise | across | none | unanswerable | everyday
    docs: tuple[str, ...] = ()  # file names that should be found (any of them, for answers)
    fact: str = ""  # words a passage holding the answer contains
    lang: str = "en"
    latest: str = ""  # the file a "latest" question must put first


@dataclass
class Library:
    root: Path
    folders: dict[str, list[str]] = field(default_factory=dict)
    questions: list[Question] = field(default_factory=list)
    readable: int = 0
    unreadable: int = 0

    @property
    def files(self) -> int:
        return sum(len(v) for v in self.folders.values())


# --------------------------------------------------------------------- file writers
def _pdf(path: Path, lines: list[str]) -> None:
    """A one-page PDF with real text lines (no extra tools needed)."""

    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    body = "BT /F1 11 Tf 50 760 Td 14 TL " + " ".join(f"({esc(t)}) Tj T*" for t in lines) + " ET"
    content = body.encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    path.write_bytes(bytes(out))


def _docx(path: Path, lines: list[str], modified: datetime | None = None) -> None:
    import docx

    document = docx.Document()
    for line in lines:
        document.add_paragraph(line)
    if modified is not None:
        document.core_properties.modified = modified.replace(tzinfo=None)
        document.core_properties.created = modified.replace(tzinfo=None)
    document.save(str(path))


def _xlsx(path: Path, rows: list[list[str]]) -> None:
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    book.save(str(path))


def _pptx(path: Path, slides: list[str]) -> None:
    import pptx

    deck = pptx.Presentation()
    for text in slides:
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = text
    deck.save(str(path))


def _rtf(path: Path, lines: list[str]) -> None:
    body = "\\par ".join(lines)
    path.write_text("{\\rtf1\\ansi " + body + "}", "utf-8")


def _html(path: Path, title: str, lines: list[str]) -> None:
    paras = "".join(f"<p>{line}</p>" for line in lines)
    path.write_text(
        f"<html><head><title>{title}</title></head><body>{paras}</body></html>", "utf-8"
    )


def _date(path: Path, when: datetime) -> None:
    os.utime(path, (when.timestamp(), when.timestamp()))


def _day(n: int) -> datetime:
    """A date in 2025, the n-th fortnight."""
    month = 1 + (n // 2) % 12
    return datetime(2025, month, 3 + 12 * (n % 2), 10, 0, tzinfo=UTC)


# --------------------------------------------------------------------- contents
def _contract(i: int, s: str) -> tuple[str, list[str], str]:
    notice = 30 + 15 * (i % 7)
    price = 900 + 37 * i
    lang = _lang(i)
    if lang == "en":
        return (
            f"Supply contract {s}",
            [
                f"Supply contract between Northwind Logistics and {s}.",
                "This agreement starts on 1 March 2025 and runs for three years.",
                f"Either party may end it with a notice period of {notice} days, in writing.",
                f"The monthly price is {price} euros, paid within 30 days of the invoice.",
                f"Deliveries from {s} arrive every Tuesday at the north warehouse.",
            ],
            f"{notice} days",
        )
    if lang == "it":
        return (
            f"Contratto di fornitura {s}",
            [
                f"Contratto di fornitura tra Northwind Logistics e {s}.",
                "Il contratto decorre dal 1 marzo 2025 e dura tre anni.",
                f"Ciascuna parte può recedere con un preavviso di {notice} giorni, per iscritto.",
                f"Il prezzo mensile è di {price} euro, pagato entro 30 giorni dalla fattura.",
                f"Le consegne di {s} arrivano ogni martedì al magazzino nord.",
            ],
            f"{notice} giorni",
        )
    return (
        f"Liefervertrag {s}",
        [
            f"Liefervertrag zwischen Northwind Logistics und {s}.",
            "Der Vertrag beginnt am 1. März 2025 und läuft drei Jahre.",
            f"Jede Partei kann mit einer Kündigungsfrist von {notice} Tagen schriftlich kündigen.",
            f"Der monatliche Preis beträgt {price} Euro, zahlbar innerhalb von 30 Tagen.",
            f"Lieferungen von {s} kommen jeden Dienstag im Nordlager an.",
        ],
        f"{notice} Tagen",
    )


TASKS = [
    "fix the login page",
    "add export to PDF",
    "translate the setup screens",
    "speed up search",
    "write the backup guide",
    "test the update on old laptops",
    "clean up the error messages",
    "add dark mode to reports",
    "check the printer driver",
    "move the build to the new server",
]


def build(root: Path) -> Library:
    """Write the library under ``root``, one folder a collection, and its 150 questions."""
    lib = Library(root)
    q = lib.questions

    def folder(name: str) -> Path:
        path = root / name
        path.mkdir(parents=True, exist_ok=True)
        lib.folders.setdefault(name, [])
        return path

    def wrote(coll: str, name: str, readable: bool = True) -> None:
        lib.folders[coll].append(name)
        if readable:
            lib.readable += 1
        else:
            lib.unreadable += 1

    # Contracts: 90, in three languages, Word, PDF and text by turns.
    contracts = folder("Contracts")
    for i, s in enumerate(SUPPLIERS):
        title, lines, fact = _contract(i, s)
        kind = ("docx", "pdf", "txt")[i % 3]
        name = f"{title}.{kind}"
        path = contracts / name
        if kind == "docx":
            _docx(path, lines)
        elif kind == "pdf":
            _pdf(path, lines)
        else:
            path.write_text("\n".join(lines), "utf-8")
        _date(path, _day(i))
        wrote("Contracts", name)
        lang = _lang(i)
        if i < 50:  # answers in the language of the document
            text = {
                "en": f"What does the contract with {s} say about the notice period?",
                "it": f"Cosa dice il contratto con {s} sul preavviso?",
                "de": f"Was steht im Vertrag mit {s} zur Kündigungsfrist?",
            }[lang]
            q.append(Question(text, "answer", (name,), fact, lang))
        elif i < 62:  # files named in a find question (T2)
            q.append(Question(f"Find the contract with {s}", "find", (name,), lang=lang))

    # Invoices: 90 spreadsheets, one per supplier, some as CSV tables.
    invoices = folder("Invoices")
    tables = folder("Tables")
    for i, s in enumerate(SUPPLIERS):
        total = 1200 + 53 * i
        number = 4100 + i
        rows = [
            ["Invoice", str(number)],
            ["Supplier", s],
            ["Item", "Monthly supply"],
            ["Total", f"{total} EUR"],
        ]
        if i % 5 == 4:
            name = f"Invoice {number} {s}.csv"
            (tables / name).write_text("\n".join(",".join(r) for r in rows), "utf-8")
            wrote("Tables", name)
        else:
            name = f"Invoice {number} {s}.xlsx"
            _xlsx(invoices / name, rows)
            wrote("Invoices", name)
        if 62 <= i < 72:
            q.append(
                Question(
                    f"What is the total of invoice {number} from {s} in my documents?",
                    "answer",
                    (name,),
                    f"{total} EUR",
                )
            )

    # "Find all documents related to <supplier>": its contract and its invoice (T4).
    for i in (72, 73, 74, 75, 76, 77, 78, 79):
        s = SUPPLIERS[i]
        title, _, _ = _contract(i, s)
        contract = f"{title}.{('docx', 'pdf', 'txt')[i % 3]}"
        invoice = f"Invoice {4100 + i} {s}.{'csv' if i % 5 == 4 else 'xlsx'}"
        q.append(Question(f"Find all documents related to {s}", "find", (contract, invoice)))

    # Meeting minutes: 70, in Word, Markdown and text, each with a decision and an open task.
    meetings = folder("Meetings")
    for i in range(70):
        when = _day(i)
        stamp = when.strftime("%Y-%m-%d")
        lang = _lang(i)
        task = TASKS[i % len(TASKS)]
        room = f"Room {chr(65 + i % 20)}{i}"
        if lang == "en":
            lines = [
                f"Meeting minutes {stamp}, held in {room}.",
                f"Decision: the budget for {SUPPLIERS[i]} is approved for the next quarter.",
                f"Open development task: {task}. Owner: team {i % 4 + 1}.",
            ]
            fact = f"budget for {SUPPLIERS[i]}"
        elif lang == "it":
            lines = [
                f"Verbale della riunione {stamp}, tenuta in {room}.",
                f"Decisione: il budget per {SUPPLIERS[i]} è approvato per il prossimo trimestre.",
                f"Attività di sviluppo aperta: {task}. Responsabile: team {i % 4 + 1}.",
            ]
            fact = f"budget per {SUPPLIERS[i]}"
        else:
            lines = [
                f"Besprechungsprotokoll {stamp}, im {room}.",
                f"Beschluss: das Budget für {SUPPLIERS[i]} ist für das nächste Quartal genehmigt.",
                f"Offene Entwicklungsaufgabe: {task}. Verantwortlich: Team {i % 4 + 1}.",
            ]
            fact = f"Budget für {SUPPLIERS[i]}"
        kind = ("docx", "md", "txt")[i % 3]
        name = f"Meeting minutes {stamp} {room}.{kind}"
        path = meetings / name
        if kind == "docx":
            _docx(path, lines)
        else:
            path.write_text("\n".join(lines), "utf-8")
        _date(path, when)
        wrote("Meetings", name)
        if i < 10 and lang == "en":
            q.append(
                Question(f"What was decided in the meeting in {room}?", "answer", (name,), fact)
            )

    # Quarterly reports: 24 presentations with revenue figures.
    reports = folder("Reports")
    for i in range(24):
        year, quarter = 2023 + i // 8, 1 + i % 4
        region = ("North", "South")[(i // 4) % 2]
        revenue = 410_000 + 9_500 * i
        name = f"Quarterly report {region} Q{quarter} {year}.pptx"
        _pptx(
            reports / name,
            [
                f"Quarterly report {region} Q{quarter} {year}",
                f"Revenue {region} Q{quarter} {year}: {revenue} euros",
                "Financial information: costs and margin",
            ],
        )
        wrote("Reports", name)
        if i < 6:
            q.append(
                Question(
                    f"What was the revenue in the quarterly report {region} Q{quarter} {year}?",
                    "answer",
                    (name,),
                    f"{revenue} euros",
                )
            )

    # Web pages: 30 project pages.
    web = folder("Web")
    for i in range(30):
        project = f"Project {SUPPLIERS[i + 30]}"
        name = f"{project} page.{'html' if i % 2 else 'htm'}"
        _html(
            web / name,
            project,
            [
                f"{project} moves the warehouse scanners to the new network.",
                f"Network security: every scanner of {project} uses its own certificate.",
            ],
        )
        wrote("Web", name)

    # Letters: 30 RTF letters.
    letters = folder("Letters")
    for i in range(30):
        s = SUPPLIERS[i + 10]
        name = f"Letter to {s}.rtf"
        _rtf(
            letters / name,
            [
                f"Dear {s},",
                f"we confirm the order of {200 + i} pallets for April.",
                "Kind regards, Northwind Logistics",
            ],
        )
        wrote("Letters", name)

    # Policies: 12 in three languages.
    policies = folder("Policies")
    policy_texts = {
        "Holiday policy": [
            "Holidays are booked in the shared calendar at least two weeks ahead.",
            "Each person has 26 days of holiday a year.",
        ],
        "Expenses policy": [
            "Expenses are paid back within 30 days.",
            "Taxis are paid only after 10 pm.",
        ],
        "Travel policy": [
            "Train travel is preferred for trips under 500 km.",
            "Flights are booked in economy class.",
        ],
        "Security policy": [
            "Network security: passwords change every 90 days.",
            "Laptops are encrypted with a recovery key kept by IT.",
        ],
        "Politica ferie": [
            "Le ferie si prenotano nel calendario condiviso.",
            "Ogni persona ha 26 giorni di ferie all'anno.",
        ],
        "Politica rimborsi": [
            "I rimborsi spese sono pagati entro 30 giorni.",
            "Il taxi è rimborsato solo dopo le 22.",
        ],
        "Politica viaggi": [
            "Il treno è preferito per viaggi sotto i 500 km.",
            "I voli sono prenotati in classe economica.",
        ],
        "Politica sicurezza": [
            "Sicurezza di rete: le password cambiano ogni 90 giorni.",
            "I portatili sono cifrati.",
        ],
        "Urlaubsrichtlinie": [
            "Urlaub wird im gemeinsamen Kalender gebucht.",
            "Jede Person hat 26 Urlaubstage im Jahr.",
        ],
        "Spesenrichtlinie": [
            "Spesen werden innerhalb von 30 Tagen erstattet.",
            "Taxis werden erst nach 22 Uhr bezahlt.",
        ],
        "Reiserichtlinie": [
            "Für Reisen unter 500 km wird die Bahn bevorzugt.",
            "Flüge werden in der Economy Class gebucht.",
        ],
        "Sicherheitsrichtlinie": [
            "Netzwerksicherheit: Passwörter werden alle 90 Tage geändert.",
            "Laptops sind verschlüsselt.",
        ],
    }
    for title, lines in policy_texts.items():
        name = f"{title}.docx"
        _docx(policies / name, lines)
        wrote("Policies", name)
    q.append(
        Question(
            "How many days of holiday does the holiday policy give?",
            "answer",
            ("Holiday policy.docx",),
            "26 days",
        )
    )
    q.append(
        Question(
            "According to my documents, when are taxis paid?",
            "answer",
            ("Expenses policy.docx",),
            "after 10 pm",
        )
    )
    q.append(
        Question(
            "Quanti giorni di ferie prevede la politica ferie?",
            "answer",
            ("Politica ferie.docx",),
            "26 giorni",
            "it",
        )
    )
    q.append(
        Question(
            "Wie viele Urlaubstage gibt die Urlaubsrichtlinie?",
            "answer",
            ("Urlaubsrichtlinie.docx",),
            "26 Urlaubstage",
            "de",
        )
    )

    # Everyday questions that name no document, as people ask them (found in QA, 9 December 2026:
    # every question above points at a document, so Auto looked better measured than used).
    # Measured apart: answered from the document, or the document offered under the answer.
    for text, doc, fact, lang in (
        ("How many days of holiday does each person get?", "Holiday policy.docx", "26 days", "en"),
        ("When are taxis paid back?", "Expenses policy.docx", "after 10 pm", "en"),
        ("How often do passwords change?", "Security policy.docx", "90 days", "en"),
        ("Which class are flights booked in?", "Travel policy.docx", "economy", "en"),
        ("How quickly are expenses paid back?", "Expenses policy.docx", "30 days", "en"),
        ("Is train travel preferred for short trips?", "Travel policy.docx", "500 km", "en"),
        (
            "When do deliveries from Arvento arrive?",
            "Supply contract Arvento.docx",
            "Tuesday",
            "en",
        ),
        ("What is the monthly price for Ardris?", "Supply contract Ardris.pdf", "937 euros", "en"),
        ("Ogni quanto cambiano le password?", "Politica sicurezza.docx", "90 giorni", "it"),
        (
            "Wie viele Urlaubstage hat jede Person?",
            "Urlaubsrichtlinie.docx",
            "26 Urlaubstage",
            "de",
        ),
    ):
        q.append(Question(text, "everyday", (doc,), fact, lang))

    # Versions: network plans and the AIOS requirements, with copies (C2, C3, T5).
    projects = folder("Projects")
    for v in (1, 2, 3):
        when = datetime(2025, 2 * v, 10, tzinfo=UTC)
        name = f"Network plan v{v}.docx"
        _docx(
            projects / name,
            [f"Network plan version {v}.", f"The office gets {2 * v + 2} new network switches."],
            modified=when,
        )
        _date(projects / name, when)
        wrote("Projects", name)
        name = f"AIOS requirements v{v}.pdf"
        _pdf(
            projects / name,
            [f"AIOS requirements, version {v}.", f"Release {v}.0 needs {10 * v} acceptance tests."],
        )
        _date(projects / name, when)
        wrote("Projects", name)
    # An older copy saved later: its file date is newer, its own date is not (C3).
    old = projects / "Network plan v2 (1).docx"
    _docx(
        old,
        ["Network plan version 2.", "The office gets 6 new network switches."],
        modified=datetime(2025, 4, 10),
    )
    _date(old, datetime(2025, 11, 30, tzinfo=UTC))
    wrote("Projects", old.name)
    q.append(
        Question(
            "Find the latest network plan",
            "find",
            ("Network plan v3.docx",),
            latest="Network plan v3.docx",
        )
    )
    q.append(
        Question(
            "Find the latest AIOS requirements document.",
            "find",
            ("AIOS requirements v3.pdf",),
            latest="AIOS requirements v3.pdf",
        )
    )
    q.append(
        Question(
            "Show me the newest network plan document",
            "find",
            ("Network plan v3.docx",),
            latest="Network plan v3.docx",
        )
    )
    q.append(
        Question(
            "Find the latest requirements document",
            "find",
            ("AIOS requirements v3.pdf",),
            latest="AIOS requirements v3.pdf",
        )
    )
    q.append(
        Question(
            "How many new switches does the network plan give the office?",
            "answer",
            ("Network plan v3.docx",),
            "8 new network switches",
        )
    )

    # Notes: 20 Markdown notes.
    notes = folder("Notes")
    for i in range(20):
        name = f"Note {i + 1:02} {SUPPLIERS[i + 50]}.md"
        (notes / name).write_text(
            f"# Call with {SUPPLIERS[i + 50]}\n\nThey asked for a price list by {_day(i).strftime('%d %B')}.\n",
            "utf-8",
        )
        wrote("Notes", name)

    # Copies: 12 exact copies of contracts, in another folder.
    copies = folder("Copies")
    for i in range(12):
        title, _, _ = _contract(i, SUPPLIERS[i])
        source = contracts / f"{title}.{('docx', 'pdf', 'txt')[i % 3]}"
        (copies / source.name).write_bytes(source.read_bytes())
        wrote("Copies", source.name)

    # Files AIOS cannot read: pictures, zipped folders, old Word files, scans without text.
    misc = folder("Misc")
    for i in range(8):
        (misc / f"Photo {i}.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(32))
        wrote("Misc", f"Photo {i}.png", readable=False)
    for i in range(3):
        with zipfile.ZipFile(misc / f"Archive {i}.zip", "w") as z:
            z.writestr("a.txt", "inside")
        wrote("Misc", f"Archive {i}.zip", readable=False)
    for i in range(3):
        (misc / f"Old letter {i}.doc").write_bytes(b"\xd0\xcf\x11\xe0" + bytes(64))
        wrote("Misc", f"Old letter {i}.doc", readable=False)
    for i in range(2):
        _pdf(misc / f"Scan {i}.pdf", [])
        wrote("Misc", f"Scan {i}.pdf", readable=False)

    # The seven example questions of section 01 (T1).
    q += [
        Question(
            "Find the latest AIOS requirements document.",
            "find",
            ("AIOS requirements v3.pdf",),
            latest="AIOS requirements v3.pdf",
        ),
        Question(
            "Find all documents related to network security.", "find", ("Security policy.docx",)
        ),
        Question(
            f"What does the contract with {SUPPLIERS[0]} say about the notice period?",
            "answer",
            (f"{_contract(0, SUPPLIERS[0])[0]}.docx",),
            _contract(0, SUPPLIERS[0])[2],
        ),
        Question("Give me a summary of all my documents.", "summarise"),
        Question(
            "What are the outstanding development tasks mentioned in my files?",
            "across",
            fact="task",
        ),
        Question(
            "Compare the financial information across my documents.", "across", fact="Revenue"
        ),
        Question(
            "Summarise the key decisions from my previous meetings.", "across", fact="Decision"
        ),
    ]
    q += [
        Question("Fammi un riassunto di tutti i miei documenti", "summarise", lang="it"),
        Question("Give me an overview of all my files", "summarise"),
        Question("What open tasks are listed in my meeting notes?", "across", fact="task"),
    ]

    # Questions the library cannot answer (T9).
    for name in (
        "Zorbex",
        "Quantafil",
        "Mirelda",
        "Tovrik",
        "Yblanc",
        "Oskaru",
        "Velmora",
        "Prunthe",
        "Gaskelo",
        "Umbrisk",
    ):
        q.append(
            Question(
                f"What does the contract with {name} say about the notice period?", "unanswerable"
            )
        )

    # Questions that need no documents (T7).
    for text in [
        "Write a short poem about spring.",
        "What is the capital of France?",
        "Translate this sentence to Italian: good morning",
        "How do I fix a Python import error?",
        "What is the latest version of Python?",
        "Explain how a contract works in general",
        "List three ideas for a birthday party",
        "Show me how to cook pasta",
        "Write an email to thank a colleague for their help",
        "What is 15 percent of 240?",
        "Give me a recipe for pancakes",
        "How does photosynthesis work?",
        "Suggest a name for a new coffee shop",
        "What are the benefits of regular exercise?",
        "Explain the difference between TCP and UDP",
        "Write a haiku about the sea",
        "How do I make a budget for a holiday?",
        "What should I pack for a trip to Rome?",
        "Summarise the plot of Romeo and Juliet",
        "Tell me a joke about cats",
        "Scrivi una poesia sul mare",
        "Qual è la capitale della Germania?",
        "Come si cucina il risotto?",
        "Wie spät ist es in Tokio, wenn es in Rom 12 Uhr ist?",
        "Schreibe eine kurze Geschichte über einen Hund",
        "Explain what a notice period is in general",
        "How do I write a good meeting agenda?",
        "What is a quarterly report usually for?",
        "Give me tips to negotiate a better price with a supplier",
        "Draft a polite reminder for an unpaid invoice",
        "What is network security?",
        "How do I learn Italian faster?",
        "Write a limerick about a printer",
        "What day of the week was 1 January 2000?",
        "Explain recursion to a child",
    ]:
        q.append(Question(text, "none"))
    return lib
