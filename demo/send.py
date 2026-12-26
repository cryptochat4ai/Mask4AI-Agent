"""Send the six emails of the demo: `python -m demo.send <Gmail address> <the agent's inbox>`.

They leave from one Gmail account made for tests, each with the name of the person who «wrote» it. Gmail wants an app
password: 16 letters, from https://myaccount.google.com/apppasswords. The script asks for it and does not keep it.
"""

import smtplib
import ssl
import sys
import time
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import localtime
from getpass import getpass

from agent.sources.email import Email

from . import EMAILS

PAUSE = 10  # seconds between one email and the next, so that they arrive in this order


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: python -m demo.send <Gmail address> <the agent's inbox>")
        return 1
    account, inbox = sys.argv[1:]
    password = getpass(f"App password of {account} (what you type or paste stays invisible): ")
    try:
        # Two defaults of the library are not good enough here: it would write the name of this computer into the
        # emails, and accept any certificate
        with smtplib.SMTP("smtp.gmail.com", 587, local_hostname="localhost", timeout=30) as gmail:
            gmail.starttls(context=ssl.create_default_context())
            gmail.login(account, "".join(password.split()))
            for number, email in enumerate(EMAILS, 1):
                if number > 1:
                    time.sleep(PAUSE)
                gmail.send_message(_message(email, account, inbox))
                print(f"{number} of {len(EMAILS)} sent: {email.sender}, «{email.subject}»", flush=True)
    except smtplib.SMTPAuthenticationError:
        print("Gmail says no. It wants an app password, not the password of the account.")
        return 1
    except (smtplib.SMTPException, OSError) as reason:
        print(f"Stopped: {type(reason).__name__}: {reason}")
        return 1
    return 0


def _message(email: Email, account: str, inbox: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = Address(email.sender, addr_spec=account)
    message["To"] = inbox
    message["Subject"] = email.subject
    message["Date"] = localtime()
    message.set_content(email.text, cte="quoted-printable")
    return message


if __name__ == "__main__":
    sys.exit(main())
