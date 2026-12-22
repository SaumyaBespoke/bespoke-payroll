"""The rule for a NEW password (security finding S4-07).

Uses the Nucleus password policy when Payroll sets a new staff password through
``set_payroll_password.py``. It is NOT applied at sign-in, so people
who already have a weaker password can still sign in; only a newly set password is checked.

Why these rules (guessing a password online is what an attacker can do, so the rule targets guessable ones):

* a length of at least 12 and at most 128 characters; no rules about upper case, digits or symbols, which push people to
  predictable patterns ("Password1!");
* not a very common password, also not a common one with digits or symbols added at the ends or letters swapped for look-alike
  digits ("P@ssw0rd2026!");
* not built from the person's own email or name, or from the company's name, which an attacker tries first;
* not a single repeated character, a few characters repeated, or a long run of consecutive letters, digits or keyboard keys.

The messages say what is wrong and never repeat the password.
"""

from __future__ import annotations

import re

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# Passwords that appear at the top of every breach list, plus the words people pick for a work system.
# Compared in lower case with look-alike digits swapped back and digits/symbols trimmed from the ends.
COMMON_PASSWORDS = frozenset("""
password passw0rd passwd pass1234 password1 password12 password123 password1234 pa55word p4ssword
123456 1234567 12345678 123456789 1234567890 12345678910 111111 11111111 000000 00000000 121212 123123 112233 654321 987654321
qwerty qwerty123 qwertyuiop qwertyui qwerty1234 asdfgh asdfghjkl asdfghjk zxcvbnm zxcvbnm1 1q2w3e4r 1q2w3e4r5t 1qaz2wsx qazwsx qazwsxedc
abc123 abcd1234 abcdef abcdefg abcdefgh abcdefghi abcdefghijkl aaaaaa aaaaaaaa
iloveyou ilovegod loveyou lovely sunshine princess football baseball basketball cricket soccer hockey monkey dragon master
superman batman spiderman pokemon starwars naruto hunter shadow ninja secret trustno1 letmein letmein1 welcome welcome1 welcome123
admin admin1 admin123 admin1234 administrator root root123 toor user user123 test test123 test1234 testing guest guest123 default
login login123 changeme change123 changeit temp temp123 temporary newuser newpassword new123 passcode
india india123 mumbai pune delhi bangalore bengaluru hyderabad chennai kolkata krishna ganesh shiva ram sai omnamah jaishreeram
nucleus nucleus1 nucleus123 bespoke bespoketech bespoketechnology bespoke123 company hrms hrms123 employee employee1 payroll payroll123
january february march april may june july august september october november december
spring summer autumn winter monday tuesday wednesday thursday friday saturday sunday
google gmail facebook instagram whatsapp linkedin amazon flipkart microsoft apple iphone samsung
""".split())

_LOOKALIKE = str.maketrans("0134578$@!|", "oieastbsaii")
_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "0987654321")
_KEYBOARD_RUN = 6             # this many keys in a row on a keyboard row ("qwerty", "asdfgh", "123456") is a pattern, not a secret
_RUN = 8                      # this many consecutive letters or digits ("abcdefgh", "34567890") likewise
_FEW = 4                      # fewer different characters than this is never acceptable
_LEFTOVER = 6                 # a common word plus at most this many other letters is still a guessable password
_MIN_WORD = 4                 # shorter entries of the list only count when they are the whole password


def _letters_forms(password: str) -> set[str]:
    """Letters-only forms of a password to compare with the common list.

    Digits and symbols at the ends are dropped first ("password2026!" -> "password"), then look-alike characters
    are swapped back ("p@ssw0rd" -> "password"), and separators and digits in the middle are dropped too
    ("pass-word-9" -> "password").
    """
    lowered = password.lower()
    trimmed = re.sub(r"^[^a-z]+|[^a-z]+$", "", lowered)
    forms = set()
    for source in (lowered, trimmed):
        for candidate in (source, source.translate(_LOOKALIKE)):
            forms.add(re.sub(r"[^a-z]", "", candidate))
    return {form for form in forms if form}


def _is_common(password: str) -> bool:
    words = sorted((w for w in COMMON_PASSWORDS if len(w) >= _MIN_WORD), key=len, reverse=True)
    for form in _letters_forms(password):
        if form in COMMON_PASSWORDS:
            return True
        rest, removed = form, False
        for word in words:                       # longest first, so "password" goes before "pass"
            if word in rest:
                rest, removed = rest.replace(word, ""), True
        if removed and len(rest) <= _LEFTOVER:
            return True
    return False


def _has_sequence(lowered: str) -> bool:
    for row in _KEYBOARD_ROWS:
        for source in (row, row[::-1]):
            for start in range(len(source) - _KEYBOARD_RUN + 1):
                if source[start:start + _KEYBOARD_RUN] in lowered:
                    return True
    run, previous = 1, 0
    for before, after in zip(lowered, lowered[1:]):
        step = ord(after) - ord(before)
        if step in (1, -1) and before.isalnum() and after.isalnum():
            run = run + 1 if step == previous else 2
            previous = step
        else:
            run, previous = 1, 0
        if run >= _RUN:
            return True
    return False


def _personal_words(email: str | None, names: tuple[str | None, ...]) -> set[str]:
    words: set[str] = set()
    if email:
        local = email.split("@", 1)[0].lower()
        words.add(re.sub(r"[^a-z0-9]", "", local))
        words.update(part for part in re.split(r"[^a-z0-9]+", local) if part)
    for name in names:
        words.update(part for part in re.split(r"[^a-z]+", (name or "").lower()) if part)
    return {word for word in words if len(word) >= 4}


def password_problems(password: str, *, email: str | None = None, names: tuple[str | None, ...] = ()) -> list[str]:
    """Every reason this password is not acceptable, in plain words. Empty when it is acceptable."""
    problems: list[str] = []
    if not isinstance(password, str):
        return ["The password must be text."]
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"The password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"The password must be at most {MAX_PASSWORD_LENGTH} characters.")
    if password != password.strip() or "\x00" in password:
        problems.append("The password must not start or end with a space or contain a null character.")
    if len(set(password.lower())) < _FEW:
        problems.append("The password uses too few different characters.")
    if _has_sequence(password.lower()):
        problems.append("The password contains a run of consecutive letters, digits or keys.")
    if _is_common(password):
        problems.append("The password is too common. Use a few unrelated words instead.")
    lowered = password.lower()
    if any(word in lowered for word in _personal_words(email, names)):
        problems.append("The password must not contain the email name or the name of the person.")
    return problems


def refusal_message(problems: list[str]) -> str:
    """One short sentence for an API answer: the first reason. The web app shows an API message only when it is
    short and plain (under 160 characters), so a long list would be replaced by a generic failure."""
    return "Password not accepted. " + (problems[0] if problems else "")


def require_acceptable_password(password: str, *, email: str | None = None, names: tuple[str | None, ...] = ()) -> None:
    """Raise ``ValueError`` (message safe to show) when the password is not acceptable."""
    problems = password_problems(password, email=email, names=names)
    if problems:
        raise ValueError(" ".join(problems))
