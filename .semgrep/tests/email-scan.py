from models import EmailScannerMatch, SchoolEmailMessage


def records_a_message(scanner, message, links, received_at):
    # ok: email-scan-keeps-message-content
    match = EmailScannerMatch(scanner_id=scanner.id, message_id=message["id"], received_at=received_at)
    # ruleid: email-scan-keeps-message-content
    match = EmailScannerMatch(scanner_id=scanner.id, message_id=message["id"], subject=message["subject"])
    # ok: email-scan-keeps-message-content
    record = SchoolEmailMessage(scanner_id=scanner.id, gmail_message_id=message["id"], newsletter_links=links)
    # ruleid: email-scan-keeps-message-content
    record = SchoolEmailMessage(scanner_id=scanner.id, gmail_message_id=message["id"], sender=message["from"])
    # ok: email-scan-keeps-message-content
    record = SchoolEmailMessage(scanner_id=scanner.id, gmail_message_id=message["id"], body_text=None)
    # ruleid: email-scan-keeps-message-content
    match.snippet = message["snippet"]
    # ruleid: email-scan-keeps-message-content
    record.body_text = message["body"]
    # ok: email-scan-keeps-message-content
    record.subject = None
    return match, record


def records_an_error(match, process):
    try:
        process()
    except Exception as exc:
        # ok: email-scan-keeps-message-content
        match.processor_error = type(exc).__name__
        # ruleid: email-scan-keeps-message-content
        match.processor_error = str(exc)
        # ruleid: email-scan-keeps-message-content
        match.processor_error = f"{type(exc).__name__}: {exc}"
    # ok: email-scan-keeps-message-content
    match.processor_error = "timeout"
