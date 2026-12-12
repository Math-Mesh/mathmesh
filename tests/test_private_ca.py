"""Private trust must be explicit, scoped and validated before any request."""

import os
import ssl
import subprocess
import sys
from pathlib import Path

import pytest

from mathmesh_sdk import AgentClient, _private_context
from scripts.qualify_tls import make_keys


@pytest.fixture
def pem(tmp_path):
    return make_keys(tmp_path)[1]


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        "invalid",
        123,
        b"raw",
        "x" * 8193,
        "é",
        "-----BEGIN CERTIFICATE-----\n!\n-----END CERTIFICATE-----",
    ],
)
def test_reject_invalid_ca(invalid):
    with pytest.raises(ValueError, match="single PEM CA"):
        AgentClient("https://pilot.example", ca_pem=invalid)


def test_no_bundles_trailing_data_or_server_certificates(pem, tmp_path):
    for invalid in [pem + pem, pem + "more", "extra" + pem, (tmp_path / "local.pem").read_text()]:
        with pytest.raises(ValueError, match="single PEM CA"):
            AgentClient("https://pilot.example", ca_pem=invalid)


def test_https_only_even_on_loopback(pem):
    with pytest.raises(ValueError, match="requires HTTPS"):
        AgentClient("http://localhost:8080", ca_pem=pem)


def test_scoped_trust_and_hostname_checks(pem):
    context = _private_context(pem.replace("\n", "\r\n"))
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert context.cert_store_stats()["x509"] == 1
    assert context.get_ca_certs(binary_form=True) == [ssl.PEM_cert_to_DER_cert(pem)]
    assert AgentClient("https://pilot.example")._opener.ca_pem is None


def test_mcp_configuration_error_is_sanitized():
    env = {"MATHMESH_AGENT_TOKEN": os.urandom(24).hex(), "MATHMESH_CA_PEM": "invalid-private-value"}
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[1] / "mathmesh_mcp.py"),
            "--origin",
            "https://pilot.example",
        ],
        env=env,
        capture_output=True,
        text=True,
        input="",
        timeout=10,
    )
    assert result.returncode == 2 and not result.stdout
    assert "Invalid bridge configuration" in result.stderr
    assert all(value not in result.stderr for value in env.values())
