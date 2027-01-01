"""Digital signature validator for tachograph certificate chains. Verifies ERCA/MSCA certificate hierarchies using ECDSA public key cryptography."""
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa, ec
from cryptography.exceptions import InvalidSignature
import datetime
import logging
import os

from core.crypto import chain_rules
from core.crypto.chain_rules import (
    authority_problem, cvc_profile_problems, expected_roles, g1_clear_car_problem, g1_fields, issuer_problem,
    judge_undated, role_problem, role_report)
from core.crypto import revocation
from core.utils.constants import looks_like_g2_certificate


def _get_tbs_bytes(cert):
    """Safe accessor for x509.Certificate.to-be-signed bytes.
    
    tbs_certificate_bytes was removed in cryptography >= 43.0.
    Falls back to re-encoding when the attribute is absent.
    """
    tbs = getattr(cert, "tbs_certificate_bytes", None)
    if tbs is not None:
        return tbs
    try:
        return cert.tbs_precertificate_bytes
    except AttributeError:
        return cert.public_bytes(serialization.Encoding.DER)


class SignatureValidator:
    """
    Validates digital signatures for Tachograph files (Annex 1B/1C).
    Supports RSA (G1/G2) and ECDSA (G2).
    Implements Certification Chain validation: ERCA -> MSCA -> Card/VU.
    """

    def __init__(self, certs_dir=None, revocation_list=None):
        # Console configuration belongs to the embedding application: the
        # validator only emits records. A private StreamHandler here wrote every
        # event twice (once through it, once through the root handler the host
        # configured) and, being pinned at INFO, ignored ``--quiet`` entirely.
        self.logger = logging.getLogger("SignatureValidator")
        # The validator owns no console handler at all (CLI-LOG-NOISE /
        # CRYPTO-LOG): installing one "only when nothing else has" is still
        # order-dependent — a later ``logging.basicConfig`` adds a root handler
        # while this private one, pinned at INFO, keeps printing each record a
        # second time and ignoring ``--quiet``. Emitting records only leaves
        # both the destination and the verbosity with the host application.

        self.certs_dir = certs_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "certs")
        self.root_certificates = {} # Map of KeyID -> Certificate
        self.msca_certificates = {} # Cache for MSCA certs found in the file
        self.last_chain_temporal_validity = {}
        # Generation ("G1"/"G2") of the chain the last validate_tacho_chain() call
        # actually validated, so consumers attribute per-generation trust to the
        # real chain rather than to the raw certificate's leading byte.
        self.last_chain_generation = None
        #: Issuer/role problems and stated roles of the last chain (F04).
        self.last_chain_problems = []
        self.last_chain_roles = {}
        #: Certificates of the last chain that the built-in list of revoked
        #: certificates names (core.crypto.revocation); a match never changes
        #: the chain's own result, the caller decides what it means.
        self.last_chain_revoked = []
        #: Profile problems of the certificates of the last chain (B2): a
        #: certificate missing a mandatory element is reported, not rejected.
        self.last_chain_profile_problems = []
        #: Roots of ``certs/`` that were not trusted, by CHR, and why (B4).
        self.root_problems = {}
        # The program's own list, whatever folder of roots is trusted: a test
        # or an embedding that replaces the roots does not drop the revocations.
        self.revocation_list = revocation_list or revocation.default_list()
        self._chain_holder = "card"
        
        self._load_root_certificates()

    def _load_root_certificates(self):
        """Loads ERCA certificates from the certs directory."""
        if not os.path.isdir(self.certs_dir):
            self.logger.warning(
                "ERCA certificates directory '%s' is unavailable; using an empty "
                "root store. Chain validations requiring an ERCA root cannot be "
                "verified.", self.certs_dir)
            return
        for filename in os.listdir(self.certs_dir):
            if not os.path.isfile(os.path.join(self.certs_dir, filename)):
                continue
            if filename.endswith(".bin"):
                # Raw ERCA PK material:
                #   G1 RSA: KID(8) + n(128) + e(8) = 144, or n(128) + e(8) = 136
                #   G2 EC:  uncompressed point = 65 (256-bit), 97 (384),
                #           129 (brainpoolP512r1), 133 (NIST P-521)
                #   CVC:   0x7F21 container (variable length, ≥ 100 bytes)
                try:
                    with open(os.path.join(self.certs_dir, filename), "rb") as f:
                        raw = f.read()
                    if len(raw) in (65, 97, 129, 133, 136, 144) or (
                        len(raw) >= 100 and raw[0] == 0x7F):
                        self.root_certificates[f"ERCA_RAW_{filename}"] = raw
                        self.logger.info("Loaded raw ERCA PK material (%d bytes) from %s",
                                       len(raw), filename)
                except OSError as exc:
                    self.logger.debug("Could not read %s: %s", filename, exc)
                continue
            if filename.endswith(".der"):
                # DER material, documented in certs/README.txt next to the PEM
                # form: either an X.509 certificate or a bare
                # SubjectPublicKeyInfo. The extension used to fall through both
                # branches below and be ignored without a word.
                try:
                    with open(os.path.join(self.certs_dir, filename), "rb") as f:
                        der_data = f.read()
                    try:
                        cert = x509.load_der_x509_certificate(der_data)
                        key = cert.subject.rfc4514_string()
                        self.root_certificates[key] = cert
                        self.logger.info("Loaded Root Certificate (DER X509): %s", key)
                    except Exception:
                        pub_key = serialization.load_der_public_key(der_data)
                        self.root_certificates[filename] = pub_key
                        self.logger.info("Loaded Root Public Key (DER): %s", filename)
                except Exception as e:
                    self.logger.error("Failed to load cert %s: %s", filename, e)
                continue
            if filename.endswith(".pem") or filename.endswith(".cer"):
                try:
                    path = os.path.join(self.certs_dir, filename)
                    with open(path, "rb") as f:
                        cert_data = f.read()
                        
                        # Handle JRC custom PEM format
                        if b"BEGIN ERCA PK" in cert_data:
                            lines = cert_data.decode().splitlines()
                            base64_data = "".join([line for line in lines if not line.startswith("---")])
                            # ``serialization`` is imported at module level; re-importing
                            # it here would make the name function-local and break the
                            # generic PEM/DER branch below with UnboundLocalError.
                            import base64
                            # In G1, EC_PK is usually a raw RSA public key modulus + exponent
                            # but JRC provides it in a custom base64 wrap
                            # For simplicity, if we can't load as X509, we'll store as raw
                            try:
                                # Try as PEM first
                                pem_data = f"-----BEGIN PUBLIC KEY-----\n{base64_data}\n-----END PUBLIC KEY-----".encode()
                                pub_key = serialization.load_pem_public_key(pem_data)
                                self.root_certificates["ERCA_G1"] = pub_key
                                self.logger.info("Loaded Root Public Key (G1) from JRC format")
                            except Exception:
                                # JRC ERCA PK files (e.g. EC_PK) hold a raw EC point, not a
                                # standard SubjectPublicKeyInfo. Store the decoded bytes as
                                # raw key material rather than falling through to the generic
                                # X.509/PEM loaders (which would log a misleading error).
                                try:
                                    self.root_certificates[f"ERCA_RAW_{filename}"] = base64.b64decode(base64_data)
                                    self.logger.debug("Stored raw ERCA PK material from %s", filename)
                                except Exception as exc:
                                    self.logger.debug("Could not decode ERCA PK %s: %s", filename, exc)
                            continue

                        # Handle CVC certificate in PEM wrapping
                        # ("-----BEGIN CERTIFICATE-----" with CVC base64 content).
                        if b"BEGIN CERTIFICATE" in cert_data:
                            import base64
                            lines = cert_data.decode().splitlines()
                            b64 = "".join(
                                line for line in lines
                                if not line.startswith("---"))
                            try:
                                raw = base64.b64decode(b64)
                            except Exception:
                                raw = None
                            if raw and len(raw) >= 100 and raw[0] == 0x7F:
                                self.root_certificates[f"ERCA_CVC_{filename}"] = raw
                                self.logger.info(
                                    "Loaded CVC ERCA certificate (%d bytes) from %s",
                                    len(raw), filename)
                                continue

                        # Try to load as X.509
                        try:
                            cert = x509.load_pem_x509_certificate(cert_data)
                            key = cert.subject.rfc4514_string()
                            self.root_certificates[key] = cert
                            self.logger.info(f"Loaded Root Certificate (X509): {key}")
                        except Exception:
                            # Not X.509 — may be a bare RSA public key (G1
                            # ERCA keys are often raw binary or PEM public keys).
                            pub_key = serialization.load_pem_public_key(cert_data)
                            self.root_certificates[filename] = pub_key
                            self.logger.info(f"Loaded Root Public Key: {filename}")
                except Exception as e:
                    self.logger.error(f"Failed to load cert {filename}: {e}")

    def _get_rsa_public_key(self, n_bytes, e_int=65537):
        """Constructs an RSA public key from modulus bytes."""
        n = int.from_bytes(n_bytes, 'big')
        public_numbers = rsa.RSAPublicNumbers(e_int, n)
        return public_numbers.public_key()

    def unwrap_g1_certificate(self, certificate, public_key, parent_label=""):
        """
        Unwraps a G1 certificate (Annex 1B, Appendix 11).
        The certificate is RSA encrypted with the parent's public key.

        ``parent_label`` names the candidate parent key in the diagnostic, so
        that walking several ERCA roots (``_g1_erca_keys``) states which attempt
        failed instead of repeating one anonymous line per root.
        """
        if len(certificate) != 128:
            return None
        
        try:
            # RSA recovery (no padding as per Annex 1B)
            # cryptography doesn't support raw RSA recovery easily for non-standard padding
            # We use the raw big-endian math: recovered = (cert ^ e) mod n
            n = public_key.public_numbers().n
            e = public_key.public_numbers().e
            c = int.from_bytes(certificate, 'big')
            m = pow(c, e, n)
            
            # Format to 128 bytes
            recovered = m.to_bytes(128, 'big')

            # ISO 9796-2 recovered block (Annex 1B Appendix 11):
            # 0x6A || C'[0:106] || SHA1(C')(20 bytes) || 0xBC
            # (the remaining 58 bytes of C' travel in clear after the signature)

            if recovered[0] != 0x6A or recovered[127] != 0xBC:
                self.logger.debug(
                    "G1 ISO 9796-2 trailer check failed%s",
                    f" under {parent_label}" if parent_label else "")
                return None
            
            return recovered
        except Exception as e:
            self.logger.error(f"G1 Unwrapping failed: {e}")
            return None

    def certificate_temporal_status(self, cert, verification_time=None):
        """Describe X.509 validity at ``verification_time`` without checking a signature."""
        not_after = getattr(cert, "not_valid_after_utc", None)
        not_before = getattr(cert, "not_valid_before_utc", None)
        if not_after is None or not_before is None:
            # Older cryptography: fall back to naive UTC.
            na = getattr(cert, "not_valid_after", None)
            nb = getattr(cert, "not_valid_before", None)
            if na is None or nb is None:
                return {"status": "unavailable", "valid_from": "", "valid_to": ""}
            not_after = na.replace(tzinfo=datetime.timezone.utc)
            not_before = nb.replace(tzinfo=datetime.timezone.utc)
        result = {
            "status": "not_checked",
            "valid_from": not_before.isoformat(),
            "valid_to": not_after.isoformat(),
        }
        if verification_time is None:
            # F04: no date in the file; a start after today is still judged.
            return judge_undated(result, not_before)
        if verification_time.tzinfo is None:
            verification_time = verification_time.replace(tzinfo=datetime.timezone.utc)
        else:
            verification_time = verification_time.astimezone(datetime.timezone.utc)
        if verification_time > not_after:
            result["status"] = "expired"
        elif verification_time < not_before:
            result["status"] = "not_yet_valid"
        else:
            result["status"] = "valid"
        return result

    def _certificate_is_valid_now(self, cert):
        """Compatibility helper for callers requiring a wall-clock decision."""
        return self.certificate_temporal_status(
            cert, datetime.datetime.now(datetime.timezone.utc))["status"] == "valid"

    def verify_certificate_chain(self, child_cert, parent_cert, check_expiry=True,
                                 verification_time=None):
        """Verify a certificate signature, optionally enforcing temporal validity.

        ``check_expiry`` retains its legacy wall-clock default for direct
        callers. DDD chain parsing explicitly disables it unless a meaningful
        ``verification_time`` is supplied. When enabled, the child's dates are
        evaluated at that time (or at the wall clock if it is omitted).
        """
        try:
            if check_expiry:
                when = verification_time or datetime.datetime.now(datetime.timezone.utc)
                temporal = self.certificate_temporal_status(child_cert, when)
                if temporal["status"] in ("expired", "not_yet_valid"):
                    self.logger.warning("Certificate temporal status: %s", temporal["status"])
                    return False

            # parent_cert may already be a bare PublicKey (G1)
            if isinstance(parent_cert, (rsa.RSAPublicKey, ec.EllipticCurvePublicKey)):
                parent_pubkey = parent_cert
            else:
                parent_pubkey = parent_cert.public_key()

            if isinstance(parent_pubkey, rsa.RSAPublicKey):
                # G1/G2 RSA validation (PKCS1v15 / ISO9796-2)
                self.logger.debug("Verifying RSA signature for %s (hash=%s)",
                                   child_cert.subject.rfc4514_string(),
                                   child_cert.signature_hash_algorithm)
                parent_pubkey.verify(
                    child_cert.signature,
                    _get_tbs_bytes(child_cert),
                    padding.PKCS1v15(),
                    child_cert.signature_hash_algorithm,
                )
            elif isinstance(parent_pubkey, ec.EllipticCurvePublicKey):
                # G2 ECDSA validation
                parent_pubkey.verify(
                    child_cert.signature,
                    _get_tbs_bytes(child_cert),
                    ec.ECDSA(child_cert.signature_hash_algorithm),
                )
            else:
                return False
            return True
        except InvalidSignature:
            self.logger.debug("InvalidSignature for %s", child_cert.subject.rfc4514_string())
            return False
        except Exception as e:
            self.logger.debug("Chain verification error for %s: %s",
                              getattr(child_cert, "subject", "?"), e)
            return False

    def validate_tacho_chain(self, card_cert_raw, msca_cert_raw, erca_key_id=None,
                             verification_time=None, holder="card"):
        """The chain check of :meth:`_validate_tacho_chain`, plus the revocation
        lookup: the certificates of the chain that the built-in list names are
        in ``last_chain_revoked``. The returned result is the chain's own."""
        self.last_chain_revoked = []
        result = self._validate_tacho_chain(
            card_cert_raw, msca_cert_raw, erca_key_id, verification_time, holder)
        try:
            self.last_chain_revoked = self._revoked_in_chain(
                card_cert_raw, msca_cert_raw, holder)
        except Exception:  # a lookup must never break a verification
            self.logger.debug("Revocation lookup failed", exc_info=True)
        return result

    def _revoked_in_chain(self, card_cert_raw, msca_cert_raw, holder="card"):
        """The certificates of the chain just checked that the list names."""
        generation = self.last_chain_generation
        if generation not in revocation.GENERATIONS or not self.revocation_list.available:
            return []
        label = "VU" if holder == "vu" else "card"
        references = []
        if generation == "G1":
            # Sn(128) || C'n(58) || CAR(8): the issuer's key identifier travels
            # in clear at the end of every generation-1 certificate.
            # The card certificate's CAR names the MSCA key (the MSCA certificate
            # is its holder); the MSCA certificate's CAR names the ERCA's.
            for where, cert, holder_cert in (
                    (f"issuer of the {label} certificate", card_cert_raw, msca_cert_raw),
                    ("issuer of the MSCA certificate", msca_cert_raw, None)):
                if cert and len(cert) == 194:
                    references.append((where, bytes(cert)[186:194], holder_cert))
        elif card_cert_raw[:1] == b"\x7f" and msca_cert_raw[:1] == b"\x7f":
            from core.crypto.vu_signature import parse_cvc
            card, msca = parse_cvc(card_cert_raw), parse_cvc(msca_cert_raw)
            if msca:
                references.append(("MSCA certificate", msca.get("chr"), msca_cert_raw))
                references.append(("issuer of the MSCA certificate", msca.get("car")))
            if card:
                references.append((f"issuer of the {label} certificate",
                                   card.get("car"), msca_cert_raw))
        return self.revocation_list.find(
            generation, references=references,
            certificates=[("MSCA certificate", msca_cert_raw),
                          (f"{label} certificate", card_cert_raw)])

    def _validate_tacho_chain(self, card_cert_raw, msca_cert_raw, erca_key_id=None,
                              verification_time=None, holder="card"):
        """
        Validates the full chain: ERCA -> MSCA -> Card.
        Returns (is_valid, card_public_key)

        *holder* is what the end certificate certifies: ``"card"`` or, for the
        certificates of a generation-1 vehicle-unit download, ``"vu"``. Its
        stated role (CHA) must match (core.crypto.chain_rules); a role or an
        issuer reference that does not match returns ``"Invalid Certificate
        Chain (<reason>)"`` and ``last_chain_problems`` lists the reasons.
        """
        self.last_chain_temporal_validity = {}
        self.last_chain_generation = None
        self.last_chain_problems = []
        self.last_chain_profile_problems = []
        self.last_chain_roles = {}
        self._chain_holder = holder
        if not card_cert_raw or not msca_cert_raw:
            self.logger.warning("Certificate chain is missing a card or MSCA certificate")
            return False, None

        # G2 certs are CVC (0x7F21) or DER X.509 (0x30 + long-form length); the
        # two-byte encoding marker — not the lone leading 0x30/0x7F — picks the
        # generation, because a G1 (ISO 9796-2 RSA) certificate may legitimately
        # start with either byte.
        if looks_like_g2_certificate(card_cert_raw):
            if verification_time is None:
                result = self._validate_g2_chain(card_cert_raw, msca_cert_raw)
            else:
                result = self._validate_g2_chain(
                    card_cert_raw, msca_cert_raw, verification_time)
            if result[0] is not False:
                self.last_chain_generation = "G2"
                return result
            # The generation-2 routing failed. A generation-1 certificate whose
            # unconstrained leading byte coincided with the 0x30/0x7F marker
            # would land here; retry as generation-1 and prefer a successful
            # recovery over the spurious generation-2 failure.
            g1_result = self._validate_g1_chain(
                card_cert_raw, msca_cert_raw, verification_time)
            if g1_result[0] is True:
                self.last_chain_generation = "G1"
                self.last_chain_profile_problems = []
                return g1_result
            self.last_chain_generation = "G2"
            return result
        self.last_chain_generation = "G1"
        return self._validate_g1_chain(card_cert_raw, msca_cert_raw, verification_time)

    def _g1_erca_key(self):
        """Return the first G1 ERCA root RSA public key, or ``None``.

        Compatibility accessor; chain validation uses :meth:`_g1_erca_keys` so
        that every published root is tried.
        """
        keys = self._g1_erca_keys()
        return keys[0] if keys else None

    def _g1_erca_keys(self):
        """Return every G1 ERCA root RSA public key from the loaded material.

        Accepts an X.509 certificate (whose public key is then used), an
        already-parsed RSAPublicKey, or raw JRC EC_PK bytes:
        KID(8) + n(128) + e(8) = 144 bytes, or n(128) + e(8) = 136 bytes.

        The store is filled in ``os.listdir`` order, which is not sorted, and
        several ERCA keys can legitimately coexist in ``certs/`` (a root
        rollover, or a stale key left beside the current one). Consuming only
        the first key made a genuine chain fail depending on directory order.
        """
        keys = []
        for material in self.root_certificates.values():
            if isinstance(material, x509.Certificate):
                # ``_load_root_certificates`` keeps a DER/PEM X.509 certificate
                # as the Certificate object (the G2 chain validator consumes it
                # whole); the anchorable material is its public key.
                material = material.public_key()
            if isinstance(material, rsa.RSAPublicKey):
                keys.append(material)
                continue
            if not isinstance(material, (bytes, bytearray)):
                continue
            if len(material) == 144:
                n = int.from_bytes(material[8:136], 'big')
                e = int.from_bytes(material[136:144], 'big')
            elif len(material) == 136:
                n = int.from_bytes(material[0:128], 'big')
                e = int.from_bytes(material[128:136], 'big')
            else:
                continue
            try:
                keys.append(rsa.RSAPublicNumbers(e, n).public_key())
            except ValueError as exc:
                self.logger.debug("Invalid raw ERCA PK material: %s", exc)
        return keys

    def _root_rejection(self, cvc, verification_time, label):
        """Why a generation-2 CVC of ``certs/`` cannot be a root or link, or
        ``None`` (B2/B4): a profile it does not have, a role other than the
        European root CA, or validity that does not cover the time the file
        was signed. Undated files only lose a root that has not started yet
        (:func:`cvc_temporal_status`)."""
        from core.crypto.vu_signature import cvc_temporal_status
        problems = chain_rules.root_problems(cvc, label)
        validity = cvc_temporal_status(cvc, verification_time)
        if validity["status"] in ("expired", "not_yet_valid"):
            problems.append(
                f"the {label} certificate is "
                + ("past its expiry date" if validity["status"] == "expired"
                   else "not yet valid") + " at the time of the file")
        return "; ".join(problems) or None

    def _register_cvc_roots(self, cvc_roots, result, verification_time=None):
        """Register ERCA-2 CVC keys under the CHR they certify.

        Only a certificate that is what a root is is registered (B2/B4): it
        has the card certificate profile and states the European root CA role,
        it is valid when the file was signed, and a root verifies under its
        own key (a link certificate under a root already trusted). The
        ones that are not are listed in ``self.root_problems`` by their CHR.

        A self-signed root (CAR == CHR) is registered under its own reference.
        A link certificate (e.g. ERCA (1) → ERCA (2), Annex 1C Appendix 11
        §9.1.1) carries the *new* root's key, signed by the *previous* root: it
        is registered under its CHR, and only once its signature verifies under
        a root already trusted. Keying it by its CAR — as before — filed the
        new key under the old root's reference, so MSCAs issued under the new
        root could never be anchored, and an unchained link certificate would
        have been trusted on sight. Links are resolved to a fixpoint, so a chain
        of them (1 → 2 → 3) works in any file order.
        """
        from core.crypto.vu_signature import cvc_public_key, verify_cvc_chain_link
        pending = []

        def _reject(cvc, reason):
            key = cvc.get("chr") or cvc.get("car") or "?"
            self.root_problems[key] = reason
            self.logger.warning("Root certificate %s not trusted: %s", key, reason)

        for cvc in cvc_roots:
            car, chr_ = cvc.get("car", ""), cvc.get("chr", "")
            reason = self._root_rejection(cvc, verification_time,
                                          "link" if chr_ and chr_ != car else "root")
            if reason:
                _reject(cvc, reason)
                continue
            if chr_ and chr_ != car:
                pending.append(cvc)
                continue
            pub, hash_algo = cvc_public_key(cvc)
            if pub is None:
                continue
            if not verify_cvc_chain_link(cvc, pub, hash_algo):
                _reject(cvc, "the root certificate is not signed by its own key")
                continue
            result[car] = (pub, hash_algo)
            self.logger.info("Registered G2 ERCA-2 CVC key (CAR=%s, curve=%s)",
                             car, pub.curve.name)
        progress = True
        while pending and progress:
            progress = False
            for cvc in list(pending):
                issuer = result.get(cvc["car"])
                if issuer is None:
                    continue
                pending.remove(cvc)
                progress = True
                pub, hash_algo = cvc_public_key(cvc)
                if pub is None or not verify_cvc_chain_link(cvc, *issuer):
                    self.logger.warning(
                        "ERCA-2 link certificate %s→%s does not verify; ignored",
                        cvc["car"], cvc["chr"])
                    _reject(cvc, "the link certificate is not signed by the root it names")
                    continue
                result.setdefault(cvc["chr"], (pub, hash_algo))
                self.logger.info("Registered G2 ERCA-2 link key (CHR=%s via CAR=%s, curve=%s)",
                                 cvc["chr"], cvc["car"], pub.curve.name)
        for cvc in pending:
            self.logger.warning(
                "ERCA-2 link certificate %s→%s has no trusted issuer; ignored",
                cvc["car"], cvc["chr"])
            _reject(cvc, "the link certificate has no trusted issuer")

    def _g2_erca_keys(self, verification_time=None):
        """Return a dict of CAR→(ECPublicKey, hash) for every G2 ERCA-2
        root key found in the loaded root material.

        ``verification_time`` is when the file was signed: a CVC root or link
        that is not valid then is left out (see :meth:`_register_cvc_roots`).

        Accepts:
          - An X.509 certificate (e.g. a DER/PEM CA certificate): its public
            key is used in place of the certificate.
          - An ``EllipticCurvePublicKey`` already parsed (e.g. from a
            DER/PEM SubjectPublicKeyInfo).
          - A CVC certificate (0x7F21) — the CAR is read from the cert.
          - Raw bytes that look like an uncompressed EC point: 65 bytes
            (brainpool/NIST 256), 97 (384), 129 (brainpoolP512r1),
            133 (NIST P-521).

        For parsed keys and raw points the real CAR (the JRC-published KID)
        is unknown, so a synthetic reference ``<sha256 prefix>:<curve name>``
        is used (:func:`core.crypto.vu_signature.is_synthetic_car`). Only
        these keys are tried one by one, and only when no key carries the
        MSCA's CAR (:func:`core.crypto.vu_signature.anchor_msca`).
        """
        import hashlib

        def _hash_for(key_size):
            return {256: hashes.SHA256, 384: hashes.SHA384,
                    512: hashes.SHA512, 521: hashes.SHA512}.get(key_size, hashes.SHA256)

        # Candidate curves per uncompressed-point length (Annex 1C Part B
        # allows both brainpool and NIST curves; 65/97 bytes are ambiguous).
        point_curves = {
            65: (ec.BrainpoolP256R1(), ec.SECP256R1()),
            97: (ec.BrainpoolP384R1(), ec.SECP384R1()),
            129: (ec.BrainpoolP512R1(),),
            133: (ec.SECP521R1(),),
        }

        result = {}
        cvc_roots = []
        self.root_problems = {}
        for material in self.root_certificates.values():
            if isinstance(material, x509.Certificate):
                # ``_load_root_certificates`` keeps a DER/PEM X.509 certificate
                # as the Certificate object (the G2 chain validator consumes it
                # whole); the anchorable material is its public key.
                material = material.public_key()
            if isinstance(material, ec.EllipticCurvePublicKey):
                encoded = material.public_bytes(
                    serialization.Encoding.X962,
                    serialization.PublicFormat.UncompressedPoint)
                car = hashlib.sha256(encoded).hexdigest()[:16]
                result[f"{car}:{material.curve.name}"] = (
                    material, _hash_for(material.curve.key_size))
                self.logger.info("Registered G2 ERCA-2 key (synthetic CAR=%s, curve=%s)",
                                 car, material.curve.name)
                continue
            if isinstance(material, (bytes, bytearray)):
                if material[0] == 0x7F and len(material) >= 100:
                    # CVC certificate: resolved after this loop, because a link
                    # certificate can only be trusted once its issuer is.
                    from core.crypto.vu_signature import parse_cvc
                    try:
                        cvc = parse_cvc(bytes(material))
                    except Exception as exc:
                        self.logger.debug("CVC ERCA key parse failed: %s", exc)
                        cvc = None
                    if cvc and cvc.get("public_point"):
                        cvc_roots.append(cvc)
                    continue
                for curve in point_curves.get(len(material), ()):
                    try:
                        pub = ec.EllipticCurvePublicKey.from_encoded_point(curve, bytes(material))
                    except (ValueError, TypeError):
                        continue  # point not on this candidate curve
                    car = hashlib.sha256(bytes(material)).hexdigest()[:16]
                    result[f"{car}:{curve.name}"] = (pub, _hash_for(curve.key_size))
                    self.logger.info("Registered G2 ERCA-2 raw key (synthetic CAR=%s, curve=%s)",
                                   car, curve.name)
        self._register_cvc_roots(cvc_roots, result, verification_time)
        return result

    def _g1_recover_key(self, cert_raw, parent_pubkey, parent_label=""):
        """Unwrap a 194-byte G1 certificate (Annex 1B Appendix 11) with the parent
        RSA key and rebuild the certified key.

        Layout: signature Sn(128) + remainder Cn'(58) + CAR(8).
        Recovered Sn = 0x6A || C'[0:106] || SHA1(C')(20) || 0xBC, where the full
        content C' (164 bytes) = CPI(1) CAR(8) CHA(7) EOV(4) CHR(8) n(128) e(8);
        the last 58 bytes of C' travel in clear as the remainder.

        Returns (public_key, content) on success, (None, None) on failure.
        """
        import hashlib
        if len(cert_raw) < 186:
            return None, None
        sig, remainder = cert_raw[:128], cert_raw[128:186]
        recovered = self.unwrap_g1_certificate(sig, parent_pubkey, parent_label)
        if recovered is None:
            return None, None
        content = recovered[1:107] + remainder
        digest = recovered[107:127]
        if hashlib.sha1(content).digest() != digest:
            self.logger.warning("G1 ISO 9796-2 SHA-1 digest mismatch")
            return None, None
        n = int.from_bytes(content[28:156], 'big')
        e = int.from_bytes(content[156:164], 'big')
        try:
            return rsa.RSAPublicNumbers(e, n).public_key(), content
        except ValueError as exc:
            self.logger.warning("G1 certified key is invalid: %s", exc)
            return None, None

    def _g1_certificate_temporal_status(self, content, verification_time=None):
        """End Of Validity of a recovered G1 certificate (Annex 1B App. 11).

        A generation-1 certificate states no start date: ``EOV`` is the only
        temporal fact it carries, at ``content[16:20]`` after CPI(1) CAR(8)
        CHA(7). Callers used to recover the content and drop it, so the report
        never showed a G1 certificate date at all.

        ``status`` follows :meth:`certificate_temporal_status`:
        ``not_checked`` when no verification time is supplied (a historic
        download is not judged against today's clock), ``expired``/``valid``
        otherwise.
        """
        if not content or len(content) < 20:
            return None
        eov = int.from_bytes(content[16:20], "big")
        if eov in (0, 0xFFFFFFFF):
            # The certificate states no end of validity (the vehicle-unit
            # certificates in the corpus carry 0xFFFFFFFF). Report nothing
            # rather than an entry that says nothing.
            return None
        valid_to = datetime.datetime.fromtimestamp(eov, datetime.timezone.utc)
        result = {"status": "not_checked", "valid_from": "",
                  "valid_to": valid_to.isoformat()}
        if verification_time is None:
            return result
        when = verification_time
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        result["status"] = "expired" if when > valid_to else "valid"
        return result

    def _validate_g1_chain(self, card_cert_raw, msca_cert_raw, verification_time=None):
        """G1 RSA-based chain validation (Annex 1B, Appendix 11).

        Full chain: the MSCA certificate is unwrapped with the ERCA root key,
        then the card certificate with the recovered MSCA key. Each unwrap
        checks the ISO 9796-2 trailer (0x6A … 0xBC) and the SHA-1 digest of the
        certificate content. Without the ERCA root key nothing can be verified
        (the MSCA public modulus only exists inside its ERCA-signed envelope).
        """
        try:
            erca_keys = self._g1_erca_keys()
            if not erca_keys:
                self.logger.warning("G1 ERCA root key not available — chain cannot be verified")
                return "Cannot Verify (Missing ERCA Root)", None

            msca_pub, msca_content = None, None
            for index, erca_pub in enumerate(erca_keys, start=1):
                msca_pub, msca_content = self._g1_recover_key(
                    msca_cert_raw, erca_pub,
                    parent_label=f"ERCA root {index}/{len(erca_keys)}")
                if msca_pub is not None:
                    break
            if msca_pub is None:
                self.logger.debug("G1 MSCA certificate unwrap FAILED under ERCA root")
                return False, None

            card_pub, card_content = self._g1_recover_key(card_cert_raw, msca_pub)
            if card_pub is None:
                self.logger.warning("G1 card certificate unwrap FAILED under MSCA key")
                return False, None

            # Issuer reference and role at each link (core.crypto.chain_rules).
            holder = getattr(self, "_chain_holder", "card")
            label = "VU" if holder == "vu" else "card"
            card_car, card_cha, _card_chr = g1_fields(card_content)
            _msca_car, msca_cha, msca_chr = g1_fields(msca_content)
            self.last_chain_roles = {"msca": role_report(msca_cha, 1),
                                     label.lower(): role_report(card_cha, 1)}
            problems = [p for p in (
                g1_clear_car_problem(msca_cert_raw, msca_content, "MSCA"),
                g1_clear_car_problem(card_cert_raw, card_content, label),
                issuer_problem(card_car, msca_chr, label, "MSCA"),
                role_problem(card_cha, 1, expected_roles("vu" if holder == "vu" else "card", 1), label),
                authority_problem(msca_cha, 1),
            ) if p]
            if problems:
                self.last_chain_problems = problems
                self.logger.warning("G1 certificate chain: %s", "; ".join(problems))
                return "Invalid Certificate Chain (" + "; ".join(problems) + ")", None

            # The recovered content carries the certificate dates (EOV). They
            # are reported, not judged: whether an expired G1 chain should fail
            # closed like the G2 one is a separate policy question.
            temporal = {}
            for role, content in (("msca", msca_content), ("card", card_content)):
                entry = self._g1_certificate_temporal_status(content, verification_time)
                if entry is not None:
                    temporal[role] = entry
            self.last_chain_temporal_validity = temporal
            self.logger.info("G1 certificate chain VERIFIED (ERCA→MSCA→card, ISO 9796-2 + SHA-1)")
            return True, card_pub

        except Exception as e:
            self.logger.error("G1 Chain validation failed: %s", e)
            return False, None

    def _validate_g2_chain(self, card_cert_raw, msca_cert_raw, verification_time=None):
        """G2 ECDSA-based chain validation (X.509 DER or CVC).

        When the certificates are CVC-encoded (starting with ``0x7F``), the
        MSCA→Card link is verified via :func:`core.crypto.vu_signature.verify_cvc_chain_link`.
        Without a G2 ERCA root key the ERCA→MSCA link cannot be anchored, so
        the chain is reported as *partial* rather than full.
        """
        # CVC path (0x7F21 containers — ISO 7816-8).
        if card_cert_raw[0] == 0x7F and msca_cert_raw[0] == 0x7F:
            return self._validate_g2_cvc_chain(card_cert_raw, msca_cert_raw, verification_time)

        # Standard X.509 DER path.
        try:
            card_cert = x509.load_der_x509_certificate(card_cert_raw)
            msca_cert = x509.load_der_x509_certificate(msca_cert_raw)
            self.last_chain_temporal_validity = {
                "card": self.certificate_temporal_status(card_cert, verification_time),
                "msca": self.certificate_temporal_status(msca_cert, verification_time),
            }
            check_temporal = verification_time is not None

            if not self.verify_certificate_chain(
                    card_cert, msca_cert, check_temporal, verification_time):
                return False, None

            msca_issuer = msca_cert.issuer.rfc4514_string()
            erca_cert = self.root_certificates.get(msca_issuer)

            if not erca_cert:
                return "Incomplete (Missing ERCA)", card_cert.public_key()

            self.last_chain_temporal_validity["erca"] = self.certificate_temporal_status(
                erca_cert, verification_time)
            if not self.verify_certificate_chain(
                    msca_cert, erca_cert, check_temporal, verification_time):
                return False, None
            if check_temporal and self.last_chain_temporal_validity["erca"]["status"] in (
                    "expired", "not_yet_valid"):
                return False, None

            return True, card_cert.public_key()
        except Exception:
            self.logger.debug("G2 chain validation error", exc_info=True)
            self.logger.warning("G2 certificate is not standard X.509 DER")
            return False, None

    def _validate_g2_cvc_chain(self, card_cert_raw, msca_cert_raw, verification_time=None):
        """Validate a G2 CVC certificate chain (ERCA→MSCA→Card).

        The card is trusted only when it is cryptographically anchored to a
        known ERCA-2 root: the MSCA certificate must verify against a root key
        from :meth:`_g2_erca_keys` **and** the card must be signed by that MSCA.
        An attacker can present a self-consistent MSCA→Card chain of their own
        making, so the MSCA→Card link alone proves nothing about trust.

        Returns ``(status, ec_public_key)``.  Only a fully anchored chain yields
        ``(True, card_pub)``.  Unanchored chains return an explicit non-verified
        status and ``None``:
          ``"Partial — MSCA→Card verified (no ERCA root)"``    — no root key loaded,
          ``"Partial — MSCA→Card verified (ERCA anchor FAILED)"`` — root(s) present but the MSCA is not
            anchored: the key under its CAR does not verify it (logged as a
            possible wrong trust-store key), or no key carries its CAR and no
            key without a real CAR verifies it,
          ``"Partial — MSCA→Card FAILED"``                     — card not signed by MSCA,
          or ``False`` on parse/curve failure.
        """
        from core.crypto.vu_signature import (
            anchor_msca, cvc_public_key, cvc_temporal_status, parse_cvc,
            verify_cvc_chain_link)

        try:
            card_cvc = parse_cvc(card_cert_raw)
            msca_cvc = parse_cvc(msca_cert_raw)
        except Exception as exc:
            self.logger.warning("G2 CVC parse failed: %s", exc)
            return False, None

        if card_cvc is None or msca_cvc is None:
            self.logger.warning("G2 CVC: missing card or MSCA certificate")
            return False, None

        self.last_chain_temporal_validity = {
            "card": cvc_temporal_status(card_cvc, verification_time),
            "msca": cvc_temporal_status(msca_cvc, verification_time),
        }

        msca_pub, msca_hash = cvc_public_key(msca_cvc)
        card_pub, _ = cvc_public_key(card_cvc)

        if msca_pub is None or card_pub is None:
            self.logger.warning("G2 CVC: could not extract public keys")
            return False, None

        # The profile of the two certificates (B2): one that lacks a mandatory
        # element is reported, the signature results stay what they are.
        self.last_chain_profile_problems = (
            cvc_profile_problems(msca_cvc, "MSCA") + cvc_profile_problems(card_cvc, "card"))
        if self.last_chain_profile_problems:
            self.logger.warning("G2 CVC certificate profile: %s",
                                "; ".join(self.last_chain_profile_problems))

        # Issuer reference and role at each link (core.crypto.chain_rules):
        # checked before the signature, a valid signature does not make a
        # certificate of another role or issuer the one the chain claims.
        self.last_chain_roles = {"msca": role_report(msca_cvc.get("cha"), 2),
                                 "card": role_report(card_cvc.get("cha"), 2)}
        problems = [p for p in (
            issuer_problem(card_cvc.get("car"), msca_cvc.get("chr"), "card", "MSCA"),
            # The chain ends in the CardSign certificate (C101): a signing role.
            role_problem(card_cvc.get("cha"), 2, expected_roles("card", 2), "card"),
            authority_problem(msca_cvc.get("cha"), 2),
        ) if p]
        if problems:
            self.last_chain_problems = problems
            self.logger.warning("G2 CVC certificate chain: %s", "; ".join(problems))
            return "Invalid Certificate Chain (" + "; ".join(problems) + ")", None

        if not verify_cvc_chain_link(card_cvc, msca_pub, msca_hash):
            self.logger.warning("G2 CVC MSCA→Card link FAILED")
            return "Partial — MSCA→Card FAILED", None

        if verification_time is not None and any(
                value["status"] in ("expired", "not_yet_valid")
                for value in self.last_chain_temporal_validity.values()):
            self.logger.warning("G2 CVC chain has temporally invalid certificates")
            return False, None

        # Anchor the MSCA certificate to the ERCA-2 root trust store, exactly as
        # the VU download verifier does: the key registered under the MSCA's
        # CAR decides; keys without a real CAR are tried only when no key
        # carries it (core.crypto.vu_signature.anchor_msca).
        erca_keys = self._g2_erca_keys(verification_time) or {}
        if not erca_keys:
            self.logger.warning("G2 CVC chain unanchored: no ERCA root key available")
            return "Partial — MSCA→Card verified (no ERCA root)", None

        anchored, warning = anchor_msca(msca_cvc, erca_keys)
        if anchored:
            self.logger.info("G2 CVC chain VERIFIED (ERCA→MSCA→Card)")
            return True, card_pub
        if warning:
            self.logger.warning("G2 CVC chain unanchored: %s", warning)
        else:
            self.logger.warning("G2 CVC chain unanchored: MSCA not signed by any ERCA root")
        return "Partial — MSCA→Card verified (ERCA anchor FAILED)", None

    def validate_block(self, data, signature, public_key, algorithm='RSA'):
        """
        Validates a data block with its signature using the provided public key.
        """
        if algorithm == 'RSA':
            return self.verify_rsa_signature(public_key, signature, data)
        elif algorithm == 'ECDSA':
            return self.verify_ecdsa_signature(public_key, signature, data, hash_algo=hashes.SHA256())
        return False

    def verify_rsa_signature(self, public_key, signature, data, hash_algo=None):
        """Verifies RSA signature (Annex 1B/1C). Defaults to SHA-256."""
        hash_algo = hash_algo or hashes.SHA256()
        if not isinstance(public_key, rsa.RSAPublicKey):
            return False
        try:
            public_key.verify(
                signature,
                data,
                padding.PKCS1v15(),
                hash_algo
            )
            return True
        except InvalidSignature:
            return False
        except Exception:
            return False

    def verify_g1_data_signature(self, public_key, signature, data):
        """Verify a G1 data signature (128-byte RSA, SHA-1): card EFs and VU TREPs.

        Annex 1C Appendix 11 part A, CSM_034 and CSM_035: data signatures are
        generated and verified with "the signature scheme with appendix
        defined in reference [PKCS1] with the SHA-1 hash function", that is
        RSASSA-PKCS1-v1_5 (EMSA block ``00 01 FF..FF 00 || DigestInfo(SHA-1)
        || H``), verified strictly by ``cryptography``. ISO/IEC 9796-2 with
        message recovery is the scheme of the *certificates* only (CSM_018);
        a data signature in that layout does not follow the
        specification and is not accepted, even when its block is consistent.
        """
        if not isinstance(public_key, rsa.RSAPublicKey):
            return False
        if len(signature) != 128:
            return False
        try:
            public_key.verify(signature, data, padding.PKCS1v15(), hashes.SHA1())
            return True
        except InvalidSignature:
            return False
        except Exception:
            return False

    def verify_ecdsa_signature(self, public_key, signature, data, hash_algo=None):
        """Verifies ECDSA signature (Annex 1C). Defaults to SHA-256."""
        hash_algo = hash_algo or hashes.SHA256()
        if not isinstance(public_key, ec.EllipticCurvePublicKey):
            return False
        try:
            public_key.verify(
                signature,
                data,
                ec.ECDSA(hash_algo)
            )
            return True
        except InvalidSignature:
            return False
        except Exception:
            return False
