"""Budget on the size of the data decoded from one file.

The input limits (``MAX_FILE_SIZE_BYTES``, ``MAX_CARD_FILE_BYTES``,
``VU_MAX_TOTAL_RECORDS``) bound the bytes a parse reads, not what it builds
from them. Decoded records are Python objects many times larger than their
bytes, so a small, densely packed file could still take hundreds of MB: a
32 MB generation-2 vehicle-unit download of 500 000 detailed-speed blocks
peaked at 740 MB (849 MB of JSON), the same file in generation 1 at 808 MB,
and a 1 MB card made of repeated activity files at 159 MB (98 MB of JSON).

Each decoding step therefore charges an estimate of the size of what it is
about to build, and a parse stops decoding when the estimate would pass
:data:`DECODED_SIZE_BUDGET`, or :data:`CARD_DECODED_SIZE_BUDGET` for the card
records. The bytes that are not decoded keep their place
in the file structure; the parse is reported partial and says why
(``metadata.decoded_data_limit``).

The estimates below come from the peak resident memory of parses of
synthetic files, one record type at a time, rounded up:

* a generation-2 RecordArray record costs about 730 bytes plus 12 bytes per
  byte of record (an ActivityChangeInfo of 2 bytes: ~730 bytes; a detailed
  speed block of 64 bytes: ~1 480 bytes);
* a generation-1 message body or a card EF value costs about 128 bytes per
  byte (an activity change of 2 bytes becomes a dictionary of ~250 bytes:
  4 MB of generation-1 activity messages peaked at 509 MB), except a
  generation-1 detailed-speed message, 24 to 50 bytes per byte.

Real downloads stay below the budgets: a card holds at most ~200 kB (~25 MB
estimated, half the card budget) and a vehicle unit a year of activities plus
the detailed speed of the last days.

The budget of the running parse is held in a context variable, so parses in
other threads, and decoders run outside a parse (the File Structure view),
are not limited by it.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, Dict, Iterator, Optional, Tuple

#: Estimated size, in bytes, of the data one parse may decode.
DECODED_SIZE_BUDGET = 128 * 1024 * 1024

#: Part of it the card records may use (a card file is at most 1 MB, a real
#: one well under 200 kB: ~384 kB of EF values).
CARD_DECODED_SIZE_BUDGET = 48 * 1024 * 1024

#: Estimated cost of one generation-2 RecordArray record of ``size`` bytes.
VU_RECORD_COST = 768
VU_RECORD_COST_PER_BYTE = 12

#: Estimated cost per byte of a generation-1 message body or a card EF value.
BYTE_COST = 128

#: Estimated cost per byte of a generation-1 detailed-speed message (TREP 04):
#: 60 one-byte speeds per block stay small integers in one list.
G1_SPEED_BYTE_COST = 64

#: Estimated cost of one structural element the walk records (a raw-tag
#: entry, its coverage interval and card-record bookkeeping), plus 2 bytes per
#: byte of the hex copy it keeps: 209 000 empty card elements peaked at 266 MB,
#: 840 000 empty RecordArrays at 799 MB (~1 kB each).
ELEMENT_COST = 1024

#: Where the decoding stopped, by the walk that charged the budget.
SCOPE_LABELS = {
    "vu_record_arrays": "vehicle-unit records",
    "g1_vu_messages": "vehicle-unit messages",
    "card_records": "card records",
}


def vu_record_cost(record_size: int) -> int:
    """Estimated decoded size of one generation-2 RecordArray record."""
    return VU_RECORD_COST + VU_RECORD_COST_PER_BYTE * max(0, int(record_size))


def byte_cost(length: int) -> int:
    """Estimated decoded size of a generation-1 message body or card EF value."""
    return BYTE_COST * max(0, int(length))


def element_cost(kept_bytes: int = 0) -> int:
    """Estimated size of one structural element keeping *kept_bytes* as hex."""
    return ELEMENT_COST + 2 * max(0, int(kept_bytes))


def g1_message_cost(trep: int, length: int) -> int:
    """Estimated decoded size of a generation-1 message body of TREP *trep*."""
    per_byte = G1_SPEED_BYTE_COST if trep == 0x04 else BYTE_COST
    return per_byte * max(0, int(length))


class DecodeBudget:
    """The estimated decoded size one parse has used, and where it stopped."""

    def __init__(self, limit: int = DECODED_SIZE_BUDGET,
                 card_limit: Optional[int] = None):
        self.limit = int(limit)
        self.card_limit = int(CARD_DECODED_SIZE_BUDGET if card_limit is None
                              else card_limit)
        self.used = 0
        self.card_used = 0
        #: First refused charge: its scope and offset, and the limit it hit
        #: with what was used of it; ``None`` until then.
        self.stopped: Optional[Dict[str, Any]] = None
        #: Units refused once the limit was reached, and their bytes.
        self.skipped_units = 0
        self.skipped_bytes = 0

    @property
    def exceeded(self) -> bool:
        return self.stopped is not None

    def charge(self, cost: int, *, scope: str, offset: Optional[int] = None,
               length: int = 0) -> bool:
        """Reserve *cost*; ``False`` (and nothing decoded) once over the limit.

        After the first refusal every later charge is refused too: the
        decoded data ends at one place in the file instead of having holes.
        """
        card = scope == "card_records"
        if (self.stopped is None and self.used + cost <= self.limit
                and (not card or self.card_used + cost <= self.card_limit)):
            self.used += cost
            if card:
                self.card_used += cost
            return True
        if self.stopped is None:
            # The card records' own limit, when that is the one reached.
            by_card = card and self.used + cost <= self.limit
            self.stopped = {"scope": scope, "offset": offset,
                            "limit": self.card_limit if by_card else self.limit,
                            "used": self.card_used if by_card else self.used}
        self.skipped_units += 1
        self.skipped_bytes += max(0, int(length))
        return False

    def stop(self, *, scope: str, offset: Optional[int] = None,
             length: int = 0, cap: Optional[Dict[str, Any]] = None) -> None:
        """Stop decoding without a charge: a structural cap was reached.

        *cap* names it (``{"name": ..., "count": ...}``), so the report says
        which limit stopped the parse instead of the decoded-size one.
        """
        first = self.stopped is None
        self.charge(self.limit + self.card_limit + 1, scope=scope, offset=offset,
                    length=length)
        if first and self.stopped is not None and cap:
            self.stopped["cap"] = dict(cap)

    def report(self) -> Optional[Dict[str, Any]]:
        """``metadata.decoded_data_limit``, or ``None`` when never reached."""
        if self.stopped is None:
            return None
        offset = self.stopped.get("offset")
        report = {
            "limit_estimated_bytes": self.stopped["limit"],
            "used_estimated_bytes": self.stopped["used"],
            "stopped_in": self.stopped["scope"],
            "stopped_at_offset": (f"0x{offset:08X}" if isinstance(offset, int)
                                  else None),
            "units_not_decoded": self.skipped_units,
            "bytes_not_decoded": self.skipped_bytes,
        }
        cap = self.stopped.get("cap")
        if cap:
            # A structural cap, not the decoded size, stopped the parse.
            report["stopped_by"] = str(cap.get("name"))
            report["cap_count"] = int(cap.get("count") or 0)
        return report

    def reason(self) -> str:
        """One sentence for ``partial_reason`` and the integrity bullets."""
        return describe(self.report() or {})


def limit_name(report: Dict[str, Any]) -> str:
    """The limit that stopped the parse, for a verdict: "decoded-data limit",
    or the structural cap that was reached (e.g. "RecordArray limit")."""
    cap = report.get("stopped_by")
    return f"{cap} limit" if cap else "decoded-data limit"


def describe(report: Dict[str, Any]) -> str:
    """The sentence a report shows for ``metadata.decoded_data_limit``."""
    where = SCOPE_LABELS.get(str(report.get("stopped_in")), "records")
    at = report.get("stopped_at_offset")
    if report.get("stopped_by"):
        count = int(report.get("cap_count") or 0)
        what = (f"Decoding stopped at the {limit_name(report)} "
                f"({count:,} per file)".replace(",", " "))
    else:
        limit = int(report.get("limit_estimated_bytes") or 0)
        what = (f"Decoding stopped at the decoded-data limit "
                f"({limit // (1024 * 1024)} MB estimated)")
    return (f"{what} in the {where}"
            + (f" at offset {at}" if at else "")
            + f"; {int(report.get('bytes_not_decoded') or 0)} byte(s) "
            "were not decoded and are not shown")


_CURRENT: ContextVar[Optional[DecodeBudget]] = ContextVar(
    "tacho_decode_budget", default=None)


def current() -> Optional[DecodeBudget]:
    """The budget of the running parse, ``None`` outside a parse."""
    return _CURRENT.get()


def stop(*, scope: str, offset: Optional[int] = None, length: int = 0,
         cap: Optional[Dict[str, Any]] = None) -> None:
    """Stop the running parse's decoding at *offset* (nothing outside a parse)."""
    budget = _CURRENT.get()
    if budget is not None:
        budget.stop(scope=scope, offset=offset, length=length, cap=cap)


def charge(cost: int, *, scope: str, offset: Optional[int] = None,
           length: int = 0) -> bool:
    """Charge the running parse's budget; always ``True`` outside a parse."""
    budget = _CURRENT.get()
    if budget is None:
        return True
    return budget.charge(cost, scope=scope, offset=offset, length=length)


def begin(limit: Optional[int] = None) -> Tuple[DecodeBudget, Optional[Token]]:
    """Make a budget current for one parse; pass the token to :func:`end`.

    A parse nested in another (a card image inside a vehicle-unit download)
    shares the outer budget and gets no token, so one file never has more
    than one budget.
    """
    outer = _CURRENT.get()
    if outer is not None:
        return outer, None
    budget = DecodeBudget(DECODED_SIZE_BUDGET if limit is None else limit)
    return budget, _CURRENT.set(budget)


def end(token: Optional[Token]) -> None:
    """Close the budget :func:`begin` opened (nothing for a nested parse)."""
    if token is not None:
        _CURRENT.reset(token)


@contextmanager
def decode_budget(limit: Optional[int] = None) -> Iterator[DecodeBudget]:
    """:func:`begin` and :func:`end` around a block."""
    budget, token = begin(limit)
    try:
        yield budget
    finally:
        end(token)
