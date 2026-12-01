"""Decode and sanitize contributor captures; no PowerFactory import or writes."""
import copy
import hashlib
import json
import base64
import re


def sanitize(value):
    if isinstance(value, dict):
        return {key: sanitize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        value = re.sub(r"(\\+)[A-Za-z0-9_-]+\.IntUser", r"\g<1><user>.IntUser", value)
        value = re.sub(r'(\\+(?:Users|Studenten)\\+)[^\\"\s]+', r"\g<1><user>", value)
        return re.sub(r"(\\{2,})[A-Za-z0-9_-]+(?=\\+EES\\)", r"\g<1><lab-host>", value)
    return value


def first_response(text):
    text = text.lstrip()
    response, end = json.JSONDecoder().raw_decode(text)
    tail = text[end:].strip()
    if tail:
        wrapper = json.loads(tail)
        if json.loads(wrapper["result"]) != response:
            raise ValueError("Saved response and wrapper disagree")
    if not isinstance(response, dict):
        raise ValueError("Expected a response object")
    return response


def decode_capture(capture, source_sha256):
    saved = capture["raw_saved_tool_outputs"]
    if set(saved) != {"preview", "creation", "new_type_readback"}:
        raise ValueError("Expected exactly three saved responses")
    result = sanitize(copy.deepcopy(capture))
    result["supplied_json_sha256"] = source_sha256
    result["archive_transformation"] = (
        "Base64 decoded to readable sanitized UTF-8 and parsed responses; user/share/host "
        "paths replaced with placeholders. Original hashes are historical, not sanitized-byte hashes. "
        "Verification summaries are compiled claims; capture gaps remain disclosed.")
    for key, original in saved.items():
        raw = base64.b64decode(original["payload_base64"], validate=True)
        text = raw.decode("utf-8-sig")
        response = first_response(text)
        clean_text = sanitize(text)
        clean_response = sanitize(response)
        if first_response(clean_text) != clean_response:
            raise ValueError("Sanitization changed response structure")
        result["raw_saved_tool_outputs"][key] = dict(
            source_path=sanitize(original["source_path"]),
            original_decoded_bytes_sha256=hashlib.sha256(raw).hexdigest(),
            decoded_utf8=clean_text, response=clean_response)
    return result
