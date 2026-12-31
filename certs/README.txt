Place European Root Certificates (ERCA) here.

G1 (Annex 1B, RSA 1024-bit):
  - EC_PK.bin: raw KID(8) + n(128) + e(8) = 144 bytes
  - EC_PK.pem: custom "BEGIN ERCA PK" base64 encoding of the same key

G2 (Annex 1C, brainpoolP256r1 ECDSA):
  - Place a raw uncompressed EC point (65 bytes: 0x04 || x || y)
    as e.g. ERCA2_PK.bin
  - Or a DER-encoded SubjectPublicKeyInfo as .pem/.der

The ERCA-2 public key is published by the EU JRC Digital Tachograph team
at https://dtc.jrc.ec.europa.eu/

revoked_certificates.json is not a trust anchor: it is the program's copy of the
certificates the JRC publishes as revoked (generation 1 and 2), with the page it
was read from and the day it was read. The JRC gives no date of revocation, and
the ERCA publishes no CRL or OCSP (Certificate Policy v1.0, 4.1.10 and 7.2).
The copy is renewed at every release with scripts/update_revoked_certificates.py;
nothing is looked up while the program runs.

ERCA link certificates (old root -> new root, CVC 0x7F21) can be placed here
as .bin files next to the root they chain from. A link is trusted only when
its signature verifies under a root already in this directory; its key is then
registered under the new root's reference (CHR).

A root given as a certificate (CVC 0x7F21) is trusted only if it is what
Annex 1C Appendix 11 says an ERCA certificate is: it carries every mandatory
field (CPI 00, CAR, CHA, CHR, effective and expiration date), states the
European root CA (equipment type 13) as its role and is signed by its own key.
A link certificate needs the mandatory fields and a signature that verifies
under a root already trusted. One that is not is ignored, with a line in the
log. The dates are judged at the date of the download being checked (never at
today's date): a root that had expired, or had not started, when the download
was signed does not anchor it; a download with no usable date is not judged on
expiry. A raw point or a SubjectPublicKeyInfo has no such fields and is used as
before.
