"""Issuer reference and role at each link of a certificate chain (F04).

A valid signature proves who signed a certificate; these two rules say that it
is the certificate the chain claims it is:

* **Issuer reference.** The Certificate Authority Reference (CAR) of a
  certificate equals the Certificate Holder Reference (CHR) of the authority
  whose key verifies it (Annex IC Appendix 11, CSM_138; Annex IB Appendix 11
  for generation 1, where the CAR is likewise the issuer's key identifier).
* **Role.** The Certificate Holder Authorisation (CHA) is the tachograph
  application ID followed by the equipment type the certificate is for
  (Annex IC Appendix 11, CSM_141; Appendix 1, 2.43 CertificateHolderAuthorisation
  and 2.67 EquipmentType, Reg. (EU) 2016/799 as amended by 2018/502). For a
  vehicle unit, a driver card and a workshop card the equipment type also
  tells a Mutual Authentication certificate (6, 1, 2) from a signing one
  (19, 18, 17: "Vehicle Unit (Sign)", "Workshop Card (Sign)", "Driver Card
  (Sign)"); a control, company or manufacturing card has one certificate
  (3, 4, 5). The chains verified here end in a *signing* certificate: the
  VU certificate of a download (record type 0x0F) and the CardSign
  certificate of a card (C101). An MSCA states Member State CA (14) in
  generation 2 and 0 ("Member State") in generation 1 (Annex IB, Reg. (EC)
  1360/2002, and Annex IC Appendix 1 2.43: "0 if certificate is the one of a
  Member State"). Generation 1 has no signing/MA split: a card states 1 to 5,
  a vehicle unit 6.

A CHA without the tachograph application ID states no role: real certificates
always carry it (only an ERCA or an MSCA can issue one, and Appendix 11 makes
the CHA mandatory), so such a certificate is reported, not rejected. A CHA that
names another role, or a CAR that names another issuer, breaks the link.
"""
import datetime
from typing import Iterable, Optional

#: tachographApplicationID of the CHA, per generation (Appendix 1, 2.43).
TACHOGRAPH_AID = {
    1: bytes.fromhex("FF544143484F"),
    2: bytes.fromhex("FF534D524454"),
}

#: EquipmentType (Appendix 1, 2.67). 0 is "Member State" in a generation-1
#: CHA (Appendix 1, 2.43) and reserved in generation 2.
EQUIPMENT_TYPES = {
    0: "Member State", 1: "driver card", 2: "workshop card", 3: "control card",
    4: "company card", 5: "manufacturing card", 6: "vehicle unit",
    7: "motion sensor", 8: "GNSS facility", 9: "remote communication module",
    10: "ITS interface module", 11: "plaque", 12: "M1/N1 adapter",
    13: "European root CA", 14: "Member State CA", 15: "external GNSS connection",
    16: "unused", 17: "driver card (sign)", 18: "workshop card (sign)",
    19: "vehicle unit (sign)",
}

#: Roles a certificate may state, per entity, generation and purpose ("sign"
#: for the certificate that verifies data signatures, "ma" for Mutual
#: Authentication). Generation 1 has one certificate per entity.
ROLES = {
    ("card", 1, "sign"): (1, 2, 3, 4, 5),
    ("card", 2, "sign"): (17, 18, 3, 4, 5),
    ("card", 2, "ma"): (1, 2, 3, 4, 5),
    ("vu", 1, "sign"): (6,),
    ("vu", 2, "sign"): (19,),
    ("vu", 2, "ma"): (6,),
    ("msca", 1, "sign"): (0,),
    ("msca", 2, "sign"): (14,),
}


def expected_roles(entity: str, generation: int, purpose: str = "sign") -> tuple:
    """The equipment types a certificate of *entity* may state."""
    if generation == 1:
        purpose = "sign"
    return ROLES[(entity, generation, purpose)]


def _bytes(value) -> bytes:
    if value is None:
        return b""
    if isinstance(value, str):
        try:
            return bytes.fromhex(value)
        except ValueError:
            return b""
    return bytes(value)


def stated_role(cha, generation: int) -> Optional[int]:
    """The equipment type a CHA states, or ``None`` when it states no role
    (missing, or without the tachograph application ID)."""
    cha = _bytes(cha)
    if len(cha) != 7 or cha[:6] != TACHOGRAPH_AID.get(generation):
        return None
    return cha[6]


def _role_name(equipment_type: int) -> str:
    return EQUIPMENT_TYPES.get(equipment_type, f"equipment type {equipment_type}")


def role_problem(cha, generation: int, expected: Iterable[int], label: str) -> Optional[str]:
    """Why the certificate's stated role is not one of *expected*, or ``None``."""
    expected = tuple(expected)
    role = stated_role(cha, generation)
    if role is None or role in expected:
        return None
    names = " or ".join(_role_name(e) for e in expected)
    return f"the {label} certificate is for a {_role_name(role)}, not a {names}"


def authority_problem(cha, generation: int, label: str = "MSCA") -> Optional[str]:
    """Why the issuing certificate's stated role is not a Member State
    authority's (14 in generation 2, 0 in generation 1), or ``None``."""
    return role_problem(cha, generation, expected_roles("msca", generation), label)


def issuer_problem(child_car, parent_chr, label: str, issuer: str) -> Optional[str]:
    """Why the certificate does not name its issuer (CAR != issuer CHR), or ``None``."""
    car, chr_ = _bytes(child_car), _bytes(parent_chr)
    if not car or not chr_ or car == chr_:
        return None
    return (f"the {label} certificate names issuer {car.hex().upper()}, "
            f"not the {issuer} certificate it was verified with ({chr_.hex().upper()})")


