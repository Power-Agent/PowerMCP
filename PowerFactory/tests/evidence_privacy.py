"""Structural redaction checks; never store real identities in a denylist."""
import re

_DIRECTORY = re.compile(r'[A-Z]:[\\/]+(?:Users|Studenten)[\\/]+(<[^<>\r\n]+>|[^\\/\s"\'<>]+)', re.I)
# A user folder on a network share, also behind a <host> or <lab-host> placeholder.
_UNC_DIRECTORY = re.compile(r'(?:\\{2,}|//)[^\\/\s"\'<>]*(?:<[^<>\r\n]+>)?[^\\/\s"\'<>]*'
                            r'(?:[\\/]+[^\\/\s"\'<>]+)*?[\\/]+(?:Users|Studenten)[\\/]+(<[^<>\r\n]+>|[^\\/\s"\'<>]+)', re.I)
# Project account names may contain spaces.
_PROJECT_USER = re.compile(r'[\\/]+(<[^<>\r\n]+>|[^\\/"\'<>\r\n]+?)\.IntUser\b', re.I)
# A UNC path may follow a JSON-escaped newline, tab or carriage return.
_UNC = re.compile(r'(?:(?<![A-Z0-9:>\\/])|(?<=\\[nrt]))(?:\\{2,}|//)(<[^<>\r\n]+>|[A-Z0-9][A-Z0-9._-]*)[\\/]+(<[^<>\r\n]+>|[A-Z0-9][A-Z0-9._$-]*)', re.I)


def unredacted_identities(data):
    """Return categories/line numbers only; do not leak the offending value into CI logs.

    This checks local-account/project/UNC structure, not arbitrary prose or secrets.
    Repeated separators cover Windows paths inside nested JSON client envelopes.
    """
    text = data.decode('utf-8-sig') if isinstance(data, bytes) else data
    # PowerShell JSON can encode apostrophes/quotes inside nested error strings.
    text = re.sub(r'\\+u0027', "'", text, flags=re.I)
    text = re.sub(r'\\+u0022', '"', text, flags=re.I)
    found = []
    for kind, pattern in (('user directory', _DIRECTORY), ('user directory', _UNC_DIRECTORY),
                          ('project user', _PROJECT_USER), ('UNC host', _UNC)):
        for match in pattern.finditer(text):
            value = match.group(1).casefold()
            if kind == 'UNC host':
                share = match.group(2).casefold()
                if value.endswith(('.intuser', '.intprjfolder')):
                    continue  # Native object paths/fragments are not UNC hosts.
                if value == 'lib.intlibrary' and share == 'dynamics':
                    continue  # Exact global native library root, not a network host.
                if value in ('<lab-host>', '<host>') or (value == '<user>' and share.endswith('.intprj')):
                    continue
            elif value == '<user>':
                continue
            found.append((kind, text.count('\n', 0, match.start()) + 1))
    return found


def assert_sanitized_evidence(testcase, data):
    testcase.assertEqual(unredacted_identities(data), [], 'Unredacted local identity structure in evidence')
