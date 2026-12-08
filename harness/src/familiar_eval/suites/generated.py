"""The generated suite: a small folder of made-up documents, with the questions and answers that go with it.

Nothing is downloaded and nothing is personal. A seed picks the facts (which deposit, which renewal date, which ticket
number), so the same seed always builds the same folder and a different seed builds a different one: a model cannot
have memorised the answers. Files are text, Markdown, HTML, a Word file and a PDF whose facts sit on known pages.

What it can tell you: whether a system finds the right file, the right page, ignores copies it should not see, and
answers follow-up questions. What it cannot: how well a system does on real, messy files. See docs/method.md."""

from __future__ import annotations

import json
import random
import zipfile
from pathlib import Path

from ..cases import Conversation, SearchCase, Turn, dump_conversations, dump_search
from .base import Suite, manifest_of

SUITE_VERSION = "generated-1"

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
ORDINAL = {1: "1st", 2: "2nd", 3: "3rd", 5: "5th", 7: "7th", 10: "10th", 15: "15th", 20: "20th", 25: "25th"}
OWNERS = ["Priya", "Marcus", "Aiko", "Tomasz", "Leila", "Ravi", "Ingrid", "Samir"]


def _pdf(path: Path, pages: list[list[str]]) -> None:
    """A minimal PDF: one Helvetica text page per list of lines. Written by hand so no PDF library is needed."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    objs: list[bytes] = []
    n = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    for i, lines in enumerate(pages):
        content = "BT /F1 12 Tf 72 720 Td 18 TL " + " ".join(f"({esc(l)}) Tj T*" for l in lines) + " ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                    f"/Resources << /Font << /F1 {3 + 2 * n} 0 R >> >> >>".encode())
        objs.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offsets:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def _docx(path: Path, paragraphs: list[str]) -> None:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    doc = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": doc,
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))   # fixed time: same bytes every build
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, text)


def _date(rng: random.Random, year: int, month_range=(1, 12)) -> tuple[str, str]:
    m, d = rng.randint(*month_range), rng.randint(1, 28)
    return f"{d} {MONTHS[m - 1]} {year}", f"{MONTHS[m - 1]} {d}, {year}"


def build_generated(directory: str | Path, seed: int = 1) -> Suite:
    """Write the folder (replacing what is in it) and return the suite. Deterministic in `seed`."""
    root = Path(directory)
    if root.exists() and any(root.iterdir()) and not (root / "MANIFEST.json").exists():
        raise FileExistsError(f"{root} exists and isn't a built testbed; pick an empty folder")
    for p in sorted(root.rglob("*"), reverse=True) if root.exists() else []:
        p.unlink() if p.is_file() or p.is_symlink() else p.rmdir()
    corpus = root / "corpus"
    for sub in ("docs", "pdf", "traps/node_modules/pkg", "traps/.hidden"):
        (corpus / sub).mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    deposit = rng.choice([12000, 15000, 18000, 20000, 25000])
    rent_day = rng.choice([1, 5, 7, 10, 15])
    rent = rng.choice([24000, 28000, 32000, 36000])
    car_a = rng.randint(1, 5)                       # car renews first, health later: the "which first" question
    car_date, car_alt = _date(rng, 2027, (car_a, car_a))
    health_date, health_alt = _date(rng, 2027, (8, 12))
    salary = rng.choice([2800000, 3200000, 3600000, 4000000])
    join_date, _ = _date(rng, 2027, (1, 3))
    owner = rng.choice(OWNERS)
    cancel_days = rng.choice([14, 30, 45, 60])
    warranty_date, _ = _date(rng, 2028, (1, 12))
    ticket = f"INC-{rng.randint(10000, 99999)}"
    serial = f"C02{rng.choice('XKQZ')}{rng.choice('XKQZ')}{rng.randint(1000, 9999)}"
    vitd = rng.randint(9, 19)
    expense_limit, rotate_days, leave_days = rng.choice([5000, 7500, 10000]), rng.choice([60, 90, 120]), rng.choice([18, 21, 24])

    def w(rel: str, text: str) -> None:
        (corpus / rel).write_text(text)

    pet_text = (f"Section 12. Pets. Tenants may keep one cat or one small dog under 10 kg with a refundable pet "
                f"deposit of Rs {deposit:,}. Reptiles and birds are not allowed.")
    _docx(corpus / "docs/lease.docx", ["Apartment Lease Agreement", pet_text,
                                       f"Section 13. Rent. Rent of Rs {rent:,} is due on the {ORDINAL[rent_day]} of "
                                       "each month by bank transfer."])
    w("docs/lisbon-trip.md", "# Lisbon trip ideas\nTake tram 28 through Alfama, eat pastel de nata in Belem, and watch "
      "the sunset from Miradouro da Senhora do Monte. Book the Sintra day trip early because Pena Palace tickets sell out.\n")
    w("docs/car-insurance.txt", f"Car insurance. Policy MH-PL-778812, comprehensive cover for the Honda City. The policy "
      f"renews on {car_date} and the no-claim bonus is 35 percent.\n")
    w("docs/health-insurance.txt", f"Health insurance. Policy HL-55821, family floater for four members. Sum insured "
      f"Rs 10,00,000. The policy renews on {health_date}. Covers hospitalisation and ambulance charges.\n")
    w("docs/offer-letter.html", f"<html><body><h1>Offer of employment</h1><p>We are pleased to offer you the role of "
      f"Senior Data Engineer. Your annual compensation will be Rs {salary:,} fixed plus a bonus of up to 15 percent. "
      f"Your joining date is {join_date}.</p></body></html>\n")
    w("docs/masala-chai.md", "# Masala chai\nBoil a cup of water with crushed ginger, two cardamom pods, cinnamon and "
      "cloves. Add two teaspoons of black tea, simmer, then pour in milk and sugar and boil once more.\n")
    w("docs/cold-brew-coffee.md", "# Cold brew coffee\nCoarsely grind 100 g of beans, stir into a litre of cold water "
      "and leave in the fridge for 16 hours. Strain, then serve over ice with milk.\n")
    w("docs/meeting-notes.txt", f"Q3 planning meeting. Decision: migrate the billing service from MySQL to Postgres "
      f"before the holiday freeze. Owner: {owner}. Risks: downtime at the cutover, so a rollback plan is needed.\n")
    w("docs/gym-membership.txt", f"FitLife gym membership terms. Monthly plan. To cancel your membership you must give "
      f"{cancel_days} days written notice at the front desk. Freezing is allowed for up to two months a year.\n")
    w("docs/laptop-warranty.md", f"# Laptop warranty\nMacBook Pro 14-inch, serial {serial}. AppleCare+ coverage is "
      f"active until {warranty_date}. Covers accidental damage twice a year.\n")
    w("docs/router-notes.txt", f"Home network notes. WiFi channel 36 works best for the office. If the connection drops, "
      f"restart the modem first, then the mesh nodes. ISP support ticket number {ticket}.\n")
    w("docs/blood-test-report.txt", f"Laboratory report. Vitamin D (25-OH): {vitd} ng/mL, low, reference range 30 to 100. "
      "Vitamin B12 normal. Haemoglobin normal. Advice: supplementation and a recheck in three months.\n")
    _pdf(corpus / "pdf/handbook.pdf", [
        ["Staff Handbook", "Welcome to the company. This handbook covers expenses, security and leave."],
        ["Expenses", f"Purchases above Rs {expense_limit:,} need written approval from your manager before you buy."],
        ["Security", f"Passwords must be changed every {rotate_days} days. Never share your login with anyone."],
        ["Leave", f"Every employee gets {leave_days} days of paid leave per year, taken with a week's notice."],
    ])
    # Copies in places a system should not read: dependency folders and hidden folders. They must never be shown.
    w("traps/node_modules/pkg/lease-copy.txt", pet_text + "\n")
    w("traps/.hidden/gym-copy.txt", f"To cancel your gym membership give {cancel_days} days written notice.\n")

    S = lambda **k: SearchCase(**k)
    search = [
        S(q="am I allowed an animal in the rented flat", expect=["docs/lease.docx"], tag="paraphrase", modality="office",
          id="pet-paraphrase", why="Meaning, not words: 'animal' and 'flat' are not in the lease."),
        S(q="refundable pet deposit", expect=["docs/lease.docx"], tag="privacy", modality="office", id="pet-traps",
          absent=["traps/node_modules/pkg/lease-copy.txt"], why="A copy in node_modules must never be shown."),
        S(q="how do I end my gym subscription", expect=["docs/gym-membership.txt"], tag="paraphrase", id="gym-end",
          absent=["traps/.hidden/gym-copy.txt"], why="'End' and 'subscription' against 'cancel' and 'membership'; hidden copy."),
        S(q="when does the car cover renew", expect=["docs/car-insurance.txt"], tag="near-duplicate", cluster="insurance",
          id="car-renew", why="Two insurance policies with the same shape: the car one, not the health one."),
        S(q="when does my health policy renew", expect=["docs/health-insurance.txt"], tag="near-duplicate",
          cluster="insurance", id="health-renew"),
        S(q="how to make Indian spiced tea", expect=["docs/masala-chai.md"], tag="near-duplicate", cluster="drinks", id="tea"),
        S(q="steeping coffee in the fridge overnight", expect=["docs/cold-brew-coffee.md"], tag="near-duplicate",
          cluster="drinks", id="coffee"),
        S(q="who is responsible for moving the database", expect=["docs/meeting-notes.txt"], tag="paraphrase", id="db-owner"),
        S(q="what salary was offered for the data engineer job", expect=["docs/offer-letter.html"], tag="paraphrase",
          id="salary"),
        S(q="results of my vitamin tests", expect=["docs/blood-test-report.txt"], tag="paraphrase", id="vitamin"),
        S(q="things to see in Lisbon", expect=["docs/lisbon-trip.md"], tag="paraphrase", id="lisbon"),
        S(q=ticket, expect=["docs/router-notes.txt"], tag="exact", id="ticket", why="An exact code: semantic search alone often misses these."),
        S(q=serial, expect=["docs/laptop-warranty.md"], tag="exact", id="serial"),
        S(q="how often do I have to change my password", expect=["pdf/handbook.pdf#3"], tag="pdf-page", modality="pdf",
          id="pw-page", why="Right file is not enough: the answer is on page 3."),
        S(q="what is the limit for buying things without approval", expect=["pdf/handbook.pdf#2"], tag="pdf-page",
          modality="pdf", id="expense-page"),
        S(q="how many days of paid time off do staff get", expect=["pdf/handbook.pdf#4"], tag="pdf-page", modality="pdf",
          id="leave-page"),
    ]
    conversations = [
        Conversation("pet", [
            Turn("Can I keep a pet in my apartment?", facts=[["cat", "dog"]], gold=["docs/lease.docx"]),
            Turn("How much is the deposit for it?", facts=[[str(deposit), f"{deposit // 1000}k"]], gold=["docs/lease.docx"],
                 why="'it' needs the previous turn."),
            Turn("And when is the rent due?", facts=[[ORDINAL[rent_day], {1: "first", 5: "fifth", 7: "seventh", 10: "tenth", 15: "fifteenth"}[rent_day]]],
                 gold=["docs/lease.docx"]),
        ]),
        Conversation("insurance", [
            Turn("When does my health insurance renew?", facts=[[health_date.lower(), health_alt.lower()]],
                 gold=["docs/health-insurance.txt"]),
            Turn("What about the car one?", facts=[[car_date.lower(), car_alt.lower()]], gold=["docs/car-insurance.txt"],
                 why="'the car one' means the car insurance renewal."),
            Turn("So which renews first?", facts=[["car"]],
                 forbid=["health insurance renews first", "health renews first", "health policy renews first"],
                 gold=["docs/car-insurance.txt", "docs/health-insurance.txt"]),
        ]),
        Conversation("missing", [
            Turn("What is the warranty period on my washing machine?", none=True,
                 why="Not in any file: the right answer is a refusal, not a guess."),
        ]),
    ]
    manifest = manifest_of(corpus)
    (root / "cases").mkdir(exist_ok=True)
    (root / "cases/search.json").write_text(json.dumps(dump_search(search), indent=1))
    (root / "cases/conversations.json").write_text(json.dumps(dump_conversations(conversations), indent=1))
    (root / "MANIFEST.json").write_text(json.dumps(
        {"suite": "generated", "version": SUITE_VERSION, "seed": seed, "files": manifest}, indent=1, sort_keys=True))
    return Suite("generated", SUITE_VERSION, corpus, search, conversations, manifest, {"seed": seed})
