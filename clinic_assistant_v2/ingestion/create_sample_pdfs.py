# /// script
# requires-python = ">=3.13"
# dependencies = ["fpdf2==2.9.0"]
# ///
"""Write the three synthetic clinic PDFs that ingest.py loads into Qdrant.

The PDFs are committed in ingestion/pdfs/, so this only needs to run again after
the text below changes. Run it from clinic_assistant_v2/ with:

    uv run ingestion/create_sample_pdfs.py

uv reads the dependency block above and runs the script in its own throwaway
environment, so fpdf2 is not added to the project.
"""

from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF

PDF_FOLDER = Path(__file__).parent / "pdfs"
# A fixed date keeps the files byte-for-byte identical every time they are written.
CREATION_DATE = datetime(2026, 11, 29, tzinfo=UTC)

DOCUMENTS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "doctors.pdf": (
        "Riverside Family Clinic - Doctors and Clinic Days",
        [
            (
                "Dr. Sarah Smith - Dermatology",
                "Dr. Sarah Smith is our dermatologist and sees adults and children with skin "
                "problems: acne, eczema, psoriasis, rashes, skin allergies, hair loss, nail "
                "infections and mole checks. She also performs minor skin procedures such as "
                "wart removal. Clinic days: Monday and Wednesday, 09:00 to 13:00, Room 104 on "
                "the first floor.",
            ),
            (
                "Dr. John Doe - Cardiology",
                "Dr. John Doe is our cardiologist. He sees patients with high blood pressure, "
                "palpitations, high cholesterol and heart failure, reviews ECG results and runs "
                "follow-up visits after a hospital stay for a heart condition. Clinic days: "
                "Tuesday and Thursday, 14:00 to 18:00, Room 210 on the second floor.",
            ),
            (
                "Dr. Layla Al-Harthy - Pediatrics",
                "Dr. Layla Al-Harthy looks after babies, children and teenagers up to 16 years "
                "old: vaccinations, growth and development checks, fever, ear infections and "
                "asthma reviews. Clinic days: Sunday and Thursday, 08:00 to 14:00, Room 112 "
                "next to the play area for children.",
            ),
            (
                "Dr. Omar Haddad - General Medicine",
                "Dr. Omar Haddad is our family doctor for adults: yearly check-ups, colds and "
                "flu, diabetes and thyroid follow-up, travel advice and sick leave "
                "certificates. If you are not sure which doctor to book, book Dr. Haddad. "
                "Clinic days: Sunday to Thursday, 08:00 to 16:00, Room 101 on the ground floor.",
            ),
            (
                "Dr. Priya Nair - Ear, Nose and Throat",
                "Dr. Priya Nair treats sinus problems, hearing loss, ear wax, tonsillitis, "
                "snoring and voice problems. Hearing tests are done in her room on the same "
                "visit. Clinic days: Wednesday and Saturday, 09:00 to 13:00, Room 208 on the "
                "second floor.",
            ),
        ],
    ),
    "facilities.pdf": (
        "Riverside Family Clinic - Facilities Guide",
        [
            (
                "Opening hours and contact",
                "The clinic is open Sunday to Thursday from 08:00 to 20:00 and Saturday from "
                "09:00 to 13:00. It is closed on Fridays and public holidays. Reception "
                "phone: 555-0142.",
            ),
            (
                "Departments",
                "Ground floor: reception, General Medicine, the pharmacy and the laboratory. "
                "First floor: Dermatology, Pediatrics and the vaccination room. Second floor: "
                "Cardiology, Ear Nose and Throat, and Radiology (X-ray and ultrasound). Lifts "
                "are next to reception and every floor has a step-free entrance.",
            ),
            (
                "Pharmacy",
                "The pharmacy is on the ground floor next to the main entrance. Opening hours: "
                "Sunday to Thursday 08:00 to 20:00 and Saturday 09:00 to 13:00. It fills "
                "prescriptions from our doctors and sells over-the-counter medicines. Repeat "
                "prescriptions are ready the next working day.",
            ),
            (
                "Laboratory and Radiology",
                "Blood tests are taken in the laboratory, Sunday to Thursday 07:30 to 12:00. "
                "Fasting tests should be booked before 10:00. Radiology takes X-rays and "
                "ultrasound scans Sunday to Thursday 09:00 to 17:00 with a referral from a "
                "doctor.",
            ),
            (
                "Parking",
                "Free patient parking is in the basement car park, levels B1 and B2, for up to "
                "two hours; show your appointment slip at reception for validation. Disabled "
                "parking bays are on level B1 next to the lifts. Drop-off is allowed at the "
                "main entrance for up to ten minutes.",
            ),
        ],
    ),
    "policies.pdf": (
        "Riverside Family Clinic - Booking and Cancellation Policies",
        [
            (
                "Booking an appointment",
                "Appointments can be booked through the clinic assistant, at reception or by "
                "phone on 555-0142, up to 60 days ahead. Standard appointments last 15 minutes; "
                "first visits to a specialist last 30 minutes. Please arrive 10 minutes early "
                "and bring your ID card and insurance card.",
            ),
            (
                "Cancelling or changing an appointment",
                "You can cancel or move an appointment free of charge up to 24 hours before it "
                "starts. Cancellations made less than 24 hours before the appointment are "
                "recorded as late cancellations. Please cancel as early as you can so another "
                "patient can use the slot.",
            ),
            (
                "Late arrival and missed appointments",
                "If you arrive more than 15 minutes late, we may ask you to rebook. After "
                "three missed appointments without notice in 12 months, new bookings must be "
                "made at reception.",
            ),
            (
                "Same-day appointments and walk-ins",
                "A few same-day appointments with General Medicine are released at 08:00 each "
                "working day. Walk-in patients are seen in order of arrival after a short "
                "triage, so waiting times vary.",
            ),
            (
                "Children and emergencies",
                "Patients under 18 must come with a parent or guardian. The clinic does not "
                "treat emergencies: for chest pain, difficulty breathing, heavy bleeding or "
                "signs of a stroke, call 9999 or go to the nearest emergency department.",
            ),
        ],
    ),
}


def write_pdf(path: Path, title: str, sections: list[tuple[str, str]]) -> None:
    """Write one A4 PDF with a title and a heading plus paragraph per section."""
    pdf = FPDF(format="A4")
    pdf.set_creation_date(CREATION_DATE)
    pdf.add_page()
    pdf.set_font("Helvetica", style="B", size=15)
    pdf.multi_cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
    for heading, body in sections:
        pdf.ln(4)
        pdf.set_font("Helvetica", style="B", size=12)
        pdf.multi_cell(0, 7, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=11)
        pdf.multi_cell(0, 6, body, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(path))


def main() -> None:
    """Write every document in DOCUMENTS into PDF_FOLDER."""
    PDF_FOLDER.mkdir(exist_ok=True)
    for filename, (title, sections) in DOCUMENTS.items():
        write_pdf(PDF_FOLDER / filename, title, sections)
        print(f"wrote {filename}")


if __name__ == "__main__":
    main()
