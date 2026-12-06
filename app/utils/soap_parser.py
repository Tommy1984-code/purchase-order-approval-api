from xml.etree import ElementTree

from defusedxml import ElementTree as DefusedElementTree

from app.core.exceptions import NavResponseError

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
NAV_ERROR_NS = "urn:microsoft-dynamics-schemas/error"

ElementTree.register_namespace("soap", SOAP_NS)


class SoapFault(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)

    def __str__(self) -> str:
        return f"{self.code}: {self.message}" if self.code else self.message


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def build_soap_envelope(
    namespace: str,
    operation: str,
    parameters: list[tuple[str, str | int]],
) -> bytes:
    ElementTree.register_namespace("", namespace)
    envelope = ElementTree.Element(f"{{{SOAP_NS}}}Envelope")
    body = ElementTree.SubElement(envelope, f"{{{SOAP_NS}}}Body")
    operation_element = ElementTree.SubElement(body, f"{{{namespace}}}{operation}")

    for name, value in parameters:
        parameter = ElementTree.SubElement(operation_element, f"{{{namespace}}}{name}")
        parameter.text = str(value)

    return ElementTree.tostring(envelope, encoding="utf-8", xml_declaration=True)


def _fault_details(fault: ElementTree.Element) -> tuple[str, str]:
    code = ""
    message = ""

    for child in fault:
        name = local_name(child.tag)
        if name == "faultcode":
            code = child.text or ""
        elif name == "faultstring":
            message = child.text or ""
        elif name == "detail" and not message:
            for detail_child in child.iter():
                if detail_child.text and detail_child.text.strip():
                    message = detail_child.text.strip()
                    break

    return code, message or "Upstream SOAP fault"


def parse_soap_response(payload: bytes | str) -> str:
    if isinstance(payload, str):
        data = payload.lstrip("\ufeff").encode("utf-8")
    else:
        data = payload.lstrip(b"\xef\xbb\xbf")

    try:
        root = DefusedElementTree.fromstring(data)
    except Exception as exc:
        raise NavResponseError("Received malformed XML") from exc

    body = next((element for element in root.iter() if local_name(element.tag) == "Body"), None)
    if body is None:
        raise NavResponseError("The response did not contain a SOAP Body")

    fault = next((element for element in body if local_name(element.tag) == "Fault"), None)
    if fault is not None:
        code, message = _fault_details(fault)
        raise SoapFault(code, message)

    result = next(
        (element for element in body if local_name(element.tag).endswith("_Result")),
        None,
    )
    if result is None:
        raise NavResponseError("The response did not contain a result element")

    return_value = next(
        (element for element in result if local_name(element.tag) == "return_value"),
        None,
    )
    if return_value is None:
        raise NavResponseError("The response did not contain a return_value element")

    return return_value.text or ""
