"""Marketing consent in imported files: French and English headers, Oui/Non, blank means not opted in."""

import pytest

from app.modules.connectors import read_csv
from app.modules.connectors.csv_ingest import GenericCsvIngestor


def read(header: str, row: str):
    data = f"Id client,Prénom,Nom,Email,Téléphone,{header}\nC1,Ana,Test,ana@example.com,+33750199297,{row}\n".encode()
    events = list(GenericCsvIngestor("Europe/Paris").parse("client", read_csv(data)))
    assert len(events) == 1
    return events[0].payload


@pytest.mark.parametrize("header", [
    "Accepte les e-mails marketing", "Consentement e-mail", "Accord marketing par email", "Opt-in email",
    "Newsletter e-mail", "Receive Marketing Email", "Abonné newsletter courriel", "Email marketing",
    "Autorise les emails promotionnels", "Consentement RGPD e-mail",
])
@pytest.mark.parametrize("answer,expected", [("Oui", True), ("OUI", True), ("oui", True), ("Yes", True), ("Non", False),
                                              ("", False), ("N", False), ("Refusé", False), ("peut-être", False)])
def test_email_consent_column_in_french_and_english(header, answer, expected):
    assert read(header, answer).email_opt_in is expected


@pytest.mark.parametrize("header", ["Accepte les SMS", "Consentement SMS", "Opt-in SMS", "Receive Marketing SMS",
                                    "Accord marketing par texto"])
def test_sms_consent_column(header):
    p = read(header, "Oui")
    assert p.sms_opt_in is True and p.email_opt_in is False  # one channel's consent never opts in the other


def test_no_consent_column_means_nobody_is_opted_in():
    p = read("Notes", "Oui")
    assert p.email_opt_in is False and p.sms_opt_in is False


def test_a_column_that_names_no_channel_is_not_guessed():
    p = read("Accord marketing", "Oui")
    assert p.email_opt_in is False and p.sms_opt_in is False  # could mean either: consent is never assumed


def test_the_email_address_column_is_not_taken_for_consent():
    p = read("Notes", "Non")
    assert p.email == "ana@example.com" and p.email_opt_in is False
