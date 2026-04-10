# SIPPulse

SIPPulse is a lightweight Python CLI tool for sending a SIP `OPTIONS` probe to a target endpoint and reporting the result as JSON.

This project is intentionally scoped for a simple availability/latency check, not a full SIP stack.

## Why This Exists

This was built because I could not find a simple SIP `OPTIONS` ping tool that also supports TLS in the same minimal CLI workflow.

## MVP Goals

- Send a SIP `OPTIONS` request to a destination endpoint.
- Support transports:
  - `udp` (clear)
  - `tcp` (clear)
  - `tls` (encrypted over TCP)
- Measure request/response round-trip time in milliseconds.
- Parse and return the SIP response status code.
- Output a single JSON bundle to stdout.

## Non-Goals (Initial Version)

- SIP registration, authentication, dialogs, or call flows.
- SDP/media negotiation.
- Retransmit logic beyond basic timeout handling.
- Full RFC-complete SIP parser.

## CLI Interface

```bash
python sippulse.py \
  --host sip.example.com \
  --port 5060 \
  --transport udp \
  --from-uri sip:probe@localhost \
  --to-uri sip:sip.example.com \
  --timeout-ms 2000
```

### Required Arguments

- `--host`: Destination host/IP.
- `--transport`: One of `udp`, `tcp`, `tls`.

### Optional Arguments

- `--port`: Destination port.
  - Defaults:
    - `5060` for `udp`/`tcp`
    - `5061` for `tls`
- `--from-uri`: SIP URI used in `From` header (default: `sip:probe@localhost`).
- `--to-uri`: SIP URI used in `To` header (default: `sip:<host>`).
- `--timeout-ms`: Response timeout in milliseconds (default: `2000`).
- `-insecure`, `--insecure`: For TLS only; skip certificate validation (useful for lab/test systems).

## SIP Message Behavior (MVP)

The tool will build a minimal hard-coded SIP `OPTIONS` template and populate dynamic values:

- `Via` branch
- `Call-ID`
- `CSeq`
- `From` tag
- `Max-Forwards`
- `Contact`
- `Content-Length: 0`

A successful probe is any valid SIP response line received before timeout.

## JSON Output Contract

Output will be a single JSON object:

```json
{
  "target": "sip.example.com:5060",
  "transport": "udp",
  "response_code": 200,
  "response_reason": "OK",
  "response_time_ms": 34.7,
  "success": true,
  "error": null,
  "timeout_layer": null
}
```

### Failure Example

```json
{
  "target": "sip.example.com:5061",
  "transport": "tls",
  "response_code": null,
  "response_reason": null,
  "response_time_ms": null,
  "success": false,
  "error": "timeout_network",
  "timeout_layer": "network"
}
```

Timeout classification values:

- `timeout_network`: timeout before transport/session was established (for example TCP connect timeout).
- `timeout_application`: transport connected but no SIP response before timeout.
- `timeout_unknown`: timeout happened but cannot be cleanly attributed (typically UDP).

## Exit Code Behavior

- `0`: Probe completed and a SIP response was received.
- `1`: Probe failed (timeout, network error, TLS handshake failure, parse error).

## Usage Examples

### UDP

```bash
python sippulse.py --host 198.51.100.10 --transport udp
```

### TCP

```bash
python sippulse.py --host sip.example.com --transport tcp --port 5060
```

### TLS

```bash
python sippulse.py --host sip.example.com --transport tls --port 5061
```

### TLS (Lab/Test, No Cert Validation)

```bash
python sippulse.py --host 203.0.113.20 --transport tls --insecure
```

```bash
python sippulse.py --host 203.0.113.20 --transport tls -insecure
```

## Implementation Notes

- Uses Python standard library sockets + `ssl` (`sippulse.py`).
- Parses only SIP status line (`SIP/2.0 <code> <reason>`).
- Writes machine-friendly JSON only (stdout).

## Build A Standalone Linux Binary

Because this project only uses the Python standard library, it can be bundled into a single executable with PyInstaller.

Important: build the binary on Linux if the target machine is Linux. A macOS build will produce a macOS executable, not a Linux one.

### One-Time Build Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pyinstaller
```

### Build

```bash
./scripts/build-linux-binary.sh
```

This produces:

```bash
dist/sippulse
```

The output is a self-contained executable, so the Linux host does not need Python installed.

### Run The Binary

```bash
./dist/sippulse --host sip.example.com --transport udp
```

### Recommended Build Environment

Build on a Linux machine that is similar to, or older than, the production Linux host's glibc baseline. Good options:

- Build directly on the target Linux host.
- Build in a small Linux VM.
- Build in Docker using the same distro family as production.

### Notes

- The binary still relies on the host kernel and common libc compatibility, but not on a Python installation.
- TLS certificate validation will use the bundled Python/OpenSSL runtime behavior from the build environment.
- If you want fully reproducible builds in CI, add a Linux job that runs the same script below.
