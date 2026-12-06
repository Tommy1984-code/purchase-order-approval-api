from xml.etree import ElementTree

import pytest

from app.core.exceptions import NavResponseError
from app.utils.soap_parser import SoapFault, build_soap_envelope, parse_soap_response
from tests.test_nav_soap_client import NAMESPACE, envelope, fault_envelope


def test_envelope_uses_namespace_and_exact_parameter_names() -> None:
    payload = build_soap_envelope(
        NAMESPACE,
        "GetOrderLineAPI",
        [("orderNo", "19PO-000351"), ("lineIndex", 2)],
    )

    text = payload.decode()
    assert text.startswith("<?xml version='1.0' encoding='utf-8'?>")
    assert f'xmlns="{NAMESPACE}"' in text
    assert 'xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"' in text
    assert "<orderNo>19PO-000351</orderNo>" in text
    assert "<lineIndex>2</lineIndex>" in text
    assert "<order_no>" not in text

    body = ElementTree.fromstring(payload)
    operation = list(list(body)[0])[0]
    assert operation.tag == f"{{{NAMESPACE}}}GetOrderLineAPI"


def test_envelope_escapes_untrusted_values() -> None:
    payload = build_soap_envelope(NAMESPACE, "GetOrderLineCount", [("orderNo", 'A&B<"C">')])

    text = payload.decode()
    assert "A&amp;B&lt;" in text
    assert "A&B<" not in text


def test_parse_returns_plain_text() -> None:
    assert parse_soap_response(envelope("GetPendingApprovalsCount", "7")) == "7"


def test_parse_handles_utf8_bom_in_bytes() -> None:
    payload = b"\xef\xbb\xbf" + envelope("GetPendingApprovalsCount", "7")

    assert parse_soap_response(payload) == "7"


def test_parse_handles_bom_in_string() -> None:
    payload = "\ufeff" + envelope("GetPendingApprovalsCount", "7").decode()

    assert parse_soap_response(payload) == "7"


def test_parse_handles_empty_return_value() -> None:
    payload = (
        f'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        f'<soap:Body><GetPendingApprovalsCount_Result xmlns="{NAMESPACE}">'
        "<return_value></return_value></GetPendingApprovalsCount_Result>"
        "</soap:Body></soap:Envelope>"
    )

    assert parse_soap_response(payload) == ""


def test_parse_extracts_fault_code_and_message() -> None:
    with pytest.raises(SoapFault) as exc_info:
        parse_soap_response(
            fault_envelope("Parameter orderNo in method GetOrderLineCount is null!")
        )

    assert exc_info.value.code == "soap:Server"
    assert "orderNo" in exc_info.value.message
    assert str(exc_info.value).startswith("soap:Server: ")


def test_parse_falls_back_to_fault_detail() -> None:
    payload = (
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body><soap:Fault>"
        "<faultcode>soap:Client</faultcode>"
        "<detail><Message>Invalid request</Message></detail>"
        "</soap:Fault></soap:Body></soap:Envelope>"
    )

    with pytest.raises(SoapFault) as exc_info:
        parse_soap_response(payload)

    assert exc_info.value.message == "Invalid request"


def test_parse_rejects_malformed_xml() -> None:
    with pytest.raises(NavResponseError):
        parse_soap_response(b"<not-xml")


def test_parse_rejects_missing_body() -> None:
    with pytest.raises(NavResponseError):
        parse_soap_response(b"<root></root>")


def test_parse_rejects_missing_result() -> None:
    payload = (
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body></soap:Body></soap:Envelope>"
    )

    with pytest.raises(NavResponseError):
        parse_soap_response(payload)


def test_parse_rejects_missing_return_value() -> None:
    payload = (
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        f'<soap:Body><GetPendingApprovalsCount_Result xmlns="{NAMESPACE}"/>'
        "</soap:Body></soap:Envelope>"
    )

    with pytest.raises(NavResponseError):
        parse_soap_response(payload)
