import json
import unittest

import sippulse


class SIPPulseTests(unittest.TestCase):
    def test_default_ports(self) -> None:
        self.assertEqual(sippulse.default_port("udp"), 5060)
        self.assertEqual(sippulse.default_port("tcp"), 5060)
        self.assertEqual(sippulse.default_port("tls"), 5061)

    def test_parse_status_line(self) -> None:
        code, reason = sippulse.parse_status_line(b"SIP/2.0 200 OK\r\nVia: SIP/2.0/UDP example\r\n")

        self.assertEqual(code, 200)
        self.assertEqual(reason, "OK")

    def test_parse_status_line_missing_sip_response(self) -> None:
        code, reason = sippulse.parse_status_line(b"HTTP/1.1 200 OK\r\n")

        self.assertIsNone(code)
        self.assertIsNone(reason)

    def test_build_options_request_contains_required_headers(self) -> None:
        request = sippulse.build_options_request(
            host="sip.example.com",
            port=5060,
            transport="udp",
            from_uri="sip:probe@localhost",
            to_uri="sip:sip.example.com",
            local_ip="192.0.2.10",
            local_port=50000,
        ).decode("utf-8")

        self.assertIn("OPTIONS sip:sip.example.com SIP/2.0\r\n", request)
        self.assertIn("Via: SIP/2.0/UDP 192.0.2.10:50000;branch=z9hG4bK-", request)
        self.assertIn("From: <sip:probe@localhost>;tag=tag-", request)
        self.assertIn("To: <sip:sip.example.com>\r\n", request)
        self.assertIn("Content-Length: 0\r\n\r\n", request)

    def test_probe_result_json_contract(self) -> None:
        result = sippulse.ProbeResult(
            target="sip.example.com:5060",
            transport="udp",
            response_code=200,
            response_reason="OK",
            response_time_ms=12.345,
            success=True,
            error=None,
            timeout_layer=None,
        )

        payload = json.loads(result.to_json())

        self.assertEqual(payload["target"], "sip.example.com:5060")
        self.assertEqual(payload["transport"], "udp")
        self.assertEqual(payload["response_code"], 200)
        self.assertTrue(payload["success"])


if __name__ == "__main__":
    unittest.main()
