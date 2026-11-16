import re
from pathlib import Path

from cryptography import x509

SERVER_ROOT = Path(__file__).resolve().parents[3]
REPOSITORY_ROOT = SERVER_ROOT.parents[1]
BUNDLE = SERVER_ROOT / "certs" / "rds-global-bundle.pem"
IMAGE_PATH = "/etc/motionile/certs/rds-global-bundle.pem"


def test_the_vendored_bundle_holds_only_self_signed_amazon_rds_roots() -> None:
    certificates = x509.load_pem_x509_certificates(BUNDLE.read_bytes())

    assert len(certificates) >= 20
    for certificate in certificates:
        assert certificate.subject == certificate.issuer
        organization = certificate.subject.get_attributes_for_oid(x509.NameOID.ORGANIZATIONAL_UNIT_NAME)
        assert [attribute.value for attribute in organization] == ["Amazon RDS"]


def test_both_images_carry_the_bundle_where_opentofu_points_database_ca_cert_path() -> None:
    dockerfile = (SERVER_ROOT / "Dockerfile").read_text(encoding="utf-8")
    environment = (REPOSITORY_ROOT / "infra" / "aws" / "modules" / "environment" / "main.tf").read_text(
        encoding="utf-8"
    )

    stages = re.split(r"^FROM ", dockerfile, flags=re.MULTILINE)
    final = {stage.split()[2]: stage for stage in stages if " AS " in stage.splitlines()[0]}
    for name in ("api", "worker"):
        assert f"COPY --chmod=0444 certs/rds-global-bundle.pem {IMAGE_PATH}" in final[name], name
    assert f'rds_ca_bundle_path                = "{IMAGE_PATH}"' in environment
    assert "var.enable_rds ? { DATABASE_CA_CERT_PATH = local.rds_ca_bundle_path } : {}" in environment
