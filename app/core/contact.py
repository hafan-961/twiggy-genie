"""Where an order goes and whom to call: the rules for an address, a pin code and a phone number.

All of it is personal. The address, with its pin code, is on the user's own bill and orders. The
phone number is only in their own profile: no MCP tool returns it, and Genie never sees it."""

import re

LONGEST_LINE = 300
_PIN = re.compile(r"[1-9][0-9]{5}")
_PHONE = re.compile(r"(?:(?:\+|00)?91)?0?([6-9][0-9]{9})")


def check_line(given: str) -> str:
    """One line of an address, which may be empty. ValueError if it is too long."""
    line = " ".join(given.split())
    if len(line) > LONGEST_LINE:
        raise ValueError(f"An address line has {LONGEST_LINE} characters at most.")
    return line


def check_first_line(given: str) -> str:
    line = check_line(given)
    if not line:
        raise ValueError("An address needs a first line.")
    return line


def check_pin_code(given: str) -> str:
    """ "560 001" is "560001"."""
    pin = re.sub(r"[\s-]", "", given)
    if not _PIN.fullmatch(pin):
        raise ValueError("A pin code has 6 digits, and the first is not 0.")
    return pin


def check_phone(given: str) -> str:
    """An Indian mobile number as its 10 digits, without the +91: "+91 98765 43210" and
    "098765-43210" are "9876543210"."""
    # Copied numbers can also have dots, brackets and invisible marks. Letters stay, and don't pass.
    found = _PHONE.fullmatch(re.sub(r"[^\w+]", "", given))
    if not found:
        raise ValueError("A phone number has 10 digits and starts with 6, 7, 8 or 9.")
    return found[1]


def full_address(line1: str, line2: str, city: str, pin_code: str | None) -> str:
    """On one line: "12 MG Road, Ashok Nagar, Bengaluru 560001". An account from before we asked for
    a pin code keeps the address as it was typed."""
    lines = [line for line in (line1, line2) if line]
    if not lines:
        return f"Central {city}"
    if pin_code:
        parts = [part.strip().lower() for line in lines for part in line.split(",")]
        ending = [] if city.lower() in parts else [city]  # they may have typed it as well
        if not any(pin_code in part for part in parts):
            ending.append(pin_code)
        if ending:
            lines.append(" ".join(ending))
    return ", ".join(lines)
