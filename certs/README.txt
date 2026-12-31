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

A CVC (0x7F21) placed here is trusted as a root only if it is one: it has the
card certificate profile (profile identifier 00, CAR, CHA, CHR, effective and
expiry dates), its CHA states the European root CA (equipment type 13), a root
is signed by its own key, and it is valid when the file being checked was
signed (the date in the file, not today's). The ones that are not are left out
and listed in the file's "trust_store_problems". The ERCA Gen2 root shipped in
this directory meets this (and the 250 Member State CA certificates the JRC
publishes all carry the profile elements). A raw EC point or a
SubjectPublicKeyInfo has none of these fields and is used as before.