def role_report(cha, generation: int) -> str:
    """What a CHA says, for the report."""
    role = stated_role(cha, generation)
    return _role_name(role) if role is not None else "not stated"


# ── generation 2: the fields a certificate must carry ────────────────────────

#: Certificate Profile Identifier of the only profile defined (CSM_137).
CVC_PROFILE_IDENTIFIER = "00"

#: Equipment type of an ERCA certificate (Appendix 1, 2.67).
ERCA_EQUIPMENT_TYPE = 13


def profile_problem(cvc, label: str) -> Optional[str]:
    """Why a parsed generation-2 CVC lacks a field Table 4 makes mandatory.

    Annex IC Appendix 11 (CSM_136, Table 4) lists the body of a certificate:
    the Certificate Profile Identifier (CPI), the Certificate Authority
    Reference (CAR), the Certificate Holder Authorisation (CHA), the public
    key, the Certificate Holder Reference (CHR), the effective date (CEfD) and
    the expiration date (CExD). CSM_137 gives the CPI the value '00'. A
    certificate without one of them is not a certificate of the profile, and
    the issuer and role rules above cannot judge what is not there. Returns
    ``None`` for a certificate that has them all.

    Only generation-2 CVCs (tag 7F21) are judged here: a generation-1
    certificate has another layout, and a bare key or an X.509 certificate has
    no such fields at all.
    """
    missing = [name for name, value in (
        ("CAR", cvc.get("car")), ("CHA", cvc.get("cha")), ("CHR", cvc.get("chr")),
        ("effective date", cvc.get("effective_date")),
        ("expiration date", cvc.get("expiration_date"))) if not value]
    cpi = cvc.get("cpi")
    if cpi is None:
        missing.insert(0, "CPI")
    parts = []
    if missing:
        parts.append("has no " + ", ".join(missing))
    if cvc.get("cha") and stated_role(cvc.get("cha"), 2) is None:
        # CSM_141: the CHA is the tachograph application ID and one equipment
        # type. One that is not cannot say what the certificate is for.
        parts.append("has a CHA that is not the tachograph application ID and "
                     "an equipment type")
    if cpi is not None and cpi != CVC_PROFILE_IDENTIFIER:
        parts.append(f"states profile identifier {cpi.upper() or 'empty'}, not "
                     f"{CVC_PROFILE_IDENTIFIER}")
    if not parts:
        return None
    return f"the {label} certificate " + " and ".join(parts)


def root_problem(cvc, label: str = "ERCA") -> Optional[str]:
    """Why a CVC cannot be a trust anchor, or ``None``.

    A root of the trust store must carry the mandatory fields
    (:func:`profile_problem`) and state the European root CA (13) as its role
    (CSM_58: the ERCA certificate). Whether it is signed by its own key, and
    whether it is valid at the time of the download, are checked where the root
    is used.
    """
    problem = profile_problem(cvc, label)
    if problem:
        return problem
    if stated_role(cvc.get("cha"), 2) != ERCA_EQUIPMENT_TYPE:
        return (f"the {label} certificate does not state the European root "
                "CA as its role")
    return None


# Generation 1: the recovered content C' = CPI(1) CAR(8) CHA(7) EOV(4) CHR(8) n e.

def g1_fields(content: bytes):
    """(CAR, CHA, CHR) of a recovered generation-1 certificate content."""
    content = bytes(content or b"")
    return content[1:9], content[9:16], content[20:28]


def g1_clear_car_problem(certificate: bytes, content: bytes, label: str) -> Optional[str]:
    """Why the CAR in clear of a G1 certificate is not the signed one, or ``None``.

    A generation-1 certificate is ``Sn(128) || C'n(58) || CAR(8)`` (CSM_018):
    the trailing CAR travels in clear, outside the signature, to select the
    issuer key. The same CAR is inside the recovered (signed) content. The
    report shows the clear copy, so it must equal the signed one; otherwise a
    byte no signature covers would be shown as part of a verified chain.
    """
    clear, signed = bytes(certificate or b"")[186:194], g1_fields(content)[0]
    if len(clear) != 8 or clear == signed:
        return None
    return (f"the {label} certificate's CAR in clear ({clear.hex().upper()}) "
            f"is not its signed CAR ({signed.hex().upper()})")


# ── certificate dates when the file gives no usable date ─────────────────────

#: Clock skew allowed between the machine and the certificate's issuer.
CLOCK_SKEW = datetime.timedelta(days=1)

#: What an undated check judged, for the report.
UNDATED_REFERENCE = ("no usable date in the file: only the start of validity "
                     "is checked, against the current time")


def _now() -> datetime.datetime:
    """The machine's current time (a function so tests can fix it)."""
    return datetime.datetime.now(datetime.timezone.utc)


def judge_undated(result: dict, valid_from) -> dict:
    """Judge a certificate's dates when the file gives no reference instant.

    Without a date from the file the expiry cannot be judged: a historic
    download's certificate that has expired since is still valid evidence.
    A certificate whose validity starts after *today* (plus a day of clock
    skew), however, cannot have signed any download that exists, so it is
    ``not_yet_valid`` whatever the download date was. *result* is the
    ``{"status", "valid_from", "valid_to"}`` entry of an undated check; it is
    returned with ``reference`` saying what was checked.
    """
    if not valid_from or result.get("status") != "not_checked":
        return result
    if valid_from.tzinfo is None:
        valid_from = valid_from.replace(tzinfo=datetime.timezone.utc)
    result = dict(result, reference=UNDATED_REFERENCE)
    if valid_from > _now() + CLOCK_SKEW:
        result["status"] = "not_yet_valid"
    return result
