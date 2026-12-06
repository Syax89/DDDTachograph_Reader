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
  and 2.67 EquipmentType). An MSCA certificate states 14 (generation 2) or 0
  (generation 2), a vehicle unit 6, a card 1 to 5. For a generation-1 MSCA
  only an end-entity role (card, vehicle unit, motion sensor) is rejected.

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

#: EquipmentType (Appendix 1, 2.67).
EQUIPMENT_TYPES = {
    0: "Member State", 1: "driver card", 2: "workshop card", 3: "control card",
    4: "company card", 5: "manufacturing card", 6: "vehicle unit",
    7: "motion sensor", 8: "GNSS facility", 9: "remote communication module",
    10: "ITS interface module", 11: "plaque", 12: "M1/N1 adapter",
    13: "European root CA", 14: "Member State CA", 15: "external GNSS connection",
}

CARD_TYPES = (1, 2, 3, 4, 5)
VEHICLE_UNIT = (6,)
#: The role an MSCA certificate states. Generation 2: Member State CA (14),
#: the sibling of the European root CA (13) that the bundled ERCA Gen2(1)
#: certificate states. Generation 1 is checked by exclusion instead (see
#: :func:`authority_problem`).
MSCA = {2: (14,)}
#: Equipment that holds keys of its own and never certifies another key.
_END_ENTITIES_G1 = (1, 2, 3, 4, 5, 6, 7)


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
    """Why the issuing certificate's stated role is not a certification
    authority's, or ``None``.

    Generation 2 requires Member State CA (14). For generation 1 the value an
    MSCA certificate states is not pinned here, so only a role that is
    certainly not an authority (a card, a vehicle unit or a motion sensor)
    breaks the link.
    """
    if generation == 2:
        return role_problem(cha, 2, MSCA[2], label)
    role = stated_role(cha, generation)
    if role is None or role not in _END_ENTITIES_G1:
        return None
    return (f"the {label} certificate is for a {_role_name(role)}, "
            "not a certification authority")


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


# Generation 1: the recovered content C' = CPI(1) CAR(8) CHA(7) EOV(4) CHR(8) n e.

def g1_fields(content: bytes):
    """(CAR, CHA, CHR) of a recovered generation-1 certificate content."""
    content = bytes(content or b"")
    return content[1:9], content[9:16], content[20:28]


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
